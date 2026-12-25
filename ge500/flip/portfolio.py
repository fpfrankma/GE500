"""Capital allocation across flips.

The constraint that actually binds is not capital — it is the Grand Exchange
offer slots. A members account has 8. Each item you are working occupies one
slot (buy, then sell on the same slot), so you can run at most 8 items at a
time regardless of how rich you are.

Most flipping tools rank items by margin and stop there, which is the wrong
optimisation. The right question is:

    given C gold and S slots, which S items maximise total gold per hour?

That is a bounded knapsack. Values (gp/hour) and weights (capital required) both
come from the backtest, never from an instantaneous quoted margin.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import numpy as np
import pandas as pd

log = logging.getLogger(__name__)

FREE_SLOTS = 3
MEMBER_SLOTS = 8


@dataclass
class Allocation:
    items: pd.DataFrame
    capital: float
    slots: int
    capital_used: float
    gp_per_hour: float

    @property
    def capital_idle(self) -> float:
        return self.capital - self.capital_used

    @property
    def daily_gp(self) -> float:
        return self.gp_per_hour * 24

    @property
    def return_on_deployed(self) -> float:
        return self.gp_per_hour / self.capital_used if self.capital_used else 0.0

    def summary(self) -> str:
        return (f"{len(self.items)}/{self.slots} slots · "
                f"{self.capital_used / 1e6:,.1f}M of {self.capital / 1e6:,.1f}M deployed · "
                f"{self.gp_per_hour / 1e6:,.2f}M gp/hour · "
                f"{self.daily_gp / 1e6:,.0f}M gp/day (24h of quoting)")


def allocate(backtest: pd.DataFrame, capital: float, slots: int = MEMBER_SLOTS,
             min_gp_per_hour: float = 0.0,
             min_round_trips: int = 5,
             min_win_rate: float = 0.60) -> Allocation:
    """Pick the basket of items maximising gold per hour.

    `backtest` must carry gp_per_hour and capital_required per item — both
    measured by simulation, so an item whose quoted spread never actually filled
    scores zero here and is never selected.

    `min_win_rate` exists because of a specific walk-forward failure: selecting
    purely on measured gold-per-hour picked up Black chinchompa, which earned
    8,812 gp/hour in the selection window on a 43% win rate and then lost 19,613
    gp/hour in the following one. A high rate earned from few, lucky trips does
    not repeat; a high win rate is the part that does.
    """
    pool = backtest.copy()
    pool = pool[(pool["gp_per_hour"] > min_gp_per_hour)
                & (pool["round_trips"] >= min_round_trips)
                & (pool["win_rate"] >= min_win_rate)
                & (pool["capital_required"] > 0)]
    if pool.empty:
        return Allocation(pool, capital, slots, 0.0, 0.0)

    # Items needing more than the whole bankroll are unusable as-is.
    pool = pool[pool["capital_required"] <= capital]
    if pool.empty:
        return Allocation(pool, capital, slots, 0.0, 0.0)

    chosen = _knapsack(pool, capital, slots)
    used = float(chosen["capital_required"].sum())
    rate = float(chosen["gp_per_hour"].sum())
    return Allocation(chosen, capital, slots, used, rate)


def _knapsack(pool: pd.DataFrame, capital: float, slots: int) -> pd.DataFrame:
    """The basket with the highest gold per hour that fits both the bankroll and the slots.

    Exact, because a greedy choice can earn less with more capital: a second item becomes affordable and pushes out
    a better one. For every number of slots it keeps the baskets that no other basket beats on both cost and rate.
    """
    best = pool.sort_values(["gp_per_hour", "capital_required"], ascending=[False, True])
    if best["capital_required"].head(slots).sum() <= capital:
        return best.head(slots)                     # enough gold for the best of everything
    cost, rate = best["capital_required"].to_numpy(float), best["gp_per_hour"].to_numpy(float)
    # fronts[k]: (cost, rate, chosen rows) of the undominated baskets of k items, cheapest first
    fronts = [(np.zeros(1), np.zeros(1), np.empty((1, 0), dtype=int))]
    for i in range(len(best)):
        grown = []
        for k, (c, r, rows) in enumerate(fronts[:slots]):
            fits = c + cost[i] <= capital
            new = (c[fits] + cost[i], r[fits] + rate[i],
                   np.hstack([rows[fits], np.full((int(fits.sum()), 1), i)]))
            if k + 1 < len(fronts):
                old = fronts[k + 1]
                new = tuple(np.concatenate([a, b]) for a, b in zip(old, new))
            order = np.lexsort((-new[1], new[0]))
            new = tuple(a[order] for a in new)
            ahead = np.concatenate([[-np.inf], np.maximum.accumulate(new[1])[:-1]]) if len(new[1]) else new[1]
            grown.append(tuple(a[new[1] > ahead] for a in new))
        fronts = [fronts[0]] + [front for front in grown if len(front[0])]
    top = max(fronts, key=lambda front: front[1].max())
    return best.iloc[top[2][int(top[1].argmax())]].sort_values("gp_per_hour", ascending=False)


def capital_curve(backtest: pd.DataFrame, slots: int = MEMBER_SLOTS,
                  points: tuple[float, ...] = (1e6, 5e6, 1e7, 5e7, 1e8, 5e8, 1e9,
                                               5e9, 1e10, 5e10)) -> pd.DataFrame:
    """How gold-per-hour scales with bankroll.

    This is the answer to "how much can I actually make?" — and it flattens,
    because slots and buy limits cap throughput long before capital does.
    """
    rows = []
    for c in points:
        alloc = allocate(backtest, c, slots)
        rows.append({
            "capital": c,
            "capital_used": alloc.capital_used,
            "items": len(alloc.items),
            "gp_per_hour": alloc.gp_per_hour,
            "gp_per_day": alloc.daily_gp,
            "return_on_deployed_hourly": alloc.return_on_deployed,
        })
    return pd.DataFrame(rows)


def time_to_target(backtest: pd.DataFrame, starting_capital: float, target: float,
                   slots: int = MEMBER_SLOTS, hours_per_day: float = 4.0,
                   max_days: int = 3650) -> pd.DataFrame:
    """Compound the bankroll to a target, re-allocating as capital grows.

    Assumes profits are reinvested and that you actively quote for
    `hours_per_day`. Every other hour of the day earns nothing, which is the
    honest treatment — offers do fill while you are away, but you are not
    re-quoting, and the backtest measures a re-quoting strategy.
    """
    capital = float(starting_capital)
    rows = []
    day = 0
    while capital < target and day < max_days:
        alloc = allocate(backtest, capital, slots)
        if alloc.gp_per_hour <= 0:
            break
        earned = alloc.gp_per_hour * hours_per_day
        capital += earned
        day += 1
        if day <= 10 or day % 10 == 0 or capital >= target:
            rows.append({"day": day, "capital": capital, "earned_today": earned,
                         "items_worked": len(alloc.items),
                         "gp_per_hour": alloc.gp_per_hour})
    return pd.DataFrame(rows)
