"""`research scan` and `research packet` orchestration."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import psycopg

from ge500.config import PROJECT_ROOT
from ge500.research import data as rdata
from ge500.research import finders
from ge500.research.model import SCORE_WEIGHTS, Story
from ge500.research.packet import OUT_ROOT, build

log = logging.getLogger(__name__)


def scan(conn: psycopg.Connection, out_dir: Path = OUT_ROOT) -> list[Story]:
    d = rdata.load(conn)
    stories = finders.scan(d)
    out_dir.mkdir(parents=True, exist_ok=True)

    rows = pd.DataFrame([s.as_row() for s in stories])
    rows.to_csv(out_dir / "story_candidates.csv", index=False)
    (out_dir / "story_candidates.json").write_text(
        json.dumps([s.as_dict() for s in stories], indent=2, default=str), encoding="utf-8")
    (out_dir / "story_candidates.md").write_text(_markdown(stories, d), encoding="utf-8")
    log.info("%d story candidates written to %s", len(stories), out_dir)
    return stories


def packet(conn: psycopg.Connection, slug: str, out_dir: Path = OUT_ROOT) -> Path:
    d = rdata.load(conn)
    stories = finders.scan(d)
    match = next((s for s in stories if s.slug == slug), None)
    if match is None:
        available = ", ".join(s.slug for s in stories[:20])
        raise ValueError(f"no story with slug {slug!r}. Available: {available}")
    return build(d, match, out_dir)


def script(conn: psycopg.Connection, slug: str, out_dir: Path = OUT_ROOT) -> Path:
    """Build (or refresh) the packet, run due diligence, then emit the shooting
    script. The checks run first, and a script whose fixed sentences they contradict
    isn't written (production.ClaimsNotMet)."""
    from ge500.research import due_diligence as DD
    from ge500.research import production

    d = rdata.load(conn)
    stories = finders.scan(d)
    match = next((s for s in stories if s.slug == slug), None)
    if match is None:
        raise ValueError(f"no story with slug {slug!r}")
    if slug not in production.BEAT_SHEETS:
        raise ValueError(f"no beat sheet for {slug!r}; available: "
                         f"{', '.join(production.BEAT_SHEETS)}")
    checks = DD.run_all(d, conn)
    build(d, match, out_dir)                      # packet: charts, numbers, brief
    return production.render(d, match, checks, out_dir / slug)


def _markdown(stories: list[Story], d: rdata.ResearchData) -> str:
    now = datetime.now(timezone.utc)
    weights = ", ".join(f"{k} {int(v * 100)}%" for k, v in SCORE_WEIGHTS.items())
    parts = [
        "# GE500 research queue",
        f"\nGenerated {now:%Y-%m-%d %H:%M}Z from data covering "
        f"{d.start.date()} to {d.end.date()}. "
        f"{len(stories)} candidates, ranked by story score.",
        "\nEvery figure below is computed from the database by deterministic code. "
        "A language model may later title or narrate these findings; it may never "
        "originate one.",
        f"\n**Score weights:** {weights}. Novelty penalties are subtracted.",
        "\n---\n",
    ]
    for i, s in enumerate(stories, start=1):
        ev = "\n".join(f"  - `{k}`: {_fmt(v)}" for k, v in list(s.evidence.items())[:9])
        parts.append(f"""## {i}. {s.title_concept}

**Slug:** `{s.slug}` · **Category:** {s.category} · **Score:** {s.score.total}/100

| magnitude | rarity | breadth | persistence | importance | relatability | depth | visual |
| --- | --- | --- | --- | --- | --- | --- | --- |
| {s.score.magnitude:.0f} | {s.score.rarity:.0f} | {s.score.breadth:.0f} | {s.score.persistence:.0f} | {s.score.importance:.0f} | {s.score.relatability:.0f} | {s.score.depth:.0f} | {s.score.visual:.0f} |

**Summary.** {s.summary}

**Why interesting.** {s.why_interesting}

**Window.** {s.window[0]} to {s.window[1]} — {s.window_rationale}

**Evidence.**
{ev}

**Follow-up questions.**
{chr(10).join(f"  - {q}" for q in s.follow_ups)}

**Charts available.** {", ".join(s.charts) or "none yet"}

**Confidence.** {s.confidence} · **Provenance.** {s.provenance} · **Causal claim.** {s.causal_claim}

---
""")
    return "\n".join(parts)


def _fmt(value) -> str:
    if isinstance(value, float):
        return f"{value:,.4f}"
    if isinstance(value, (list, dict)):
        text = json.dumps(value, default=str)
        return text[:180] + ("…" if len(text) > 180 else "")
    return str(value)
