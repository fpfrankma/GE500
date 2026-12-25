"""Publication layer: chaining, provenance assignment and report determinism."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from ge500.publish.report import compose
from ge500.publish.series import (
    BASE_VALUE, TIER_BACKCAST, TIER_OBSERVED, TIER_RECONSTRUCTED, chain,
    sector_code, sector_slug,
)
from ge500.publish.store import slugify


def series(start: str, periods: int, first: float, step: float) -> pd.Series:
    idx = pd.date_range(start, periods=periods, freq="D")
    return pd.Series([first + step * i for i in range(periods)], index=idx)


class TestChaining:
    def test_chained_series_is_continuous_at_the_junction(self):
        hist = series("2019-01-01", 400, 1000.0, 0.5)
        recent = series("2020-01-01", 100, 1000.0, 2.0)   # own base, different level
        combined, junction = chain(hist, recent)
        assert junction == pd.Timestamp("2020-01-01")
        # The day of the junction moves as the old series did, the day after as the new one did. Levels differ
        # here (1000 against 1182.5), so without the link factor the first of these would be a drop of 15%.
        i = combined.index.get_loc(junction)
        assert combined.iloc[i] / combined.iloc[i - 1] == pytest.approx(
            hist.loc[junction] / hist.loc["2019-12-31"], rel=1e-12)
        assert combined.iloc[i + 1] / combined.iloc[i] == pytest.approx(
            recent.iloc[1] / recent.iloc[0], rel=1e-12)

    def test_chained_series_opens_at_the_base_value(self):
        combined, _ = chain(series("2019-01-01", 400, 1000.0, 0.5),
                            series("2020-01-01", 100, 500.0, 2.0))
        assert combined.iloc[0] == pytest.approx(BASE_VALUE)

    def test_history_before_the_junction_is_untouched_in_shape(self):
        hist = series("2019-01-01", 400, 1000.0, 0.5)
        recent = series("2020-01-01", 100, 77.0, 2.0)
        combined, junction = chain(hist, recent)
        pre = combined.loc[combined.index < junction]
        original = hist.loc[hist.index < junction]
        # identical returns (levels may be rescaled by the rebase)
        pd.testing.assert_series_equal(pre.pct_change().dropna(),
                                       original.pct_change().dropna(),
                                       check_exact=False, rtol=1e-12)

    def test_recent_returns_survive_the_chain(self):
        hist = series("2019-01-01", 400, 1000.0, 0.5)
        recent = series("2020-01-01", 100, 50.0, 1.0)
        combined, junction = chain(hist, recent)
        post = combined.loc[combined.index >= junction]
        pd.testing.assert_series_equal(post.pct_change().dropna(),
                                       recent.pct_change().dropna(),
                                       check_exact=False, rtol=1e-12)

    def test_no_overlap_falls_back_to_the_recent_series_alone(self):
        hist = series("2019-01-01", 10, 1000.0, 1.0)
        recent = series("2025-01-01", 10, 500.0, 1.0)
        combined, junction = chain(hist, recent)
        assert junction == recent.index[0]
        assert len(combined) == len(recent)
        assert combined.iloc[0] == pytest.approx(BASE_VALUE)


class TestProvenance:
    class FakeDatasets:
        observed_start = pd.Timestamp("2026-09-01")

        def provenance_of(self, date, junction):
            from ge500.publish.series import Datasets
            return Datasets.provenance_of(self, date, junction)

    def test_tiers_follow_the_source_of_each_date(self):
        ds = self.FakeDatasets()
        junction = pd.Timestamp("2025-11-26")
        assert ds.provenance_of(pd.Timestamp("2020-05-01"), junction) == (
            TIER_RECONSTRUCTED, "weirdgloop")
        assert ds.provenance_of(pd.Timestamp("2026-01-05"), junction) == (
            TIER_RECONSTRUCTED, "wiki_timeseries")
        assert ds.provenance_of(pd.Timestamp("2026-09-05"), junction) == (
            TIER_OBSERVED, "wiki_collector")

    def test_nothing_before_the_collector_start_is_ever_observed(self):
        ds = self.FakeDatasets()
        junction = pd.Timestamp("2025-11-26")
        for date in pd.date_range("2019-01-01", "2026-08-31", freq="60D"):
            tier, _ = ds.provenance_of(date, junction)
            assert tier != TIER_OBSERVED

    def test_a_backfilled_day_after_the_collector_start_is_not_observed(self):
        """Tiers follow the rows, not just the calendar: a day the collector missed
        and /timeseries later filled is reconstructed, even after observed_start."""
        ds = self.FakeDatasets()
        ds.non_observed_dates = {pd.Timestamp("2026-09-20")}
        junction = pd.Timestamp("2025-11-26")
        assert ds.provenance_of(pd.Timestamp("2026-09-20"), junction) == (
            TIER_RECONSTRUCTED, "wiki_timeseries")
        assert ds.provenance_of(pd.Timestamp("2026-09-21"), junction) == (
            TIER_OBSERVED, "wiki_collector")

    def test_a_day_without_any_row_is_not_observed(self):
        ds = self.FakeDatasets()
        ds.empty_dates = {pd.Timestamp("2026-09-20")}
        assert ds.provenance_of(pd.Timestamp("2026-09-20"), pd.Timestamp("2025-11-26")) == (
            TIER_RECONSTRUCTED, "carried_forward")

    def test_backcast_is_never_produced_by_the_chained_path(self):
        """BACKCAST can only come from a forced tier on its own index code, so a
        chained GE500/GE500EW series can never carry it."""
        ds = self.FakeDatasets()
        junction = pd.Timestamp("2025-11-26")
        tiers = {ds.provenance_of(d, junction)[0]
                 for d in pd.date_range("2015-01-01", "2026-09-01", freq="90D")}
        assert TIER_BACKCAST not in tiers


class TestNaming:
    @pytest.mark.parametrize("sector,code,slug", [
        ("Melee Equipment", "SEC_MELEE_EQUIPMENT", "melee-equipment"),
        ("Runes, Ammunition & Charges", "SEC_RUNES__AMMUNITION___CHARGES",
         "runes-ammunition-charges"),
        ("Food & Potions", "SEC_FOOD___POTIONS", "food-potions"),
    ])
    def test_sector_code_and_slug(self, sector, code, slug):
        assert sector_code(sector) == code
        assert sector_slug(sector) == slug

    def test_slugs_are_url_safe_and_stable(self):
        assert slugify("Abyssal whip") == "abyssal-whip"
        assert slugify("Saradomin brew(4)") == "saradomin-brew-4"
        assert slugify("3rd Age amulet") == "3rd-age-amulet"
        assert slugify("") == "item"


class TestReportComposition:
    @staticmethod
    def facts(ret, pct_up, ew_ret=None):
        return {
            "date": "2026-09-07",
            "ge500": {"value": 712.71, "ret_1d": ret, "provenance": "OBSERVED",
                      "constituents": 500},
            "ge500_equal": None if ew_ret is None else {"value": 1337.95, "ret_1d": ew_ret},
            "breadth": {"pct_up": pct_up, "n_comparable": 516},
            "sectors": [{"sector": "Raw Materials", "name": "Raw Materials", "ret_1d": 0.027},
                        {"sector": "Melee Equipment", "name": "Melee Equipment",
                         "ret_1d": -0.014}],
            "top_contributors": [{"item_id": 1, "name": "Item A", "slug": "a",
                                  "contribution": 0.001, "weight": 0.02, "ret_1d": 0.05,
                                  "sector": "Raw Materials"}],
            "bottom_contributors": [{"item_id": 2, "name": "Item B", "slug": "b",
                                     "contribution": -0.002, "weight": 0.02,
                                     "ret_1d": -0.09, "sector": "Melee Equipment"}],
            "activity_gp_7d": 3.64e12,
        }

    def test_headline_quotes_the_published_level(self):
        headline, _summary, _paras = compose(self.facts(-0.0015, 0.45))
        assert "712.71" in headline

    def test_direction_matches_the_sign(self):
        assert "higher" in compose(self.facts(0.014, 0.61))[0]
        assert "lower" in compose(self.facts(-0.014, 0.39))[0]

    def test_breadth_disagreement_is_called_out(self):
        _h, _s, paras = compose(self.facts(-0.008, 0.61))
        text = " ".join(paras)
        assert "disagreed" in text
        assert "61%" in text

    @pytest.mark.parametrize("ret,up,down,said", [
        (-0.03, 0.46, 0.38, "Breadth disagreed with the headline"),     # fewer than half rose, yet more rose than fell
        (-0.03, 0.30, 0.60, "Breadth confirmed the move"),
        (0.03, 0.30, 0.60, "Breadth disagreed with the headline"),
        (0.001, 0.30, 0.60, "Breadth: "), (-0.03, 0.44, 0.46, "Breadth: ")])   # nothing to confirm; no majority
    def test_breadth_counts_the_items_that_fell(self, ret, up, down, said):
        f = self.facts(ret, up)
        f["breadth"]["pct_down"] = down
        _, _, paras = compose(f)
        (line,) = [p for p in paras if p.startswith("Breadth")]
        assert line.startswith(said) and f"{down * 100:.0f}% declined" in line

    def test_breadth_agreement_is_stated_as_confirmation(self):
        _h, _s, paras = compose(self.facts(0.014, 0.72))
        assert "confirmed" in " ".join(paras)

    def test_equal_weight_gap_is_reported_when_material(self):
        _h, _s, paras = compose(self.facts(-0.015, 0.40, ew_ret=0.010))
        assert "Equal Weight" in " ".join(paras)

    def test_no_equal_weight_sentence_when_the_gap_is_trivial(self):
        _h, _s, paras = compose(self.facts(-0.0150, 0.40, ew_ret=-0.0151))
        assert "Equal Weight" not in " ".join(paras)

    def test_sector_leaders_are_named_from_the_data(self):
        _h, _s, paras = compose(self.facts(0.01, 0.6))
        text = " ".join(paras)
        assert "Raw Materials" in text and "Melee Equipment" in text

    def test_composition_is_deterministic(self):
        f = self.facts(0.01, 0.6, ew_ret=0.02)
        assert compose(f) == compose(f)

    def test_every_percentage_in_the_prose_comes_from_the_facts(self):
        """Guard against a template inventing a figure: each percentage in the
        text must be traceable to a value in facts."""
        import re

        f = self.facts(-0.0296, 0.45, ew_ret=0.0005)
        _h, _s, paras = compose(f)
        allowed = {
            f"{f['ge500']['ret_1d'] * 100:+.2f}%",
            f"{f['ge500_equal']['ret_1d'] * 100:+.2f}%",
            f"{f['breadth']['pct_up'] * 100:.0f}%",
            f"{f['sectors'][0]['ret_1d'] * 100:+.2f}%",
            f"{f['sectors'][-1]['ret_1d'] * 100:+.2f}%",
            f"{f['bottom_contributors'][0]['contribution'] * 100:+.3f}%",
            f"{f['bottom_contributors'][0]['weight'] * 100:.1f}%",
        }
        found = re.findall(r"[+-]?\d+\.?\d*%", " ".join(paras))
        assert set(found) <= allowed, f"unexplained figures: {set(found) - allowed}"


def test_days_without_a_trade_count_in_the_median():
    from ge500.publish.store import per_day_median
    rows = pd.DataFrame({"item_id": [1, 1, 2, 2, 2], "traded_value": [900.0, 900, 5, 7, 6]})
    med = per_day_median(rows, "traded_value", 3)
    assert med[1] == 900 and med[2] == 6         # traded on two days of three, and on all
    assert per_day_median(rows, "traded_value", 30)[1] == 0   # two days in thirty is not liquid


def test_history_stops_where_the_wiki_run_takes_over():
    from ge500.publish.series import until
    days = pd.date_range("2026-01-01", periods=10)
    m = pd.DataFrame({1: range(10)}, index=days)
    a, b = until(days[4], m, m * 2)
    assert a.index[-1] == b.index[-1] == days[4] and len(a) == 5
