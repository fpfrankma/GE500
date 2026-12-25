"""Anomalous-price analysis and index valuation policies.

The displayed/raw item price is NEVER modified by anything here. These policies
decide only what price the INDEX uses to value a constituent on a given day.

Empirical question: a hard +/-50% winsorization is manipulation-resistant, but
does it also suppress genuine update-driven repricing? To answer that we first
classify every large move on evidence available at the time (volume, liquidity,
price-formation quality, what the rest of the sector did) plus, for study
purposes only, what happened next.

Policies compared
  A raw              no treatment (baseline)
  B winsorize        clip each constituent's daily return to +/-LIMIT; the
                     index never catches up to a clipped move
  C freeze           on a suspicious print, hold the previous valuation price
                     until price formation looks valid again
  D reference        substitute a trailing median price on suspicious prints
  E confirmed        allow a >LIMIT move only once volume and the next
                     observation confirm it (NOTE: uses t+1 information, so it
                     is only implementable as a revised or one-day-lagged index)
  F circuit_breaker  move the valuation price toward the true price with a
                     daily speed limit: index_px[t] = index_px[t-1] *
                     (1 + clip(raw_px[t]/index_px[t-1] - 1, -L, +L)).
                     A genuine repricing is admitted over consecutive days; a
                     transient spike is never fully admitted and unwinds by
                     itself. Uses no future information.
"""

from __future__ import annotations

import logging

import numpy as np
import pandas as pd

from ge500.source_panels import day_panels

log = logging.getLogger(__name__)

DEFAULT_LIMIT = 0.50
MOVE_THRESHOLDS = [0.25, 0.50, 0.75, 1.00]
PERSIST_TOL = 0.15     # next-day price within this of the new level = persisted
REVERT_FRAC = 0.50     # next-day retraced at least this much of the move = reverted


# --------------------------------------------------------------------------------
# anomaly classification
# --------------------------------------------------------------------------------

def find_large_moves(stats: pd.DataFrame, sectors: pd.DataFrame,
                     min_traded_value: float = 10_000_000.0,
                     thresholds: list[float] | None = None) -> pd.DataFrame:
    """Every large daily move among items liquid enough to be index-eligible.

    stats: daily_price_stats frame (item_id, date, representative_price,
           traded_value, total_volume, return_1d, source_quality)
    """
    thresholds = thresholds or MOVE_THRESHOLDS
    df = stats.copy()
    df["date"] = pd.to_datetime(df["date"])
    df = df.sort_values(["item_id", "date"])

    g = df.groupby("item_id", sort=False)
    df["prev_price"] = g["representative_price"].shift(1)
    df["next_price"] = g["representative_price"].shift(-1)
    df["next_date"] = g["date"].shift(-1)
    # What is usual for an item's volume comes from the days of the same source only.
    by_source = df.groupby(["item_id", df["date"].map(dict(zip(
        df["date"].unique(), day_panels(df["date"].unique()))))], sort=False)
    df["median_tv_30d"] = by_source["traded_value"].transform(
        lambda s: s.rolling(30, min_periods=5).median().shift(1))
    df["median_vol_30d"] = by_source["total_volume"].transform(
        lambda s: s.rolling(30, min_periods=5).median().shift(1))
    df["history_days"] = g.cumcount()

    # liquidity gate: only moves in items that could actually be constituents
    liquid = df["median_tv_30d"] >= min_traded_value
    big = df["return_1d"].abs() >= min(thresholds)
    # consecutive-day comparisons only
    contiguous = (df["date"] - g["date"].shift(1)).dt.days.eq(1)
    cand = df[liquid & big & contiguous].copy()
    if cand.empty:
        return cand

    cand["volume_ratio"] = cand["total_volume"] / cand["median_vol_30d"].replace(0, np.nan)
    cand["one_sided"] = cand["source_quality"] != "two_sided"

    # what happened next (study-only; never used by a live-implementable policy)
    next_contiguous = (cand["next_date"] - cand["date"]).dt.days.eq(1)
    ret_next = cand["next_price"] / cand["representative_price"] - 1.0
    cand["next_day_return"] = ret_next.where(next_contiguous)
    cand["persisted"] = (cand["next_day_return"].abs() <= PERSIST_TOL) & next_contiguous
    # retraced at least REVERT_FRAC of the original move, in the opposite direction
    retrace = -cand["next_day_return"] / cand["return_1d"].replace(0, np.nan)
    cand["reverted"] = (retrace >= REVERT_FRAC) & next_contiguous

    # neighbour behaviour: median absolute move of the same sector that day
    sec = sectors.set_index("item_id")["sector"]
    df["sector"] = df["item_id"].map(sec)
    sector_median = (df[liquid].groupby(["date", "sector"])["return_1d"]
                     .median().rename("sector_median_move"))
    cand["sector"] = cand["item_id"].map(sec)
    cand = cand.merge(sector_median, left_on=["date", "sector"], right_index=True, how="left")
    cand["moved_with_sector"] = (
        (cand["sector_median_move"].abs() >= 0.05)
        & (np.sign(cand["sector_median_move"]) == np.sign(cand["return_1d"])))

    cand["bucket"] = pd.cut(cand["return_1d"].abs(),
                            bins=thresholds + [np.inf],
                            labels=[f">={t:.0%}" for t in thresholds], right=False)
    cand["classification"] = classify(cand)
    return cand


def classify(c: pd.DataFrame) -> pd.Series:
    """Label each large move. Order matters: first matching label wins."""
    out = pd.Series("unclassified", index=c.index)
    thin = (c["volume_ratio"].fillna(0) < 1.0) & (c["one_sided"] | (c["total_volume"] < 10))
    out[thin] = "thin_print"
    out[(out == "unclassified") & c["reverted"].fillna(False)] = "transient_spike"
    out[(out == "unclassified") & c["moved_with_sector"].fillna(False)
        & c["persisted"].fillna(False)] = "sector_repricing"
    out[(out == "unclassified") & c["persisted"].fillna(False)
        & (c["volume_ratio"].fillna(0) >= 1.0)] = "confirmed_repricing"
    out[(out == "unclassified") & c["persisted"].fillna(False)] = "persisted_low_volume"
    return out


def summarize_moves(moves: pd.DataFrame) -> pd.DataFrame:
    if moves.empty:
        return pd.DataFrame()
    rows = []
    for (bucket, label), g in moves.groupby(["bucket", "classification"], observed=True):
        rows.append({
            "bucket": str(bucket), "classification": label, "n": len(g),
            "median_abs_move": round(float(g["return_1d"].abs().median()), 3),
            "median_volume_ratio": round(float(g["volume_ratio"].median()), 2),
            "pct_one_sided": round(float(g["one_sided"].mean()), 3),
            "pct_persisted": round(float(g["persisted"].mean()), 3),
            "pct_reverted": round(float(g["reverted"].mean()), 3),
            "median_traded_value": round(float(g["median_tv_30d"].median())),
            "n_items": g["item_id"].nunique(),
        })
    return pd.DataFrame(rows).sort_values(["bucket", "n"], ascending=[True, False])


# --------------------------------------------------------------------------------
# valuation policies: raw price matrix -> valuation price matrix
# --------------------------------------------------------------------------------

def policy_raw(price: pd.DataFrame, **_) -> pd.DataFrame:
    return price.ffill()


def policy_winsorize(price: pd.DataFrame, limit: float = DEFAULT_LIMIT, **_) -> pd.DataFrame:
    px = price.ffill()
    rets = px.pct_change().clip(-limit, limit)
    first = px.bfill().iloc[0]
    # .where(px.notna()) keeps the column undefined before the item's first
    # observation instead of back-projecting a price into a period it did not exist.
    return (first * (1.0 + rets.fillna(0.0)).cumprod()).where(px.notna())


def policy_freeze(price: pd.DataFrame, limit: float = DEFAULT_LIMIT,
                  volume: pd.DataFrame | None = None, **_) -> pd.DataFrame:
    """Hold the previous valuation price through a suspicious print; adopt the
    market price again as soon as a move within the limit reappears."""
    px = price.ffill()
    arr = px.to_numpy(copy=True)
    out = np.empty_like(arr)
    out[0] = arr[0]
    for t in range(1, len(arr)):
        prev = out[t - 1]
        cur = arr[t]
        with np.errstate(invalid="ignore", divide="ignore"):
            move = np.abs(cur / prev - 1.0)
        # move is NaN on an item's first observation, so `suspicious` is False
        # there and the series seeds from the market price.
        suspicious = np.isfinite(move) & (move > limit)
        out[t] = np.where(suspicious | ~np.isfinite(cur), prev, cur)
    return pd.DataFrame(out, index=px.index, columns=px.columns)


def policy_reference(price: pd.DataFrame, limit: float = DEFAULT_LIMIT,
                     window: int = 7, **_) -> pd.DataFrame:
    """Substitute a trailing median (information available at t) when the print
    deviates from it by more than the limit."""
    px = price.ffill()
    ref = px.rolling(window, min_periods=2).median().shift(1)
    with np.errstate(invalid="ignore", divide="ignore"):
        dev = (px / ref - 1.0).abs()
    return px.where(~(dev > limit).fillna(False), ref)


def policy_confirmed(price: pd.DataFrame, limit: float = DEFAULT_LIMIT,
                     volume: pd.DataFrame | None = None, **_) -> pd.DataFrame:
    """Admit a >limit move only if the NEXT observation holds near the new level
    and volume was elevated. Uses t+1 information: implementable only as a
    revised or one-day-lagged index, never as a same-day live value."""
    px = price.ffill()
    move = (px / px.shift(1) - 1.0)
    big = move.abs() > limit
    next_ret = (px.shift(-1) / px - 1.0)
    holds = next_ret.abs() <= PERSIST_TOL
    if volume is not None:
        med = volume.rolling(30, min_periods=5).median().shift(1)
        confirmed = holds & (volume >= med)
    else:
        confirmed = holds
    admit = ~big | confirmed.fillna(False)
    rets = move.where(admit, 0.0)
    first = px.bfill().iloc[0]
    return (first * (1.0 + rets.fillna(0.0)).cumprod()).where(px.notna())


def policy_circuit_breaker(price: pd.DataFrame, limit: float = DEFAULT_LIMIT,
                           **_) -> pd.DataFrame:
    """Daily speed limit toward the true price.

        index_px[t] = index_px[t-1] * (1 + clip(raw[t]/index_px[t-1] - 1, -L, L))

    Genuine repricing is admitted over consecutive days; a spike that reverts is
    never fully admitted. No future information is used.
    """
    px = price.ffill()
    arr = px.to_numpy()
    out = np.empty_like(arr)
    out[0] = arr[0]
    for t in range(1, len(arr)):
        prev = out[t - 1]
        cur = arr[t]
        with np.errstate(invalid="ignore", divide="ignore"):
            gap = cur / prev - 1.0
        nxt = prev * (1.0 + np.clip(gap, -limit, limit))
        # An item's first observation must SEED the series: with no previous
        # valuation price there is no gap to rate-limit. Without this the whole
        # column stays NaN forever (every item that starts after day 0).
        seeding = ~np.isfinite(prev) & np.isfinite(cur)
        out[t] = np.where(seeding, cur, np.where(np.isfinite(nxt), nxt, prev))
    return pd.DataFrame(out, index=px.index, columns=px.columns)


POLICIES = {
    "A_raw": policy_raw,
    "B_winsorize": policy_winsorize,
    "C_freeze": policy_freeze,
    "D_reference": policy_reference,
    "E_confirmed": policy_confirmed,
    "F_circuit_breaker": policy_circuit_breaker,
}
USES_FUTURE_INFO = {"E_confirmed"}


def evaluate_policies(price: pd.DataFrame, volume: pd.DataFrame,
                      moves: pd.DataFrame, limit: float = DEFAULT_LIMIT) -> pd.DataFrame:
    """Score each policy on suppression of genuine moves vs blocking of bad ones.

    admitted_fraction = median over events of |policy move| / |raw move| on the
    event day and the two days after (so a policy that admits a move gradually
    still gets credit for it).
    """
    # Only moves LARGER than the limit can distinguish the policies at all —
    # below it every policy is the identity, and including those events drags
    # every score to 1.0 and hides the differences.
    rows = []
    acts = moves["return_1d"].abs() > limit
    genuine = moves[acts & moves["classification"].isin(
        ["confirmed_repricing", "sector_repricing"])]
    bad = moves[acts & moves["classification"].isin(["thin_print", "transient_spike"])]

    for name, fn in POLICIES.items():
        valued = fn(price, limit=limit, volume=volume)
        rows.append({
            "policy": name,
            "uses_future_info": name in USES_FUTURE_INFO,
            # genuine moves persist, so measure how much of the SETTLED move is
            # in the valuation three days later
            "genuine_admitted_day1": _admitted(valued, price, genuine, mode="day1"),
            "genuine_admitted_by_day3": _admitted(valued, price, genuine, mode="settled"),
            # bad moves revert, so the settled denominator collapses; measure
            # instead the PEAK of the spike the policy let through
            "bad_peak_admitted": _admitted(valued, price, bad, mode="peak"),
            "median_abs_deviation_from_raw": round(float(
                (valued / price.ffill() - 1.0).abs().stack().median()), 5),
            "n_genuine": len(genuine), "n_bad": len(bad),
        })
    out = pd.DataFrame(rows)
    out["selectivity"] = (out["genuine_admitted_by_day3"]
                          - out["bad_peak_admitted"]).round(3)
    return out


def _admitted(valued: pd.DataFrame, price: pd.DataFrame, events: pd.DataFrame,
              mode: str = "settled", horizon: int = 3) -> float:
    """Median fraction of an event's raw move that the policy admitted.

    mode='day1'     fraction admitted on the event day itself
    mode='settled'  fraction of the day+horizon move admitted by day+horizon
                    (the right question for moves that persist)
    mode='peak'     largest fraction of the EVENT-DAY move admitted at any point
                    up to day+horizon (the right question for spikes that
                    revert, whose settled move is ~0 and would flatter every
                    policy to 1.0)
    """
    if events.empty:
        return float("nan")
    px = price.ffill()
    fracs = []
    for r in events.itertuples():
        if r.item_id not in valued.columns:
            continue
        try:
            i = valued.index.get_loc(pd.Timestamp(r.date))
        except KeyError:
            continue
        if i == 0 or i + horizon >= len(valued):
            continue
        col_v = valued[r.item_id].to_numpy()
        col_p = px[r.item_id].to_numpy()
        base_v, base_p = col_v[i - 1], col_p[i - 1]
        if not (np.isfinite(base_v) and np.isfinite(base_p)) or base_v == 0 or base_p == 0:
            continue
        if mode == "peak":
            denom = col_p[i] / base_p - 1.0
            if not np.isfinite(denom) or abs(denom) < 1e-9:
                continue
            window = col_v[i:i + horizon + 1] / base_v - 1.0
            window = window[np.isfinite(window)]
            if not len(window):
                continue
            num = window[np.argmax(np.abs(window))]
        else:
            j = i if mode == "day1" else i + horizon
            denom = col_p[j] / base_p - 1.0
            num = col_v[j] / base_v - 1.0
            if not np.isfinite(denom) or abs(denom) < 1e-9:
                continue
        if not np.isfinite(num):
            continue
        fracs.append(np.clip(num / denom, -1.0, 2.0))
    return round(float(np.median(fracs)), 3) if fracs else float("nan")
