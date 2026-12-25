"""Point-in-time index simulation engine.

No-lookahead discipline (tested by truncation-equivalence in the test suite):
  * A rebalance effective at date T selects and weights using ONLY data dated
    <= T-1 (trailing selection window ending the day before).
  * Between rebalances the index is buy-and-hold: fixed "index shares", price
    forward-fill is backward-looking only (max FF_LIMIT days of staleness).
  * The level is chained through a divisor so constituent changes never jump
    the index: immediately after a rebalance the new basket is scaled to the
    pre-rebalance level.

Weighting schemes (weights formed from the trailing selection window):
  equal        1/N
  volume       median daily unit volume
  traded_value median daily traded value (gp notional)
  sqrt_tv      sqrt(median daily traded value)
  log_tv       log10(1 + median daily traded value)
  capped_tv    traded_value with a per-item cap (see cap)
  liquidity    median traded value x trading-coverage fraction (damps unreliable items)

Caps redistribute excess proportionally among uncapped items to a fixed point
(standard capped-weight procedure).

Source panels (wiki data only, `volume_panels=True`): on 2026-09-30 the wiki feed
changed from a RuneLite sample to Jagex's all-client census. Prices chain across
that; volumes do not, and not by one factor. So the selection window's
volume-derived statistics (median traded value / units -> eligibility floor,
ranking, weights) use only the days of ONE panel: the most recent with at least
PANEL_MIN_DAYS days in the window. Price-derived screens (coverage, volatility)
still use the whole window. See ge500/source_panels.py.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field, replace

import numpy as np
import pandas as pd

from ge500.source_panels import day_panels, volume_window_mask

log = logging.getLogger(__name__)

FF_LIMIT = 7          # max days a constituent price may go stale before freezing
SELECTION_LOOKBACK = 90
PANEL_MIN_DAYS = 30   # a panel needs this many window days to rank on (else the older panel)


@dataclass(frozen=True)
class IndexConfig:
    name: str
    universe_size: int | None = 500          # None = all eligible
    weighting: str = "capped_tv"
    cap: float | None = 0.025                # only applied by capped_tv (and enforced if set)
    rebalance: str = "Q"                     # M / Q / S
    buffer: float = 0.0                      # 0 = off; 0.2 = enter at 0.8N, exit past 1.2N
    min_history_days: int = 60               # observed days before first eligible
    min_trading_frac: float = 0.7            # fraction of lookback days with a price
    min_median_tv: float = 1_000_000.0       # gp/day median traded value floor
    # Price-formation quality screen: items whose daily-return std over the
    # selection window exceeds this cannot enter. The OSRS tail is full of
    # dead/manipulated items printing +100000% days on real-looking volume;
    # without this screen every broad weighting inherits that noise.
    max_daily_vol: float | None = 0.15
    # Valuation guard. `winsorize_daily` is the limit L handed to the chosen
    # valuation policy (None disables treatment entirely). `valuation_policy`
    # selects the treatment from ge500.analytics.anomaly.POLICIES. Raw item
    # prices are never modified — this only affects how the index values a
    # constituent. See docs/GE500_METHODOLOGY_DRAFT.md.
    winsorize_daily: float | None = 0.50
    valuation_policy: str = "B_winsorize"
    base_value: float = 1000.0
    # Set for baskets of varying size (sectors): the cap of a rebalance is then at least this divided by the
    # number of its members, so that it always leaves room. Without it a small basket would go to equal weight.
    cap_headroom: float | None = None

    def cap_for(self, members: int) -> float | None:
        if not self.cap or not self.cap_headroom:
            return self.cap
        return max(self.cap, self.cap_headroom / members)

    def describe(self) -> str:
        cap = f" cap={self.cap:.1%}" if self.cap else ""
        n = self.universe_size or "all"
        return f"{self.name}: top {n}, {self.weighting}{cap}, rebal {self.rebalance}, buffer {self.buffer}"


def recommended_config(name: str = "GE500") -> "IndexConfig":
    """The methodology under evaluation. Single source of truth for the lab,
    the tests and the methodology document."""
    return IndexConfig(
        name=name, universe_size=500, weighting="capped_tv", cap=0.02,
        rebalance="Q", buffer=0.2, min_history_days=60, min_trading_frac=0.7,
        min_median_tv=10_000_000.0, max_daily_vol=0.15,
        winsorize_daily=0.50, valuation_policy="F_circuit_breaker",
    )


@dataclass
class IndexResult:
    config: IndexConfig
    values: pd.Series                        # daily index level
    weights: pd.DataFrame                    # drifted daily weights (date x item)
    rebalance_dates: list[pd.Timestamp]
    turnover: pd.Series                      # one-way turnover at each rebalance
    target_weights: dict = field(default_factory=dict)  # rebalance date -> Series
    stale_fraction: pd.Series | None = None  # daily weight share priced with stale (ffilled) data
    volume_panel: dict = field(default_factory=dict)  # rebalance date -> panel ranked on (wiki runs)
    contributions: pd.DataFrame | None = None  # date x item; each day adds up to the index return of that day
    caps: dict = field(default_factory=dict)   # rebalance date -> weight cap of that basket


REBALANCE_MONTHS = {"M": 1, "Q": 3, "S": 6}


def rebalance_schedule(index: pd.DatetimeIndex, freq: str, start: pd.Timestamp) -> list[pd.Timestamp]:
    months = REBALANCE_MONTHS[freq]
    dates, cur = [], start
    while cur <= index[-1]:
        dates.append(cur)
        cur = (cur + pd.DateOffset(months=months)).normalize()
    return dates


def apply_cap(weights: pd.Series, cap: float, max_iter: int = 100) -> pd.Series:
    """Cap weights, redistributing excess proportionally among uncapped items."""
    if cap is None or cap <= 0 or cap >= 1 or len(weights) * cap < 1:
        # infeasible cap (cap * N < 1): fall back to equal weight
        if cap is not None and 0 < cap < 1 and len(weights) * cap < 1:
            return pd.Series(1.0 / len(weights), index=weights.index)
        return weights
    w = weights / weights.sum()
    for _ in range(max_iter):
        over = w > cap + 1e-12
        if not over.any():
            break
        excess = (w[over] - cap).sum()
        w[over] = cap
        free = ~over
        w[free] += excess * (w[free] / w[free].sum())
    return w / w.sum()


def raw_weights(scheme: str, median_tv: pd.Series, median_units: pd.Series,
                coverage: pd.Series) -> pd.Series:
    if scheme == "equal":
        return pd.Series(1.0, index=median_tv.index)
    if scheme == "volume":
        return median_units.clip(lower=0)
    if scheme in ("traded_value", "capped_tv"):
        return median_tv.clip(lower=0)
    if scheme == "sqrt_tv":
        return np.sqrt(median_tv.clip(lower=0))
    if scheme == "log_tv":
        return np.log10(1.0 + median_tv.clip(lower=0))
    if scheme == "liquidity":
        return median_tv.clip(lower=0) * coverage
    raise ValueError(f"unknown weighting scheme {scheme!r}")


def select_constituents(
    config: IndexConfig,
    ranked: pd.Series,                # eligible items ranked (desc) by median_tv
    previous: set[int] | None,
) -> list[int]:
    if config.universe_size is None:
        return list(ranked.index)
    n = config.universe_size
    if not config.buffer or not previous:
        return list(ranked.index[:n])
    enter_rank = int(n * (1 - config.buffer))
    exit_rank = int(n * (1 + config.buffer))
    order = list(ranked.index)
    rank_of = {item: i for i, item in enumerate(order)}
    keep = [i for i in order[:exit_rank] if i in previous]
    add = [i for i in order[:enter_rank] if i not in previous]
    chosen = (keep + add)[: n]
    if len(chosen) < n:  # fill remaining seats by rank
        for i in order:
            if i not in chosen:
                chosen.append(i)
            if len(chosen) == n:
                break
    return sorted(chosen, key=lambda i: rank_of[i])


def simulate(
    config: IndexConfig,
    price: pd.DataFrame,          # date x item, blended daily price (raw, unfilled)
    traded_value: pd.DataFrame,   # date x item, gp notional (NaN = no trade)
    unit_volume: pd.DataFrame | None = None,  # date x item, units traded
    first_obs: pd.Series | None = None,   # item -> first date ever priced
    start: pd.Timestamp | None = None,
    volume_panels: bool = False,  # True for wiki-feed data: never mix source panels' volumes
    volume_gaps_unknown: bool = False,  # True for Weirdgloop: a day without a volume isn't a day without trade
) -> IndexResult:
    """Backtest one index configuration. price/traded_value must share a full
    daily calendar index. Pass volume_panels=True for wiki real-time data (not
    for Weirdgloop, whose volume is the game's own and did not change)."""
    calendar = price.index
    if first_obs is None:
        first_obs = price.notna().idxmax().where(price.notna().any())
    default_start = calendar[0] + pd.Timedelta(days=max(SELECTION_LOOKBACK, config.min_history_days))
    start = start or default_start
    if start >= calendar[-1]:
        raise ValueError("not enough history for the requested start date")

    # Valuation prices freeze at the last known price indefinitely (a constituent
    # that stops trading holds its last price until the next rebalance removes
    # it, like a halted stock) — never valued at zero. Eligibility uses the
    # stricter FF_LIMIT so items without a recent price can't (re-)enter.
    #
    # The anomalous-price policy is applied ONCE to the whole matrix so that
    # path-dependent policies (freeze, circuit breaker) behave consistently
    # across rebalance boundaries. Selection still ranks on RAW data.
    if config.winsorize_daily is None:
        price_val = price.ffill()
    else:
        from ge500.analytics.anomaly import POLICIES

        price_val = POLICIES[config.valuation_policy](
            price, limit=config.winsorize_daily, volume=unit_volume)
    price_recent = price.ffill(limit=FF_LIMIT)
    rebalances = rebalance_schedule(calendar, config.rebalance, start)

    values = pd.Series(np.nan, index=calendar, dtype=float)
    weights_frames: list[pd.DataFrame] = []
    contribution_frames: list[pd.DataFrame] = []
    caps: dict[pd.Timestamp, float | None] = {}
    # Items whose valuation is still on its way to the market price. Bought now, they would carry the rest of a
    # move from before they joined into the index.
    catching_up = None
    if config.winsorize_daily is not None and config.valuation_policy == "F_circuit_breaker":
        catching_up = (price_val / price.ffill() - 1.0).abs() > 1e-9
    turnover: dict[pd.Timestamp, float] = {}
    target_weights: dict[pd.Timestamp, pd.Series] = {}
    volume_panel: dict[pd.Timestamp, str] = {}
    stale_frac = pd.Series(np.nan, index=calendar, dtype=float)

    level = config.base_value
    prev_members: set[int] | None = None
    prev_drifted: pd.Series | None = None

    for k, reb_date in enumerate(rebalances):
        info_end = reb_date - pd.Timedelta(days=1)          # information cutoff: T-1
        window = slice(info_end - pd.Timedelta(days=SELECTION_LOOKBACK - 1), info_end)
        tv_win = traded_value.loc[window]
        px_win = price.loc[window]

        # Volume statistics come from one source panel only (see module doc).
        vol_days = tv_win.index
        if volume_panels:
            vol_days = tv_win.index[volume_window_mask(tv_win.index, PANEL_MIN_DAYS)]
            if len(vol_days):
                volume_panel[reb_date] = str(day_panels(vol_days[-1:])[0])
        tv_sel = tv_win.loc[vol_days]
        if volume_gaps_unknown:          # judged on the days the source reported, if those are enough
            median_tv = tv_sel.median().where(tv_sel.notna().mean() >= config.min_trading_frac)
        else:
            median_tv = tv_sel.fillna(0.0).median()
        if unit_volume is not None:
            units_sel = unit_volume.loc[vol_days]
            median_units = (units_sel if volume_gaps_unknown else units_sel.fillna(0.0)).median()
        else:  # approximation when unit volumes are not supplied
            median_units = (tv_sel / px_win.loc[vol_days]).fillna(0.0).median()
        coverage = px_win.notna().mean()
        history_days = (info_end - first_obs).dt.days

        eligible = (
            (history_days >= config.min_history_days)
            & (coverage >= config.min_trading_frac)
            & (median_tv >= config.min_median_tv)
            & price_recent.loc[info_end].notna()             # must have a recent price
        )
        if config.max_daily_vol is not None:
            ret_std = px_win.pct_change().std()
            eligible &= ret_std.notna() & (ret_std <= config.max_daily_vol)
        if catching_up is not None:
            waiting = catching_up.loc[info_end]
            eligible &= ~(waiting & ~waiting.index.isin(prev_members or ()))
        eligible = eligible.fillna(False)
        ranked = median_tv[eligible].sort_values(ascending=False)
        if len(ranked) < 5:
            raise ValueError(f"{config.name}: only {len(ranked)} eligible items at {reb_date.date()}")

        members = select_constituents(config, ranked, prev_members)
        w = raw_weights(config.weighting, median_tv[members], median_units[members],
                        coverage[members])
        w = w / w.sum()
        caps[reb_date] = config.cap_for(len(members))
        if caps[reb_date]:
            w = apply_cap(w, caps[reb_date])

        # Turnover vs the previous basket's drifted weights (one-way).
        if prev_drifted is not None:
            union = w.index.union(prev_drifted.index)
            turnover[reb_date] = 0.5 * float(
                (w.reindex(union, fill_value=0.0) - prev_drifted.reindex(union, fill_value=0.0))
                .abs().sum())
        target_weights[reb_date] = w

        # Index shares fixed for the period. Chaining the new basket off the
        # pre-rebalance level is the divisor adjustment: constituent changes
        # can never jump the index.
        basket_px0 = price_val.loc[info_end, w.index]
        shares = w * level / basket_px0
        period_end = rebalances[k + 1] if k + 1 < len(rebalances) else calendar[-1] + pd.Timedelta(days=1)
        period = calendar[(calendar >= reb_date) & (calendar < period_end)]

        px = price_val.loc[period, w.index]
        pv = (px * shares).sum(axis=1)
        base_pv = float((shares * basket_px0).sum())         # equals `level` by construction
        series = pv / base_pv * level
        values.loc[period] = series

        # What each constituent moved the index by: its shares times its change in valuation price, over the level
        # of the day before. On a rebalance day the change is counted from the price the new basket was bought at.
        change = px.diff()
        change.iloc[0] = px.iloc[0] - basket_px0
        before = series.shift(1)
        before.iloc[0] = level
        contribution_frames.append(change.mul(shares, axis=1).div(before, axis=0))

        drift = px.mul(shares, axis=1)
        drift = drift.div(drift.sum(axis=1), axis=0)
        weights_frames.append(drift)
        stale = price.loc[period, w.index].isna()            # ffilled that day
        stale_frac.loc[period] = (drift * stale).sum(axis=1)

        level = float(series.iloc[-1])
        prev_members = set(w.index)
        prev_drifted = drift.iloc[-1]

    # Anchor: the base level sits on the day before the first effective period
    # (the pricing date of the first basket), so the series opens at exactly
    # base_value and the first period day already carries a market return.
    anchor = rebalances[0] - pd.Timedelta(days=1)
    if anchor in values.index:
        values.loc[anchor] = config.base_value

    weights = pd.concat(weights_frames).sort_index()
    values = values.dropna().sort_index()
    return IndexResult(
        config=config, values=values, weights=weights,
        rebalance_dates=rebalances, turnover=pd.Series(turnover),
        target_weights=target_weights, stale_fraction=stale_frac.dropna(),
        volume_panel=volume_panel, caps=caps,
        contributions=pd.concat(contribution_frames).sort_index(),
    )


# ---- summary metrics -------------------------------------------------------------

def summarize(result: IndexResult) -> dict:
    v = result.values
    returns = v.pct_change().dropna()
    running_max = v.cummax()
    drawdown = v / running_max - 1.0
    w = result.weights
    hhi = (w ** 2).sum(axis=1)
    top1 = w.max(axis=1)
    top10 = w.apply(lambda row: row.nlargest(10).sum(), axis=1)

    return {
        "name": result.config.name,
        "start": v.index[0].date(),
        "end": v.index[-1].date(),
        "final_value": round(float(v.iloc[-1]), 2),
        "cumulative_return": round(float(v.iloc[-1] / v.iloc[0] - 1.0), 4),
        "ann_volatility": round(float(returns.std() * np.sqrt(365)), 4),
        "max_drawdown": round(float(drawdown.min()), 4),
        "avg_turnover": round(float(result.turnover.mean()), 4) if len(result.turnover) else np.nan,
        "avg_effective_n": round(float((1.0 / hhi).mean()), 1),
        "avg_top1_weight": round(float(top1.mean()), 4),
        "max_top1_weight": round(float(top1.max()), 4),
        "avg_top10_weight": round(float(top10.mean()), 4),
        "avg_constituents": round(float(w.notna().sum(axis=1).mean()), 1),
        "avg_stale_weight": round(float(result.stale_fraction.mean()), 4),
        "n_rebalances": len(result.rebalance_dates),
    }


def top10_return_share(result: IndexResult) -> float:
    """Fraction of total |daily index return| contributed by the 10 items with
    the largest average weight."""
    contrib = result.contributions
    top_items = result.weights.mean().nlargest(10).index
    with np.errstate(invalid="ignore"):
        share = contrib[top_items].sum(axis=1).abs().sum() / contrib.abs().sum(axis=1).sum()
    return float(share)
