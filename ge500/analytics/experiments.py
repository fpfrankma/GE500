"""First macro experiments: broad GE500, equal-weight variant, breadth
composite, trading-activity index, realized-volatility measure, and candidate
CPI baskets. Everything here is EXPERIMENTAL and labeled as such; the realized
volatility measure is realized (historical) volatility — there is no options
market in OSRS, so nothing here is, or is named like, an implied-vol index."""

from __future__ import annotations

import logging

import numpy as np
import pandas as pd

from ge500.source_panels import day_panels, panel_rolling_mean

log = logging.getLogger(__name__)

# ---- CPI candidate baskets ------------------------------------------------------
# Quantities are notional weekly consumption for an archetype, chosen at
# plausible round numbers; the point of the experiment is basket BEHAVIOR
# (stability, item sensitivity), not the archetype's precise budget.

CPI_BASKETS: dict[str, dict[str, int]] = {
    # A regular PvM player's weekly operating costs: food, prayer/combat
    # consumables, offensive runes/ammo.
    "pvm_operating": {
        "Shark": 1000,
        "Anglerfish": 200,
        "Prayer potion(4)": 120,
        "Super restore(4)": 80,
        "Saradomin brew(4)": 60,
        "Super combat potion(4)": 40,
        "Ranging potion(4)": 40,
        "Blood rune": 4000,
        "Death rune": 4000,
        "Chaos rune": 8000,
        "Cannonball": 4000,
    },
    # Common production-skill training inputs.
    "skilling_inputs": {
        "Yew logs": 4000,
        "Magic logs": 1500,
        "Iron ore": 8000,
        "Coal": 8000,
        "Gold ore": 4000,
        "Pure essence": 15000,
        "Grimy ranarr weed": 300,
        "Bow string": 2000,
        "Soft clay": 4000,
        "Oak plank": 1500,
    },
    # A lighter general-player basket of recurring consumables.
    "general_player": {
        "Shark": 300,
        "Prayer potion(4)": 30,
        "Stamina potion(4)": 40,
        "Nature rune": 2000,
        "Law rune": 800,
        "Fire rune": 5000,
        "Cannonball": 1000,
    },
}


def cpi_series(stats: pd.DataFrame, items: pd.DataFrame,
               baskets: dict[str, dict[str, int]] = CPI_BASKETS) -> tuple[pd.DataFrame, pd.DataFrame, list[str]]:
    """Returns (basket cost indices rebased to 100, per-item cost shares of the
    latest date, notes about unresolvable items)."""
    name_to_id = dict(zip(items["name"], items["item_id"]))
    price = stats.pivot(index="date", columns="item_id", values="representative_price")
    price.index = pd.to_datetime(price.index)
    price = price.reindex(pd.date_range(price.index.min(), price.index.max(), freq="D")).ffill(limit=7)

    notes: list[str] = []
    cost_frames: dict[str, pd.Series] = {}
    share_rows = []
    for basket_name, contents in baskets.items():
        parts = {}
        for item_name, qty in contents.items():
            item_id = name_to_id.get(item_name)
            if item_id is None or item_id not in price.columns:
                notes.append(f"{basket_name}: '{item_name}' not resolvable in current data; excluded")
                continue
            parts[item_name] = price[item_id] * qty
        if not parts:
            continue
        cost = pd.DataFrame(parts)
        # Require the full basket to be priceable: partial baskets would fake deflation.
        full = cost.dropna()
        total = full.sum(axis=1)
        cost_frames[basket_name] = total
        latest = full.iloc[-1]
        for item_name, value in latest.items():
            share_rows.append({
                "basket": basket_name, "item": item_name,
                "weekly_cost_gp": round(float(value)),
                "share_of_basket": round(float(value / latest.sum()), 4),
            })
    costs = pd.DataFrame(cost_frames).dropna(how="all")
    rebased = costs.apply(lambda col: 100 * col / col.loc[col.first_valid_index()])
    return rebased, pd.DataFrame(share_rows), notes


# ---- macro measures --------------------------------------------------------------

def trading_activity_index(tv_matrix: pd.DataFrame) -> pd.Series:
    """Total gp traded per day across all items, 7d mean, rebased to 100 at the
    first full week of each source. Measures activity, not price. The levels of
    two sources can't be compared, so the index starts again when the source changes."""
    smooth = panel_rolling_mean(tv_matrix.sum(axis=1), 7, 4)
    first = smooth.groupby(day_panels(smooth.index)).transform("first")
    return (100 * smooth / first).rename("activity_index")


def realized_volatility(index_values: pd.Series, window: int = 30) -> pd.Series:
    """Annualized trailing realized volatility of the index itself. This is
    HISTORICAL volatility; it is not implied volatility and must not be
    presented as an OSRS 'VIX'."""
    return (index_values.pct_change().rolling(window).std() * np.sqrt(365)).rename("realized_vol")
