"""Story and scoring data model."""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any

# Weights for the composite story score. Fixed here so a score is reproducible
# and auditable; nothing downstream may adjust them per story.
SCORE_WEIGHTS: dict[str, float] = {
    "magnitude": 0.20,        # how large is the move
    "rarity": 0.15,           # how unusual; an editorial judgement for most stories, not a measurement
    "breadth": 0.10,          # did many items participate
    "persistence": 0.10,      # did it last
    "importance": 0.15,       # does the affected sector/item matter economically
    "relatability": 0.15,     # would an ordinary player understand why it matters
    "depth": 0.08,            # how much history supports it
    "visual": 0.07,           # does it produce a compelling chart
}

CONFIDENCE_LEVELS = ("HIGH", "MEDIUM", "LOW")


@dataclass
class StoryScore:
    """Component scores, each 0-100. `total` is a fixed weighted mean."""

    magnitude: float = 0.0
    rarity: float = 0.0
    breadth: float = 0.0
    persistence: float = 0.0
    importance: float = 0.0
    relatability: float = 0.0
    depth: float = 0.0
    visual: float = 0.0
    novelty_penalty: float = 0.0   # subtracted; set when a similar story ran recently

    @property
    def total(self) -> float:
        base = sum(getattr(self, k) * w for k, w in SCORE_WEIGHTS.items())
        return round(max(0.0, min(100.0, base - self.novelty_penalty)), 1)

    def as_dict(self) -> dict[str, float]:
        d = {k: round(getattr(self, k), 1) for k in SCORE_WEIGHTS}
        d["novelty_penalty"] = round(self.novelty_penalty, 1)
        d["total"] = self.total
        return d


@dataclass
class Story:
    slug: str
    category: str
    title_concept: str
    summary: str                       # one sentence, numbers only from evidence
    why_interesting: str
    score: StoryScore
    evidence: dict[str, Any] = field(default_factory=dict)
    follow_ups: list[str] = field(default_factory=list)
    charts: list[str] = field(default_factory=list)
    confidence: str = "MEDIUM"
    provenance: str = "RECONSTRUCTED"
    causal_claim: str = "NOT ESTABLISHED"
    window: tuple[str, str] | None = None
    window_rationale: str = ""         # why THIS date range, never "it looked best"

    def as_row(self) -> dict[str, Any]:
        return {
            "slug": self.slug,
            "category": self.category,
            "score": self.score.total,
            "title_concept": self.title_concept,
            "summary": self.summary,
            "confidence": self.confidence,
            "provenance": self.provenance,
            "window_start": self.window[0] if self.window else "",
            "window_end": self.window[1] if self.window else "",
            "window_rationale": self.window_rationale,
            "causal_claim": self.causal_claim,
            **{f"score_{k}": v for k, v in self.score.as_dict().items()},
        }

    def as_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["score"] = self.score.as_dict()
        return d
