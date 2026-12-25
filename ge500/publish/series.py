"""Build the published index series from the locked methodology.

Source chaining
---------------
Three data regimes exist, and each published value states which one produced it:

  Weirdgloop guide-price history   2019-03-31 .. (wiki coverage start - 1)
      RECONSTRUCTED / source 'weirdgloop'
  Wiki /timeseries history         wiki coverage start .. collector start - 1
      RECONSTRUCTED / source 'wiki_timeseries'
  Our own collector                collector start .. today
      OBSERVED / source 'wiki_collector'

The last two share a source feed, so the only PRICE break is at the
Weirdgloop -> wiki junction. The two runs are chained multiplicatively at that
junction (the standard index-linking operation): the level is continuous, the
returns on each side are those of the data that produced them, and no value is
ever computed from a mixture of the two.

The wiki feed itself changed population on 2026-09-30 (RuneLite sample -> Jagex
all-client census; ge500/source_panels.py). Prices are continuous across that
change, so the index is not re-linked there, but its VOLUMES are a different
measurement: every wiki run passes volume_panels=True so selection and weights
never rank on a window that mixes the two.

The 2015-2018 equal-weight BACKCAST is deliberately a SEPARATE index code. It
is never chained onto GE500 or GE500EW because traded value — and therefore the
constituent selection rule itself — does not exist for that period.
"""

from __future__ import annotations

import logging
from dataclasses import asdict, replace

import numpy as np
import pandas as pd
import psycopg

from ge500.analytics import data as adata
from ge500.analytics import longrun
from ge500.analytics.index_engine import IndexConfig, IndexResult, recommended_config, simulate
from ge500.analytics.sector_index import estimate_eligible_counts, sector_configs
from ge500.sectors.classify import load_sectors
from ge500.sectors.exclusions import excluded_ids
from ge500.sectors.taxonomy import SECTORS

log = logging.getLogger(__name__)

TIER_OBSERVED = "OBSERVED"
TIER_RECONSTRUCTED = "RECONSTRUCTED"
TIER_BACKCAST = "BACKCAST"

SRC_COLLECTOR = "wiki_collector"
SRC_TIMESERIES = "wiki_timeseries"
SRC_WEIRDGLOOP = "weirdgloop"
SRC_CARRIED = "carried_forward"      # nothing was collected that day; the level repeats the day before

BASE_VALUE = 1000.0


def sector_code(sector: str) -> str:
    return "SEC_" + "".join(ch if ch.isalnum() else "_" for ch in sector.upper()).strip("_")


def sector_slug(sector: str) -> str:
    out = "".join(ch.lower() if ch.isalnum() else "-" for ch in sector)
    while "--" in out:
        out = out.replace("--", "-")
    return out.strip("-")


def collected_days(conn: psycopg.Connection) -> tuple[pd.Timestamp | None, set[pd.Timestamp]]:
    """The collector's first day, and every later day up to the newest for which there is not a single row."""
    with conn.cursor() as cur:
        cur.execute("""SELECT DISTINCT interval_start::date FROM price_observations_daily
                       WHERE interval_start >= (SELECT min(interval_start) FROM price_observations_daily
                                                WHERE provenance = 'observed')""")
        days = pd.DatetimeIndex([r[0] for r in cur.fetchall()])
    if not len(days):
        return None, set()
    return days.min(), set(pd.date_range(days.min(), days.max(), freq="D").difference(days))


class Datasets:
    """Both price universes, prepared once and shared by every index run."""

    def __init__(self, conn: psycopg.Connection):
        self.sectors = load_sectors(conn)
        self.excluded = excluded_ids(conn)

        self.stats = adata.load_stats(conn)
        self.stats["date"] = pd.to_datetime(self.stats["date"])
        keep = lambda m: m[[c for c in m.columns if c not in self.excluded]]  # noqa: E731
        self.wiki_price = keep(adata.wide(self.stats, "representative_price").astype(float))
        self.wiki_tv = keep(adata.wide(self.stats, "traded_value").astype(float))
        self.wiki_units = keep(adata.wide(self.stats, "total_volume").astype(float))
        self.wiki_first = self.wiki_price.notna().idxmax().where(self.wiki_price.notna().any())

        self.wg_price, self.wg_tv, self.wg_units = longrun.load_matrices(
            conn, exclude=self.excluded)
        self.wg_first = self.wg_price.notna().idxmax().where(self.wg_price.notna().any())
        self.tv_start = longrun.longrun_start_date(conn)

        with conn.cursor() as cur:
            cur.execute("""SELECT min(interval_start)::date FROM price_observations_daily
                           WHERE provenance = 'observed'""")
            row = cur.fetchone()
        self.observed_start = pd.Timestamp(row[0]) if row and row[0] else None
        # Days after the collector started that still contain a non-observed row
        # (e.g. a gap longer than the 7-day heal window, later filled from
        # /timeseries). Such a day is not OBSERVED, whatever its date says.
        self.non_observed_dates: set[pd.Timestamp] = set()
        # Days in between without a single row. Nobody observed anything on them.
        _, self.empty_dates = collected_days(conn)
        if self.observed_start is not None:
            with conn.cursor() as cur:
                cur.execute("""SELECT DISTINCT interval_start::date FROM price_observations_daily
                               WHERE provenance <> 'observed' AND interval_start::date >= %s""",
                            (self.observed_start.date(),))
                self.non_observed_dates = {pd.Timestamp(r[0]) for r in cur.fetchall()}

        self.wiki_start = self._coverage_start(self.wiki_price)
        self.wg_start = max(self.tv_start + pd.Timedelta(days=90),
                            self.wg_price.index[0] + pd.Timedelta(days=90))
        log.info("datasets: weirdgloop from %s, wiki from %s, observed from %s",
                 self.wg_start.date(), self.wiki_start.date(),
                 self.observed_start.date() if self.observed_start is not None else "n/a")

    @staticmethod
    def _coverage_start(price: pd.DataFrame) -> pd.Timestamp:
        counts = price.notna().sum(axis=1)
        sustained = counts.rolling(90, min_periods=90).median()
        threshold = max(300.0, 0.5 * float(sustained.max()))
        floor = counts.rolling(90, min_periods=90).quantile(0.10)
        ok = floor >= threshold
        if not ok.any():
            raise ValueError("no date has sufficient cross-sectional coverage")
        return ok.idxmax()

    def provenance_of(self, date: pd.Timestamp, junction: pd.Timestamp) -> tuple[str, str]:
        """Tier and source of one published date. OBSERVED requires both a date on
        or after the collector's first observation AND no backfilled row that day."""
        if self.observed_start is not None and date >= self.observed_start:
            if date in getattr(self, "empty_dates", ()):
                return TIER_RECONSTRUCTED, SRC_CARRIED
            if date not in getattr(self, "non_observed_dates", ()):
                return TIER_OBSERVED, SRC_COLLECTOR
            return TIER_RECONSTRUCTED, SRC_TIMESERIES
        if date >= junction:
            return TIER_RECONSTRUCTED, SRC_TIMESERIES
        return TIER_RECONSTRUCTED, SRC_WEIRDGLOOP


def chain(historical: pd.Series, recent: pd.Series) -> tuple[pd.Series, pd.Timestamp]:
    """Link `recent` onto `historical` at the first date they share.

    Returns the combined series (rebased so it opens at BASE_VALUE) and the
    junction date. Falls back to `recent` alone when they do not overlap.
    """
    overlap = historical.index.intersection(recent.index)
    if len(overlap) == 0:
        rebased = recent / recent.iloc[0] * BASE_VALUE
        return rebased, recent.index[0]
    junction = overlap[0]
    factor = float(historical.loc[junction]) / float(recent.loc[junction])
    combined = pd.concat([
        historical.loc[historical.index < junction],
        recent.loc[recent.index >= junction] * factor,
    ]).sort_index()
    combined = combined / float(combined.iloc[0]) * BASE_VALUE
    return combined, junction


def _weights_metrics(res: IndexResult) -> pd.DataFrame:
    w = res.weights
    return pd.DataFrame({
        "constituents": w.notna().sum(axis=1),
        "effective_n": 1.0 / (w ** 2).sum(axis=1),
        "top1_weight": w.max(axis=1),
        "top10_weight": w.apply(lambda r: r.nlargest(10).sum(), axis=1),
    })


class PublishedIndex:
    def __init__(self, code: str, name: str, kind: str, description: str,
                 config: IndexConfig, sector: str | None = None):
        self.code, self.name, self.kind = code, name, kind
        self.description, self.config, self.sector = description, config, sector
        self.values: pd.Series | None = None
        self.metrics: pd.DataFrame | None = None
        self.junction: pd.Timestamp | None = None
        self.recent: IndexResult | None = None      # wiki run: current constituents
        self.forced_tier: str | None = None


def until(junction: pd.Timestamp, *matrices: pd.DataFrame) -> list[pd.DataFrame]:
    """History is used up to the day the wiki run takes over, so it ends there.

    Simulating it further breaks as soon as a few items have newer history than
    the rest: a rebalance after the junction then finds almost nothing eligible.
    """
    return [m.loc[m.index <= junction] for m in matrices]


def build_headline(ds: Datasets) -> list[PublishedIndex]:
    cfg = recommended_config("GE500")
    ew_cfg = replace(cfg, name="GE500EW", weighting="equal", cap=None)

    out: list[PublishedIndex] = []
    for code, name, config, desc in [
        ("GE500", "GE500", cfg,
         "Traded-value-weighted index of 500 economically significant Grand "
         "Exchange items, capped at 2% per constituent."),
        ("GE500EW", "GE500 Equal Weight", ew_cfg,
         "The same 500 constituents as GE500, weighted equally. Tracks the "
         "typical constituent rather than where trading value is concentrated."),
    ]:
        idx = PublishedIndex(code, name, "headline", desc, config)
        recent = simulate(config, ds.wiki_price, ds.wiki_tv, unit_volume=ds.wiki_units,
                          first_obs=ds.wiki_first, start=ds.wiki_start, volume_panels=True)
        price, tv, units = until(recent.values.index[0], ds.wg_price, ds.wg_tv, ds.wg_units)
        hist = simulate(config, price, tv, unit_volume=units,
                        first_obs=ds.wg_first, start=ds.wg_start,
                        volume_gaps_unknown=True)
        idx.values, idx.junction = chain(hist.values, recent.values)
        hm, rm = _weights_metrics(hist), _weights_metrics(recent)
        idx.metrics = pd.concat([hm.loc[hm.index <= idx.junction],
                                 rm.loc[rm.index > idx.junction]]).sort_index()
        idx.recent = recent
        out.append(idx)
        log.info("%s: %d values %s..%s, junction %s, latest %.2f",
                 code, len(idx.values), idx.values.index[0].date(),
                 idx.values.index[-1].date(), idx.junction.date(), idx.values.iloc[-1])
    return out


def build_sectors(ds: Datasets) -> list[PublishedIndex]:
    cfg = recommended_config()
    counts = estimate_eligible_counts(ds.wiki_price, ds.wiki_tv, ds.sectors, cfg, ds.wiki_start)
    configs = sector_configs(cfg, ds.sectors, counts)
    members = ds.sectors.set_index("item_id")["sector"]

    out = []
    for sector, scfg in configs.items():
        cols_w = [c for c in ds.wiki_price.columns if members.get(c) == sector]
        cols_h = [c for c in ds.wg_price.columns if members.get(c) == sector]
        if len(cols_w) < 8:
            continue
        try:
            recent = simulate(scfg, ds.wiki_price[cols_w], ds.wiki_tv[cols_w],
                              unit_volume=ds.wiki_units[cols_w],
                              first_obs=ds.wiki_first.reindex(cols_w), start=ds.wiki_start,
                              volume_panels=True)
        except ValueError as exc:
            log.warning("sector %s not publishable: %s", sector, exc)
            continue
        idx = PublishedIndex(sector_code(sector), sector, "sector",
                             SECTORS.get(sector, ""), scfg, sector=sector)
        try:
            price, tv, units = until(recent.values.index[0], ds.wg_price[cols_h],
                                     ds.wg_tv[cols_h], ds.wg_units[cols_h])
            hist = simulate(scfg, price, tv, unit_volume=units,
                            first_obs=ds.wg_first.reindex(cols_h), start=ds.wg_start,
                            volume_gaps_unknown=True)
            idx.values, idx.junction = chain(hist.values, recent.values)
            hm, rm = _weights_metrics(hist), _weights_metrics(recent)
            idx.metrics = pd.concat([hm.loc[hm.index <= idx.junction],
                                     rm.loc[rm.index > idx.junction]]).sort_index()
        except ValueError as exc:
            log.warning("sector %s has no long history (%s); publishing wiki window only",
                        sector, exc)
            idx.values = recent.values / float(recent.values.iloc[0]) * BASE_VALUE
            idx.metrics = _weights_metrics(recent)
            idx.junction = recent.values.index[0]
        idx.recent = recent
        out.append(idx)
    log.info("published %d sector indices", len(out))
    return out


def build_backcast(ds: Datasets) -> PublishedIndex | None:
    """2015-2018 equal weight. Traded value does not exist for this period, so
    constituents CANNOT be selected by the GE500 rule. Selection falls back to
    'every item with enough price history and coverage', which is a different
    index — hence a separate code and the BACKCAST tier."""
    end = ds.tv_start - pd.Timedelta(days=1)
    price = ds.wg_price.loc[:end]
    if price.empty or price.index[-1] - price.index[0] < pd.Timedelta(days=400):
        return None
    tv = pd.DataFrame(1.0, index=price.index, columns=price.columns).where(price.notna())
    cfg = IndexConfig(
        name="GE500EWBC", universe_size=None, weighting="equal", cap=None,
        rebalance="Q", buffer=0.0, min_history_days=180, min_trading_frac=0.9,
        min_median_tv=0.0, max_daily_vol=0.15, winsorize_daily=0.50,
        valuation_policy="F_circuit_breaker")
    try:
        res = simulate(cfg, price, tv, unit_volume=tv,
                       first_obs=ds.wg_first, start=price.index[0] + pd.Timedelta(days=190))
    except ValueError as exc:
        log.warning("backcast not computable: %s", exc)
        return None
    idx = PublishedIndex(
        "GE500EWBC", "Equal Weight Backcast (2015-2018)", "experimental",
        "Equal-weighted index of every sufficiently traded item, 2015-2018. "
        "Traded value is unavailable before 2019, so GE500's constituent "
        "selection rule cannot be applied; this is a different index and is "
        "never chained onto GE500.", cfg)
    idx.values = res.values / float(res.values.iloc[0]) * BASE_VALUE
    idx.metrics = _weights_metrics(res)
    idx.junction = res.values.index[0]
    idx.forced_tier = TIER_BACKCAST
    idx.recent = res
    log.info("backcast: %d values %s..%s", len(idx.values),
             idx.values.index[0].date(), idx.values.index[-1].date())
    return idx
