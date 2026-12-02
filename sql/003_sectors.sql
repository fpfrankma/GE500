-- GE500 migration 003: sector classification + index exclusions.
--
-- Classification lives in its own table rather than on `items` so that:
--   * it is versioned (taxonomy_version) and re-runnable without touching the
--     source metadata table,
--   * provenance of each label (rule vs human review) is explicit,
--   * a future taxonomy revision can be computed and compared side by side.
--
-- INVARIANT: at most one row per (item_id, taxonomy_version), so every item has
-- exactly one primary sector under a given taxonomy. Sub-industry is
-- descriptive detail beneath that single primary sector, never a second sector.

CREATE TABLE item_classifications (
    item_id                   integer NOT NULL REFERENCES items(item_id),
    taxonomy_version          text NOT NULL,
    sector                    text NOT NULL,
    subindustry               text,
    -- how the label was produced:
    --   rule     : deterministic ordered rule matched (see ge500/sectors/rules.py)
    --   override : explicit human-reviewed decision (ge500/sectors/overrides.py)
    --   fallback : no rule matched; assigned to the residual sector
    classification_method     text NOT NULL
                              CHECK (classification_method IN ('rule','override','fallback')),
    -- 0..1. Rules carry their own confidence; overrides are 1.0; fallback is low.
    classification_confidence double precision NOT NULL,
    -- unreviewed : label stands as produced
    -- reviewed   : a human inspected this item and confirmed or corrected it
    -- ambiguous  : reviewed, but genuinely defensible in more than one sector;
    --              the chosen sector is recorded plus a note
    review_status             text NOT NULL DEFAULT 'unreviewed'
                              CHECK (review_status IN ('unreviewed','reviewed','ambiguous')),
    review_note               text,
    classified_at             timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (item_id, taxonomy_version)
);
CREATE INDEX idx_classif_sector ON item_classifications (taxonomy_version, sector);

-- Items excluded from index membership for structural (not liquidity) reasons.
-- Kept separate from eligibility thresholds so the reason is auditable and so
-- exclusions can never be confused with "failed a liquidity screen".
CREATE TABLE index_exclusions (
    item_id     integer NOT NULL REFERENCES items(item_id),
    reason_code text NOT NULL,   -- e.g. 'bundle_double_count', 'not_a_good'
    reason      text NOT NULL,
    added_at    timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (item_id, reason_code)
);
