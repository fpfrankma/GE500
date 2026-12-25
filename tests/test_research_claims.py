"""Checks, briefs and scripts on a made-up market, where every fact they rest on can be planted or taken away."""

from __future__ import annotations

import re
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from ge500.research import due_diligence as DD
from ge500.research import event_study as ES
from ge500.research import finders, finders_deep, packet, packets_deep, production
from ge500.research.data import EQUIPMENT_SECTORS, SUPPLY_SECTORS, ResearchData

CALENDAR_VARIABLE = "GE500_UPDATES_CSV"
DAYS = pd.date_range("2019-04-01", "2026-11-29", freq="D")
NEX_NAMES = ["Torva full helm", "Zaryte crossbow"]


def path(drift: float, vol: float, seed: int, shocks: dict[str, float] = {}) -> pd.Series:
    """A random walk with a fixed end, and planted moves spread over the seven days from a date."""
    rng = np.random.default_rng(seed)
    r = rng.normal(0, vol, len(DAYS))
    r += (np.log1p(drift) - r.sum()) / len(DAYS)
    out = pd.Series(r, index=DAYS)
    for day, move in shocks.items():
        week = pd.date_range(day, periods=7, freq="D")
        out[week] += np.log1p(move) / 7
    return 1000 * np.exp(out.cumsum())


def market(gear_at_nex: float = -0.13, ranged_at_nex: float = -0.02, melee: float = -0.15, bond_2020: float = -0.25,
           gear_at_other_boss: float = -0.05) -> ResearchData:
    nex, patch, other = "2022-01-06", "2022-01-13", "2023-07-26"        # the fall sets in the day after the release
    common = np.log(path(0.0, 0.006, 99)).diff().fillna(0)             # what all gear has in common, and the index too

    def gear(total: float, vol: float, seed: int, beta: float, at_nex: float) -> pd.Series:
        own = path(total, vol, seed, {nex: at_nex, patch: -0.02, other: gear_at_other_boss})
        return own * np.exp((beta * common).cumsum() - np.linspace(0, beta * float(common.sum()), len(DAYS)))
    values = {
        "GE500": path(-0.05, 0.003, 1, {"2021-11-10": 0.15, "2021-12-10": 0.12, nex: -0.2, "2022-01-17": 0.05})
        * np.exp((0.4 * common).cumsum() - np.linspace(0, 0.4 * float(common.sum()), len(DAYS))),
        "GE500 Equal Weight": path(0.3, 0.003, 2, {nex: -0.05}),
        "Melee Equipment": gear(melee, 0.008, 3, 1.3, gear_at_nex - 0.03),
        "Ranged Equipment": gear(0.2, 0.006, 4, 0.8, ranged_at_nex),
        "Magic Equipment": gear(0.1, 0.006, 5, 0.8, gear_at_nex),
        "Equipment Accessories": gear(0.1, 0.006, 6, 0.8, gear_at_nex),
        **{name: path(0.6 + 0.1 * i, 0.005, 10 + i) for i, name in enumerate(SUPPLY_SECTORS)}}
    values["GE500"].loc["2022-01-05"] = values["GE500"].loc["2022-01-04"]
    levels = pd.DataFrame(values)
    tiers = pd.DataFrame(np.where(DAYS < pd.Timestamp("2026-09-08"), "RECONSTRUCTED", "OBSERVED")[:, None].repeat(
        levels.shape[1], axis=1), index=DAYS, columns=levels.columns)
    # The Bond: flat, except for big years, a fall every December, and what happened around the tax
    bond = path(0.0, 0.002, 30, {"2019-12-10": -0.05, "2020-12-10": bond_2020, "2021-11-15": 0.16, "2021-12-10": -0.12,
                                 "2022-12-10": -0.06, "2023-12-10": -0.06, "2024-09-28": 0.08, "2024-09-05": -0.03,
                                 "2022-05-01": 0.8, "2023-05-01": 0.9, "2024-03-01": 0.7, "2026-03-01": -0.2}) * 4000
    bond = bond[bond.index <= pd.Timestamp("2026-09-08")]
    meta = pd.DataFrame([{"index_id": i, "code": n, "name": n, "sector": n, "kind": "headline" if n.startswith("GE") else "sector"}
                         for i, n in enumerate(levels.columns)])
    rows = [{"item_id": i, "date": d, "name": f"item {i}", "sector": "x", "price": 100.0 * (0.9 if d >= pd.Timestamp("2022-01-06") else 1.0)}
            for i in range(40) for d in pd.date_range("2021-12-20", "2022-01-20")]
    rows += [{"item_id": i, "date": d, "name": f"item {i}", "sector": "x", "price": p} for i in range(40)
             for d, p in ((DAYS[0], 100.0), (DAYS[-1], 70.0 + i))]
    rows += [{"item_id": 100 + i, "date": pd.Timestamp("2021-07-13"), "name": n, "sector": "x", "price": 5e8} for i, n in enumerate(NEX_NAMES)]
    contributions = pd.DataFrame([{"index_code": "GE500", "date": DAYS[-3], "item_id": 1, "weight": 0.02, "contribution": -0.01,
                                   "name": "item 1", "sector": "x"}])
    breadth = pd.DataFrame({"pct_up": 0.5, "pct_down": 0.5, "pct_above_ma30": 0.5, "n_comparable": 400, "new_30d_highs": 1,
                            "new_30d_lows": 1, "breadth_score": 50.0}, index=DAYS[-200:])
    return ResearchData(values=levels, provenance=tiers, meta=meta, breadth=breadth, sector_breadth=pd.DataFrame(),
                        contributions=contributions, items=pd.DataFrame({"item_id": range(40), "in_ge500": True, "median_tv_90d": 1e9}), bond=bond,
                        activity=pd.Series(dtype=float), wg=pd.DataFrame(rows))


@pytest.fixture
def calendar(tmp_path, monkeypatch):
    f = tmp_path / "updates.csv"
    f.write_text("date,precision,title,category,verified,source_note\n"
                 "2022-01-05,day,Nex: The Fifth General,boss,true,x\n"
                 "2022-01-12,day,Nex Changes & Tweaks,boss,true,x\n"
                 "2023-07-26,day,Desert Treasure II,boss,true,x\n"
                 "2024-09-25,day,Varlamore,region,true,x\n"
                 "2021-06-15,month,A guess,combat,false,x\n", encoding="utf-8")
    monkeypatch.setenv(CALENDAR_VARIABLE, str(f))
    return f


@pytest.fixture
def no_calendar(tmp_path, monkeypatch):
    monkeypatch.setenv(CALENDAR_VARIABLE, str(tmp_path / "none.csv"))


def all_checks(d: ResearchData, monkeypatch, traded="2022-01-08") -> list[DD.Check]:
    def read_sql(sql, conn, params=None):
        if "first_trade" in sql:
            return pd.DataFrame({"name": NEX_NAMES, "first_trade": pd.to_datetime([traded, "2022-01-08"])}
                                if traded else {"name": [], "first_trade": []})
        if "constituents) AS" in sql:
            return pd.DataFrame({"name": ["Melee Equipment", "Ranged Equipment", "Magic Equipment"],
                                 "constituents": [60, 40, 30], "eff_n": [20, 20, 20], "top1": [0.05] * 3})
        return pd.DataFrame({"name": pd.Series(dtype=str), "first_membership": pd.Series(dtype=object)})
    monkeypatch.setattr(DD.pd, "read_sql", read_sql)
    return DD.run_all(d, None)


def by_name(checks):
    return {c.name: c for c in checks}


# ------------------------------------------------------------------- verdicts

def test_the_gear_check_looks_at_gear(calendar):
    """The index falls at both releases, gear only in one of these markets."""
    falls = DD.check_boss_effect(market())
    assert falls.verdict == DD.WEAKENED and falls.numbers["all_negative"]           # two releases prove nothing
    assert falls.numbers["n_independent"] == 2 and falls.numbers["sign_test_p"] == 0.25
    rises = DD.check_boss_effect(market(gear_at_nex=0.2, ranged_at_nex=0.2, gear_at_other_boss=0.1))
    assert rises.verdict == DD.REJECTED and "Do not claim" in rises.consequence


def test_the_boss_sentence_counts(calendar):
    mixed = DD.check_boss_effect(market(gear_at_other_boss=0.1))
    assert not mixed.numbers["all_negative"]
    text = production._boss_sentence(mixed.numbers)
    assert "all of them" not in text and f"{mixed.numbers['n_negative']} of the 3" in text
    assert "all of them are negative" in production._boss_sentence(DD.check_boss_effect(market()).numbers)


def test_the_tax_check_depends_on_the_other_years():
    c = DD.check_bond_tax_seasonality(market())
    assert c.verdict == DD.REJECTED and c.numbers["years_that_fell_more"] == [2020] and "DO NOT" in c.consequence
    d = market(bond_2020=0.02)                              # now nothing but the tax month is as bad
    c = DD.check_bond_tax_seasonality(d)
    assert c.verdict != DD.REJECTED and "DO NOT" not in c.consequence and "In no other year" in c.finding
    d.bond = d.bond[d.bond.index > pd.Timestamp("2022-03-01")]
    assert "can't be tested" in DD.check_bond_tax_seasonality(d).finding


def test_a_bond_that_rises_evenly_is_not_concentrated():
    d = market()
    assert DD.check_bond_concentration(d).verdict == DD.SUPPORTED
    d.bond = pd.Series(4e6 * np.exp(np.linspace(0, 1.4, len(d.bond))), index=d.bond.index)
    c = DD.check_bond_concentration(d)
    assert c.verdict == DD.REJECTED and "Do not say" in c.consequence
    # the same definition of a year as in the chart and the table
    years = finders_deep.M.calendar_year_returns(d.bond).set_index("year")["return"].to_dict()
    assert c.numbers["per_year"] == pytest.approx(years)


def test_the_price_change_check_needs_a_rise():
    d = market()
    assert DD.check_bond_realmoney_events(d).verdict == DD.WEAKENED
    d.bond = pd.Series(np.linspace(8e6, 4e6, len(d.bond)), index=d.bond.index)
    assert DD.check_bond_realmoney_events(d).verdict == DD.REJECTED


def test_melee_is_not_always_the_worst():
    assert DD.check_style_financials(market()).verdict == DD.SUPPORTED
    c = DD.check_style_financials(market(melee=1.5))
    assert c.verdict == DD.WEAKENED and "isn't on all" in c.consequence


def test_new_items_could_only_join_after_sixty_three_days_of_trade(monkeypatch):
    d = market()                                # they have prices long before that, as in reality
    c = by_name(all_checks(d, monkeypatch))["nex_contamination"]
    assert c.verdict == DD.SUPPORTED and "2022-03-12" in c.finding
    c = by_name(all_checks(d, monkeypatch, traded="2021-10-01"))["nex_contamination"]
    assert c.verdict == DD.WEAKENED and "Torva full helm" in c.finding and "Zaryte" not in c.finding
    assert by_name(all_checks(d, monkeypatch, traded=None))["nex_contamination"].verdict == DD.WEAKENED


# -------------------------------------------------------------------- scripts

STORIES = {"bond-financial-analysis": finders_deep.find_bond_deep_dive, "combat-style-analysis": finders_deep.find_combat_style_analysis,
           "market-shocks": finders_deep.find_market_shocks}


@pytest.mark.parametrize("slug", STORIES)
def test_a_script_is_written_when_its_facts_hold(slug, calendar, monkeypatch, tmp_path):
    d = market()
    story, checks = STORIES[slug](d)[0], all_checks(d, monkeypatch)
    assert production.unmet(d, story, by_name(checks)) == []
    out = production.render(d, story, checks, tmp_path / slug)
    text = (out / "shooting_script.md").read_text(encoding="utf-8")
    assert "VOICE-OVER" in text and not re.search(r"\bnan\b|n/a", text)
    assert "number in this video is on the site" not in text
    assert not re.search(r"\b(?:\d*[^1])?[123]th\b|\b0th\b", text)            # "1th percentile"
    known = pd.read_csv(out / "figures.csv")
    for source in {"story"} | {w.split(",")[0] for w in text.split("source ")[1:]}:
        assert source.split(":")[0] in set(known["source"])


@pytest.mark.parametrize("slug,change,reason", [
    ("combat-style-analysis", {"melee": 1.5}, "melee has the lowest return"),
    ("combat-style-analysis", {"ranged_at_nex": -0.2}, "in the Nex week"),
    ("bond-financial-analysis", {"bond_2020": 0.02}, "the tax explanation is rejected"),
    ("market-shocks", {"ranged_at_nex": -0.2}, "in the Nex week")])
def test_no_script_when_a_fact_is_gone(slug, change, reason, calendar, monkeypatch, tmp_path):
    d = market(**change)
    story, checks = STORIES[slug](d)[0], all_checks(d, monkeypatch)
    (tmp_path / "shooting_script.md").write_text("an older script: VOICE-OVER", encoding="utf-8")
    with pytest.raises(production.ClaimsNotMet, match=reason):
        production.render(d, story, checks, tmp_path)
    assert "VOICE-OVER" not in (tmp_path / "shooting_script.md").read_text(encoding="utf-8")
    assert reason in (tmp_path / "verification.md").read_text(encoding="utf-8")


# --------------------------------------------------------------------- briefs

def brief(slug, d, tmp_path):
    story = STORIES[slug](d)[0]
    return story, (packet.build(d, story, tmp_path) / "research_brief.md").read_text(encoding="utf-8")


def test_without_a_calendar_nothing_is_said_about_updates(no_calendar, tmp_path):
    d = market()
    story, text = brief("market-shocks", d, tmp_path)
    assert story.causal_claim.startswith("NOT ESTABLISHED") and "verified update" not in story.summary
    assert "No update calendar is loaded" in text and "same thing happens" not in text and "supports it" not in text
    story, text = brief("combat-style-analysis", d, tmp_path)
    assert "No update calendar is loaded" in story.causal_claim and text.count("**Notice:**") == 2       # no chart of events


def test_the_bond_brief_gives_the_verdict_on_the_tax(calendar, tmp_path):
    _, text = brief("bond-financial-analysis", market(), tmp_path)
    assert "**Check: REJECTED.**" in text and "DO NOT claim" in text
    assert "makes sense" not in text and "Why The Bond Fell" not in text


def test_hooks_and_titles_follow_the_numbers(calendar, tmp_path):
    _, text = brief("combat-style-analysis", market(), tmp_path)
    assert "Ranged barely moved" in text and "worst-performing of the three" in text
    _, text = brief("combat-style-analysis", market(melee=1.5, ranged_at_nex=-0.2), tmp_path)
    assert "Ranged barely moved" not in text and "worst-performing of the three" not in text and "**not supported**" in text


def test_supplies_and_gear_that_both_rise_are_not_opposite(calendar, tmp_path):
    d = market(melee=0.9)
    story = finders.find_group_divergence(d)[0]
    text = (packet.build(d, story, tmp_path) / "research_brief.md").read_text(encoding="utf-8")
    both = story.why_interesting + text
    assert "opposite directions" not in both and "Doubled" not in both and "Most Items Rose" not in both
    assert "very different amounts" in story.why_interesting


def test_the_bond_comparison_ends_where_the_bond_ends(calendar):
    d = market()
    table = packet.key_numbers(d, None).set_index("statistic")["date_range"]
    assert table["GE500 deflated by the Bond"] == "2019-04-01 to 2026-09-08"
    assert table["GE500 total return"] == "2019-04-01 to 2026-11-29"


def test_the_timeline_marks_unchecked_dates():
    r = SimpleNamespace(title="A", update_date=pd.Timestamp("2021-06-15").date(), days_after_market_date=3,
                        date_precision="month", verified=False)
    assert packet._update(r) == "A (2021-06, month precision, unverified)"
    r.date_precision, r.verified = "day", True
    assert packet._update(r) == "A (2021-06-15, +3d)"


def test_stories_over_backfilled_days_are_not_called_observed(calendar):
    d = market()
    late = d.tier_for("GE500", DAYS[-30], DAYS[-1]), d.tier_for("GE500", DAYS[-200], DAYS[-1])
    assert late == ("OBSERVED", "RECONSTRUCTED")
    day = DAYS[-100]
    d.values.loc[day, "GE500"] = d.values.loc[DAYS[-101], "GE500"] * 1.05
    d.breadth.loc[day, "pct_up"] = 0.1                      # up, while most items fell
    d.values.loc[DAYS[-99], "GE500"] = d.values.loc[day, "GE500"]
    stories = {s.slug: s.provenance for s in finders.scan(d)}
    assert stories["breadth-divergence-days"] == stories["recent-index-attribution"] == "RECONSTRUCTED"


def test_the_nex_week_is_measured_the_same_way_everywhere(calendar):
    d = market()
    week = ES.week_of(d, ES.NEX, ["Melee Equipment"])["Melee Equipment"]["return_7d"]
    s = d.series("Melee Equipment")
    assert week == pytest.approx(s.loc["2022-01-11"] / s.loc["2022-01-04"] - 1)
    assert set(EQUIPMENT_SECTORS) <= set(d.values.columns) and d.gear().iloc[0] == 1.0
    assert packets_deep._nex_text({}) == ""


@pytest.mark.parametrize("move,up,said", [(0.05, 0.1, "while only 10%"), (-0.05, 0.9, "while 90%")])
def test_the_breadth_story_says_only_when_it_is_few(move, up, said, calendar):
    d = market()
    day = DAYS[-100]
    d.values.loc[day, "GE500"] = d.values.loc[DAYS[-101], "GE500"] * (1 + move)
    d.breadth.loc[day, "pct_up"] = up
    (story,) = finders.find_breadth_divergences(d)
    assert said in story.summary and "at least 58%" in story.evidence["threshold"]


def test_what_a_coin_still_buys(calendar, tmp_path):
    story, text = brief("bond-financial-analysis", market(), tmp_path)
    left = 1 + story.evidence["gp_value_vs_bond"]
    assert 0 < left < 1 and f"buys **{left:.0%}** as much Bond" in text
