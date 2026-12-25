"""Research engine: metric correctness, score reproducibility and the
safeguards that keep findings honest."""

from __future__ import annotations

import re

import numpy as np
import pandas as pd
import pytest

from ge500.research import events as E
from ge500.research import metrics as M
from ge500.research.model import SCORE_WEIGHTS, Story, StoryScore
from tests.conftest import research_db_url


def series(values, start="2019-04-01"):
    idx = pd.date_range(start, periods=len(values), freq="D")
    return pd.Series([float(v) for v in values], index=idx)


class TestMetrics:
    def test_pct_change_uses_endpoints(self):
        assert M.pct_change(series([100, 110, 120])) == pytest.approx(0.2)

    def test_pct_change_respects_explicit_dates(self):
        s = series([100, 110, 120, 130])
        got = M.pct_change(s, start=s.index[1], end=s.index[2])
        assert got == pytest.approx(110 / 110 - 1 + (120 / 110 - 1), abs=1e-9)

    def test_annualised_matches_compounding(self):
        s = series([100] + [None] * 0)
        two_years = pd.Series([100.0, 121.0],
                              index=pd.to_datetime(["2020-01-01", "2022-01-01"]))
        assert M.annualised(two_years) == pytest.approx(0.1, abs=2e-3)

    def test_max_drawdown_finds_peak_and_trough(self):
        s = series([100, 120, 60, 80, 130])
        dd, peak, trough = M.max_drawdown(s)
        assert dd == pytest.approx(-0.5)
        assert peak == s.index[1]
        assert trough == s.index[2]

    def test_max_drawdown_is_zero_for_a_rising_series(self):
        dd, _p, _t = M.max_drawdown(series([100, 110, 120, 130]))
        assert dd == pytest.approx(0.0)

    def test_calendar_year_returns_flag_partial_years(self):
        idx = pd.date_range("2020-06-01", "2021-12-31", freq="D")
        s = pd.Series(np.linspace(100, 200, len(idx)), index=idx)
        table = M.calendar_year_returns(s)
        assert set(table["year"]) == {2020, 2021}
        assert bool(table[table["year"] == 2020]["partial"].iloc[0]) is True

    def test_basket_index_is_an_unweighted_mean_of_normalised_series(self):
        frame = pd.DataFrame({
            "a": [100.0, 200.0], "b": [50.0, 50.0],
        }, index=pd.to_datetime(["2020-01-01", "2020-01-02"]))
        basket = M.basket_index(frame, ["a", "b"])
        assert basket.iloc[0] == pytest.approx(1.0)
        assert basket.iloc[1] == pytest.approx((2.0 + 1.0) / 2)

    def test_basket_index_ignores_absent_columns(self):
        frame = pd.DataFrame({"a": [100.0, 110.0]},
                             index=pd.to_datetime(["2020-01-01", "2020-01-02"]))
        assert not M.basket_index(frame, ["a", "missing"]).empty
        assert M.basket_index(frame, ["missing"]).empty

    def test_deflate_expresses_one_series_in_units_of_another(self):
        idx = pd.to_datetime(["2020-01-01", "2020-01-02"])
        nominal = pd.Series([100.0, 200.0], index=idx)
        deflator = pd.Series([10.0, 40.0], index=idx)
        real = M.deflate(nominal, deflator)
        # nominal doubled, deflator quadrupled -> real halved
        assert real.iloc[-1] == pytest.approx(0.5)

    def test_scale_saturates(self):
        assert M.scale(0.5, 1.0) == pytest.approx(50.0)
        assert M.scale(5.0, 1.0) == 100.0
        assert M.scale(-0.5, 1.0) == pytest.approx(50.0)

    def test_breadth_divergences_only_returns_disagreement_days(self):
        idx = pd.date_range("2026-01-01", periods=4, freq="D")
        index = pd.Series([100.0, 101.0, 102.0, 101.0], index=idx)
        breadth = pd.DataFrame(
            {"pct_up": [0.5, 0.20, 0.90, 0.80], "n_comparable": [500] * 4}, index=idx)
        out = M.breadth_divergences(index, breadth, min_gap=0.10)
        # day 2: index up, only 20% advancing -> divergence
        # day 3: index up, 90% advancing -> agreement, excluded
        # day 4: index down, 80% advancing -> divergence
        assert list(out.index) == [idx[1], idx[3]]


class TestScoring:
    def test_total_is_the_fixed_weighted_mean(self):
        s = StoryScore(**{k: 100.0 for k in SCORE_WEIGHTS})
        assert s.total == pytest.approx(100.0)
        assert StoryScore().total == pytest.approx(0.0)

    def test_weights_sum_to_one(self):
        assert sum(SCORE_WEIGHTS.values()) == pytest.approx(1.0)

    def test_novelty_penalty_reduces_the_score(self):
        base = StoryScore(**{k: 80.0 for k in SCORE_WEIGHTS})
        penalised = StoryScore(**{k: 80.0 for k in SCORE_WEIGHTS}, novelty_penalty=30.0)
        assert penalised.total == pytest.approx(base.total - 30.0)

    def test_score_is_clamped_to_0_100(self):
        assert StoryScore(**{k: 100.0 for k in SCORE_WEIGHTS},
                          novelty_penalty=500).total == 0.0

    def test_score_is_reproducible(self):
        kwargs = {k: 61.234 for k in SCORE_WEIGHTS}
        assert StoryScore(**kwargs).total == StoryScore(**kwargs).total


class TestStorySafeguards:
    @staticmethod
    def story(**kw):
        base = dict(slug="s", category="c", title_concept="t", summary="x",
                    why_interesting="y", score=StoryScore(magnitude=50))
        base.update(kw)
        return Story(**base)

    def test_row_exposes_every_score_component(self):
        row = self.story().as_row()
        for key in SCORE_WEIGHTS:
            assert f"score_{key}" in row
        assert "score_total" in row

    def test_causal_claim_defaults_to_not_established(self):
        assert self.story().causal_claim == "NOT ESTABLISHED"

    def test_provenance_defaults_to_reconstructed_not_observed(self):
        # Defaulting to OBSERVED would silently overstate data quality.
        assert self.story().provenance == "RECONSTRUCTED"


CALENDAR_CSV = """date,precision,title,category,verified,source_note
2022-01-05,day,Synthetic boss release,boss,true,synthetic test row (checked)
2022-01-12,day,Synthetic follow-up patch,boss,true,synthetic test row (checked)
2022-03-01,month,Synthetic unchecked update,content,false,synthetic test row (unchecked)
"""


class TestUpdateCalendar:
    @staticmethod
    def calendar_file(tmp_path, monkeypatch):
        path = tmp_path / "updates.csv"
        path.write_text(CALENDAR_CSV, encoding="utf-8")
        monkeypatch.setenv("GE500_UPDATES_CSV", str(path))
        return path

    def test_calendar_path_comes_from_the_environment(self, tmp_path, monkeypatch):
        self.calendar_file(tmp_path, monkeypatch)
        cal = E.load_calendar()
        assert list(cal["title"]) == ["Synthetic boss release", "Synthetic follow-up patch",
                                      "Synthetic unchecked update"]
        assert cal["verified"].tolist() == [True, True, False]

    def test_missing_calendar_is_empty_not_an_error(self, tmp_path, monkeypatch):
        monkeypatch.setenv("GE500_UPDATES_CSV", str(tmp_path / "absent.csv"))
        assert E.load_calendar().empty

    def test_verified_only_drops_unchecked_dates(self, tmp_path, monkeypatch):
        """Output that calls a date "verified" loads the calendar this way."""
        self.calendar_file(tmp_path, monkeypatch)
        cal = E.load_calendar(verified_only=True)
        assert len(cal) == 2 and cal["verified"].all()

    def test_a_configured_calendar_states_where_each_date_came_from(self):
        """Validates the operator's calendar when one is configured: every row must
        say where its date came from, so a reader can re-check it."""
        cal = E.load_calendar()
        if cal.empty:
            pytest.skip("no update calendar configured (GE500_UPDATES_CSV)")
        assert cal["source_note"].str.len().gt(10).all()
        assert cal["precision"].isin({"day", "month"}).all()

    def test_disclaimer_warns_against_causal_use(self):
        assert "cause" in E.DISCLAIMER.lower()
        assert "verify" in E.DISCLAIMER.lower()

    def test_updates_near_reports_signed_offsets(self):
        cal = pd.DataFrame({
            "date": pd.to_datetime(["2024-01-10", "2024-03-01"]),
            "precision": ["day", "day"], "title": ["A", "B"],
            "category": ["x", "x"], "verified": [False, False],
            "source_note": ["", ""]})
        # 2024-03-01 is 41 days away, so a 20-day window admits only the first
        near = E.updates_near([pd.Timestamp("2024-01-20")], window_days=20, calendar=cal)
        assert len(near) == 1
        assert near.iloc[0]["days_after_market_date"] == -10
        assert near.iloc[0]["verified"] is False or near.iloc[0]["verified"] == False  # noqa: E712

    def test_empty_calendar_is_handled(self):
        empty = pd.DataFrame(columns=["date", "precision", "title", "category",
                                      "verified", "source_note"])
        assert E.updates_near([pd.Timestamp("2024-01-01")], calendar=empty).empty


@pytest.mark.db
class TestAgainstDatabase:
    """Run the real finders over the published tables and assert the safeguards."""

    @pytest.fixture(scope="class")
    @classmethod
    def scanned(cls):
        import psycopg

        from ge500.research import data as rdata
        from ge500.research import finders

        conn = psycopg.connect(research_db_url(), options="-c TimeZone=UTC")
        try:
            d = rdata.load(conn)
            yield d, finders.scan(d)
        finally:
            conn.close()

    def test_research_window_starts_at_index_inception_not_the_backcast(self, scanned):
        """Regression: loading all indices made the 2015 equal-weight BACKCAST set
        the window, which dragged every long-run figure into an era where the
        methodology does not apply."""
        d, _stories = scanned
        assert d.start == d.values["GE500"].dropna().index.min()
        assert d.start.year >= 2019

    def test_every_story_states_why_its_window_was_chosen(self, scanned):
        _d, stories = scanned
        assert stories
        for s in stories:
            assert s.window is not None, f"{s.slug} has no window"
            assert len(s.window_rationale) > 20, f"{s.slug} has no window rationale"

    def test_no_story_claims_proof_of_causation(self, scanned):
        """A story may say a causal association was MEASURED (event study), but no
        story may assert that an update caused a move."""
        _d, stories = scanned
        for s in stories:
            claim = s.causal_claim.upper()
            established = "NOT ESTABLISHED" in claim
            measured = "ASSOCIATION MEASURED" in claim and "NOT PROOF" in claim
            assert established or measured, f"{s.slug} makes an unbounded claim: {claim}"
            text = f"{s.title_concept} {s.summary} {s.why_interesting}".lower()
            for banned in ("caused by", "because of the update", "due to the update",
                           "proves that", "crashed the market"):
                assert banned not in text, f"{s.slug} asserts causation: {banned}"

    def test_scores_are_bounded_and_reproducible(self, scanned):
        d, stories = scanned
        from ge500.research import finders

        for s in stories:
            assert 0 <= s.score.total <= 100
        again = finders.scan(d)
        assert [s.slug for s in again] == [s.slug for s in stories]
        assert [s.score.total for s in again] == [s.score.total for s in stories]

    def test_slugs_are_unique_and_url_safe(self, scanned):
        _d, stories = scanned
        slugs = [s.slug for s in stories]
        assert len(set(slugs)) == len(slugs)
        for slug in slugs:
            assert re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", slug), slug

    def test_every_story_carries_reproducible_evidence(self, scanned):
        _d, stories = scanned
        for s in stories:
            assert s.evidence, f"{s.slug} has no evidence"

    def test_headline_percentages_appear_in_the_evidence(self, scanned):
        """A summary may not contain a percentage that the evidence cannot back."""
        _d, stories = scanned
        for s in stories:
            quoted = {round(float(x), 1)
                      for x in re.findall(r"[-+]?\d+\.?\d*(?=%)", s.summary)}
            if not quoted:
                continue
            supported: set[float] = set()

            def collect(value):
                if isinstance(value, bool) or value is None:
                    return
                if isinstance(value, (int, float)):
                    supported.add(round(float(value) * 100, 1))
                    supported.add(round(float(value), 1))
                elif isinstance(value, dict):
                    for v in value.values():
                        collect(v)
                elif isinstance(value, (list, tuple)):
                    for v in value:
                        collect(v)

            collect(s.evidence)
            # Tolerance covers display rounding only: prose may render 38.7% as
            # "39%", but a figure with no evidence value within half a point is
            # unsupported and must fail.
            unexplained = {q for q in quoted
                           if not any(abs(q - c) <= 0.51 for c in supported)}
            assert not unexplained, f"{s.slug} quotes unsupported figures {unexplained}"

    def test_provenance_is_a_known_tier(self, scanned):
        _d, stories = scanned
        for s in stories:
            assert s.provenance in {"OBSERVED", "RECONSTRUCTED", "BACKCAST"}

    def test_tier_for_reports_the_least_authoritative_tier_in_a_window(self, scanned):
        d, _stories = scanned
        ge = d.values["GE500"].dropna()
        # a window spanning reconstructed and observed data is not "observed"
        assert d.tier_for("GE500", ge.index[0], ge.index[-1]) == "RECONSTRUCTED"


class TestEventStudy:
    """The event study is the only machinery allowed to support a causal-ish
    claim, so its guarantees are tested directly."""

    @staticmethod
    def flat_then_drop(drop_on: str = "2022-01-05", drop: float = -0.10):
        idx = pd.date_range("2021-01-01", "2022-06-30", freq="D")
        vals = np.full(len(idx), 100.0)
        cut = idx.get_loc(pd.Timestamp(drop_on))
        vals[cut:] = 100.0 * (1 + drop)
        s = pd.Series(vals, index=idx, name="TEST")
        # a little noise so the reference distribution has a spread
        rng = np.random.default_rng(0)
        return s * (1 + rng.normal(0, 0.002, len(idx)))

    def test_detects_a_planted_event(self):
        from ge500.research import event_study as ES

        s = self.flat_then_drop()
        res = ES.study(s, pd.Timestamp("2022-01-05"), "planted")
        assert res is not None
        assert res.windows["1d"] == pytest.approx(-0.10, abs=0.02)
        assert res.z_scores["7d"] < -2

    def test_reports_nothing_unusual_on_a_quiet_date(self):
        from ge500.research import event_study as ES

        s = self.flat_then_drop()
        res = ES.study(s, pd.Timestamp("2021-06-01"), "quiet")
        assert abs(res.z_scores["7d"]) < 2

    def test_abnormal_return_nets_out_the_benchmark(self):
        from ge500.research import event_study as ES

        s = self.flat_then_drop()
        bench = self.flat_then_drop()          # identical path
        bench.name = "BENCH"
        res = ES.study(s, pd.Timestamp("2022-01-05"), "planted", benchmark=bench)
        # a move the benchmark shares is not abnormal
        assert abs(res.abnormal["7d"]) < 0.01

    def test_returns_none_outside_the_series(self):
        from ge500.research import event_study as ES

        s = self.flat_then_drop()
        assert ES.study(s, pd.Timestamp("2030-01-01"), "future") is None
        assert ES.study(s, pd.Timestamp("2010-01-01"), "past") is None

    def test_nearest_events_exposes_confounders(self, tmp_path, monkeypatch):
        from ge500.research import event_study as ES
        from ge500.research import events as EV

        TestUpdateCalendar.calendar_file(tmp_path, monkeypatch)
        near = ES.nearest_events(EV.load_calendar(), pd.Timestamp("2022-01-06"),
                                 window_days=10)
        # the release and its follow-up patch both land in this window; both must show
        assert len(near) == 2
        assert (near["days_from_market_date"].abs() <= 10).all()


@pytest.mark.db
class TestDeepStories:
    @pytest.fixture(scope="class")
    @classmethod
    def stories(cls):
        import psycopg

        from ge500.research import data as rdata, finders

        conn = psycopg.connect(research_db_url(), options="-c TimeZone=UTC")
        try:
            yield {s.slug: s for s in finders.scan(rdata.load(conn))}
        finally:
            conn.close()

    def test_all_three_deep_dive_packets_exist(self, stories):
        for slug in ("bond-financial-analysis", "combat-style-analysis", "market-shocks"):
            assert slug in stories, f"{slug} was not discovered"

    def test_deep_stories_upgrade_causal_language_but_not_to_proof(self, stories):
        for slug in ("bond-financial-analysis", "combat-style-analysis", "market-shocks"):
            claim = stories[slug].causal_claim
            assert "ASSOCIATION MEASURED" in claim
            assert "Not proof" in claim

    def test_bond_story_records_verified_mechanics(self, stories):
        mech = stories["bond-financial-analysis"].evidence["mechanics_verified"]
        assert mech["ge_tax_exempt"] is True
        assert mech["ge_buy_limit"] == 100
        assert "OSRS Wiki" in mech["source"]

    def test_style_story_covers_all_three_styles(self, stories):
        per = stories["combat-style-analysis"].evidence["per_style"]
        assert set(per) == {"Melee Equipment", "Ranged Equipment", "Magic Equipment"}

    def test_every_shock_lists_its_confounders_field(self, stories):
        for shock in stories["market-shocks"].evidence["shocks"]:
            assert "candidate_updates" in shock
            assert "z_7d" in shock


class TestProductionHelpers:
    def test_ordinals_read_naturally_in_speech(self):
        from ge500.research.production import _ord

        assert _ord(1) == "1st"
        assert _ord(2) == "2nd"
        assert _ord(3) == "3rd"
        assert _ord(4) == "4th"
        assert _ord(11) == "11th"      # not "11st"
        assert _ord(12) == "12th"
        assert _ord(13) == "13th"
        assert _ord(21) == "21st"
        assert _ord(1.1) == "1st"

    def test_formatter_never_prints_a_fake_zero(self):
        from ge500.research.production import _fmt

        assert _fmt(None) == "n/a"
        assert _fmt(0.0142) == "+1.4%"
        assert _fmt(-0.0142, "pct_abs") == "1.4%"
        assert _fmt(11273388, "gp") == "11,273,388"


@pytest.mark.db
class TestDueDiligence:
    """These checks exist to break claims. The tests assert that they still
    would — a check that can only ever return SUPPORTED is worthless."""

    @pytest.fixture(scope="class")
    @classmethod
    def checks(cls):
        import psycopg

        from ge500.research import data as rdata
        from ge500.research import due_diligence as DD

        conn = psycopg.connect(research_db_url(), options="-c TimeZone=UTC")
        try:
            yield {c.name: c for c in DD.run_all(rdata.load(conn), conn)}
        finally:
            conn.close()

    def test_every_check_returns_a_known_verdict(self, checks):
        from ge500.research import due_diligence as DD

        assert checks
        for c in checks.values():
            assert c.verdict in (DD.SUPPORTED, DD.WEAKENED, DD.REJECTED)
            assert len(c.finding) > 40
            assert len(c.consequence) > 20

    def test_the_ge_tax_bond_claim_is_rejected(self, checks):
        """Regression guard on the single most important correction: a December
        seasonal pattern, not the tax, explains the Bond's fall."""
        from ge500.research import due_diligence as DD

        c = checks["bond_tax_seasonality"]
        assert c.verdict == DD.REJECTED
        per_year = c.numbers["per_year_dec09_to_jan08"]
        # a year with no tax fell further than the tax year
        assert per_year[2020] < per_year[2021]
        assert c.numbers["dec_jan_mean"] < c.numbers["other_mean"]
        assert "DO NOT" in c.consequence

    def test_nex_survives_a_breadth_check(self, checks):
        from ge500.research import due_diligence as DD

        c = checks["nex_breadth"]
        assert c.verdict == DD.SUPPORTED
        assert c.numbers["nex_week"]["share_down"] >= 0.70

    def test_nex_is_not_contaminated_by_new_items(self, checks):
        from ge500.research import due_diligence as DD

        assert checks["nex_contamination"].verdict == DD.SUPPORTED

    def test_the_nex_pretrend_forces_qualified_language(self, checks):
        from ge500.research import due_diligence as DD

        c = checks["nex_pretrend"]
        assert c.verdict == DD.WEAKENED
        assert c.numbers["t-60_to_t-30"] > 0      # the market rose into the event
        assert "crashed the market" in c.consequence

    def test_boss_effect_is_not_oversold(self, checks):
        from ge500.research import due_diligence as DD

        c = checks["boss_effect"]
        assert c.verdict == DD.WEAKENED
        assert c.numbers["n_independent"] < c.numbers["n_events"]
        assert "never as an established law" in c.consequence

    def test_style_composition_difference_is_disclosed(self, checks):
        c = checks["style_composition"]
        assert c.numbers["ratio"] > 1.0
        assert "Disclose" in c.consequence


@pytest.mark.db
class TestShootingScripts:
    @pytest.fixture(scope="class")
    @classmethod
    def built(cls, tmp_path_factory):
        import psycopg

        from ge500.research import data as rdata, finders, production
        from ge500.research import due_diligence as DD

        conn = psycopg.connect(research_db_url(), options="-c TimeZone=UTC")
        try:
            d = rdata.load(conn)
            stories = {s.slug: s for s in finders.scan(d)}
            checks = DD.run_all(d, conn)
            out = tmp_path_factory.mktemp("scripts")
            made = {}
            for slug in production.BEAT_SHEETS:
                made[slug] = production.render(d, stories[slug], checks, out / slug)
            yield made
        finally:
            conn.close()

    def test_all_three_scripts_render(self, built):
        assert set(built) == {"bond-financial-analysis", "combat-style-analysis",
                              "market-shocks"}
        for path in built.values():
            for f in ("shooting_script.md", "shot_list.csv", "lower_thirds.csv",
                      "verification.md"):
                assert (path / f).exists(), f"{f} missing in {path}"

    def test_scripts_are_a_plausible_video_length(self, built):
        for slug, path in built.items():
            shots = pd.read_csv(path / "shot_list.csv")
            total = shots["seconds"].sum()
            assert 8 * 60 <= total <= 14 * 60, f"{slug} runs {total}s"

    def test_every_beat_has_voice_over_and_a_capture_plan(self, built):
        for path in built.values():
            text = (path / "shooting_script.md").read_text(encoding="utf-8")
            assert text.count("**VOICE-OVER**") >= 8
            assert text.count("**ON SCREEN.**") >= 8
            assert text.count("**TRANSITION OUT.**") >= 8

    def test_no_script_contains_an_unfilled_placeholder(self, built):
        for path in built.values():
            text = (path / "shooting_script.md").read_text(encoding="utf-8")
            for bad in ("n/a%", "{", "}", "XXPLACEHOLDER"):
                assert bad not in text, f"{bad!r} leaked into {path.name}"
            # standalone tokens only: "nan" also appears inside "financial"
            for token in (r"\bnan\b", r"\bNone(?!\.| of )\b", r"\bn/a\b"):
                assert not re.search(token, text), f"{token} leaked into {path.name}"

    def test_verification_report_leads_with_refuted_claims(self, built):
        text = (built["bond-financial-analysis"] / "verification.md").read_text(encoding="utf-8")
        assert "Claims that did NOT survive" in text
        assert text.index("did NOT survive") < text.index("held up")
        assert "REJECTED" in text

    def test_bond_script_states_the_correction_out_loud(self, built):
        """The refuted claim must be corrected inside the voice-over itself, not
        merely footnoted."""
        vo = (built["bond-financial-analysis"] / "shooting_script.md").read_text(encoding="utf-8")
        assert "Except it is not true" in vo
        assert "no tax" in vo

    def test_black_market_beat_carries_a_safety_note(self, built):
        text = (built["bond-financial-analysis"] / "shooting_script.md").read_text(encoding="utf-8")
        assert "do not name marketplaces" in text.lower()
        assert "cannot measure" in text.lower()

    def test_combat_script_refuses_the_gameplay_claim(self, built):
        text = (built["combat-style-analysis"] / "shooting_script.md").read_text(encoding="utf-8")
        assert "Price is not usefulness" in text
        assert "does not prove" in text.lower() or "NOT prove" in text


def test_a_bear_phase_lasts_until_a_new_record():
    """Bouncing above -20% does not end it."""
    from types import SimpleNamespace
    from ge500.research.finders import find_regimes
    days = pd.date_range("2024-01-01", periods=8)
    level = pd.Series([100, 79, 85, 78, 90, 101, 100, 99.0], index=days)
    story = find_regimes(SimpleNamespace(series=lambda _n: level))[0]
    text = story.summary + str(story.evidence)
    assert "2024-01-02" in text and "2024-01-06" in text


def test_no_calendar_gives_an_empty_study_with_its_columns():
    from ge500.research import event_study as ES
    s = pd.Series([1.0, 2.0], index=pd.date_range("2024-01-01", periods=2))
    res = ES.study_many(s, pd.DataFrame(columns=["date", "title", "category", "verified"]))
    assert res.empty and res[res["category"] == "boss"][["event", "date", "abnormal_7d"]].empty


def test_an_items_start_price_is_the_one_of_the_start_date():
    """100 on the start date, 200 from a week later: that is +100%, and it used to be reported as 0%."""
    from ge500.research import metrics as M
    days = pd.date_range("2026-01-01", periods=60, freq="D")
    start, end = days[10], days[50]
    rows = [{"date": d, "item_id": 1, "name": "a", "sector": "s", "price": 100.0 if d < days[17] else 200.0} for d in days]
    rows += [{"date": d, "item_id": 2, "name": "late", "sector": "s", "price": 5.0} for d in days[13:]]
    rows += [{"date": d, "item_id": 3, "name": "jump after the end", "sector": "s",
              "price": 10.0 if d <= end else 99.0} for d in days]
    got = M.item_price_change(pd.DataFrame(rows), start, end).set_index("item_id")["change"]
    assert got.to_dict() == {1: 1.0, 3: 0.0}


def test_an_event_that_is_not_seven_days_old_has_no_seven_day_return():
    from ge500.research import event_study as ES
    s = pd.Series(1000.0 * 1.001 ** np.arange(400), index=pd.date_range("2025-01-01", periods=400, freq="D"), name="x")
    r = ES.study(s, s.index[-4], "new", benchmark=s)
    assert set(r.windows) == {"1d", "3d"} and set(r.abnormal) == {"1d", "3d"}
    row = r.as_row()
    assert np.isnan(row["return_7d"]) and np.isnan(row["abnormal_30d"])
    old = ES.study(s, s.index[-60], "old")
    assert old.windows["30d"] == pytest.approx(1.001 ** 30 - 1)
