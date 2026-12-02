-- GE500 migration 007: source panels.
--
-- On 2026-09-30 the wiki real-time feed changed WHAT it measures: before, trades
-- seen by RuneLite clients only (a sample); after, trades supplied by Jagex for
-- every game client (the census). Prices are continuous across the change;
-- volumes are not (median item ~1.4x, bot-farmed goods ~3x). The canonical
-- registry is ge500/source_panels.py; this table is its read model for the web
-- layer, rewritten by `publish run`. Observation rows are NOT relabelled: the
-- panel follows from interval_start.
--
-- Also adds an explicit precision-refinement provenance trail: rows ingested
-- through API v1 after the switch were rounded to whole gp by v1; the v2 values
-- for the SAME observation carry two decimals. `refined_at` marks a row whose
-- prices were replaced by the identical observation at higher precision (same
-- interval, same volumes, every v1 price == v2 price rounded) - the only change
-- an observed row may ever receive. The original v1 payloads stay in raw_payloads.

CREATE TABLE source_panels (
    code        text NOT NULL CHECK (code IN ('runelite', 'jagex', 'transition')),
    label       text NOT NULL,
    starts_at   timestamptz,          -- NULL = open start
    ends_at     timestamptz,          -- exclusive; NULL = current panel
    description text NOT NULL,
    PRIMARY KEY (code, label)
);

ALTER TABLE macro_series ADD COLUMN panel text;           -- volume-derived rows: panel measured
ALTER TABLE item_daily_snapshot ADD COLUMN volume_panel text;  -- panel the 90d medians came from

ALTER TABLE price_observations_hourly ADD COLUMN refined_at timestamptz;
ALTER TABLE price_observations_daily  ADD COLUMN refined_at timestamptz;
ALTER TABLE price_observations_5m     ADD COLUMN refined_at timestamptz;
