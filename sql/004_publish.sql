-- GE500 migration 004: publication read models.
--
-- Everything here is DERIVED and rebuildable by `python -m ge500 publish run`.
-- The website reads only these tables. Index mathematics lives exclusively in
-- ge500/analytics/index_engine.py; the web layer never recomputes it.
--
-- Provenance is a first-class column on every published value:
--   OBSERVED       computed from rows our collector fetched from the live feed
--                  (its heal windows included); a day holding any backfilled row
--                  is not OBSERVED
--   RECONSTRUCTED  computed from a source's own contemporaneous history using
--                  the full methodology
--   BACKCAST       full methodology NOT reconstructible; a substitute rule was
--                  used. Never spliced into a series of the other two tiers.

CREATE TABLE indices (
    index_id            serial PRIMARY KEY,
    code                text NOT NULL UNIQUE,     -- 'GE500', 'GE500EW', 'SEC_MELEE_EQUIPMENT'
    name                text NOT NULL,
    kind                text NOT NULL CHECK (kind IN ('headline', 'sector', 'experimental')),
    sector              text,                     -- set for kind='sector'
    description         text,
    methodology_version text NOT NULL,
    config_json         jsonb NOT NULL,           -- the exact IndexConfig used
    updated_at          timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE index_values (
    index_id      integer NOT NULL REFERENCES indices(index_id) ON DELETE CASCADE,
    date          date NOT NULL,
    value         double precision NOT NULL,
    ret_1d        double precision,
    constituents  integer,
    effective_n   double precision,
    top1_weight   double precision,
    top10_weight  double precision,
    provenance    text NOT NULL CHECK (provenance IN ('OBSERVED','RECONSTRUCTED','BACKCAST')),
    source        text NOT NULL,       -- 'wiki_collector' | 'wiki_timeseries' | 'weirdgloop'
    PRIMARY KEY (index_id, date)
);
CREATE INDEX idx_index_values_date ON index_values (date);

-- Point-in-time membership: each rebalance's basket as of its effective_date.
-- Rebuilt by every `publish run`; deterministic given the same observations and
-- methodology (there is no versioning of earlier publications).
CREATE TABLE index_constituents (
    index_id       integer NOT NULL REFERENCES indices(index_id) ON DELETE CASCADE,
    effective_date date NOT NULL,
    item_id        integer NOT NULL REFERENCES items(item_id),
    weight         double precision NOT NULL,
    rank           integer NOT NULL,
    capped         boolean NOT NULL DEFAULT false,
    PRIMARY KEY (index_id, effective_date, item_id)
);
CREATE INDEX idx_constituents_lookup ON index_constituents (index_id, effective_date);
CREATE INDEX idx_constituents_item ON index_constituents (item_id);

-- Per-item contribution to an index's daily move (weight_{t-1} * return_t).
-- Only the trailing window the site actually shows is stored.
CREATE TABLE index_contributions (
    index_id     integer NOT NULL REFERENCES indices(index_id) ON DELETE CASCADE,
    date         date NOT NULL,
    item_id      integer NOT NULL REFERENCES items(item_id),
    weight       double precision NOT NULL,
    contribution double precision NOT NULL,
    PRIMARY KEY (index_id, date, item_id)
);
CREATE INDEX idx_contrib_date ON index_contributions (index_id, date);

-- scope: 'MARKET' or a sector name.
CREATE TABLE breadth_daily (
    scope           text NOT NULL,
    date            date NOT NULL,
    n_comparable    integer NOT NULL,
    pct_up          double precision,
    pct_down        double precision,
    pct_unchanged   double precision,
    pct_above_ma30  double precision,
    new_30d_highs   integer,
    new_30d_lows    integer,
    breadth_score   double precision,
    PRIMARY KEY (scope, date)
);
CREATE INDEX idx_breadth_date ON breadth_daily (date);

-- One row per item for the most recent published day: the workhorse read model
-- for screens, search results and item page headers.
CREATE TABLE item_daily_snapshot (
    item_id           integer PRIMARY KEY REFERENCES items(item_id),
    date              date NOT NULL,
    name              text NOT NULL,
    slug              text NOT NULL,
    sector            text,
    subindustry       text,
    price             double precision,
    ret_1d            double precision,
    ret_7d            double precision,
    ret_30d           double precision,
    total_volume      bigint,
    traded_value      double precision,
    median_tv_90d     double precision,
    volatility_30d    double precision,
    high_30d          double precision,
    low_30d           double precision,
    ma_7d             double precision,
    ma_30d            double precision,
    in_ge500          boolean NOT NULL DEFAULT false,
    ge500_weight      double precision,
    ge500_rank        integer,
    excluded_reason   text,
    liquidity_tier    text,
    volume_ratio_30d  double precision   -- today's volume vs its own 30d median
);
CREATE INDEX idx_snapshot_sector ON item_daily_snapshot (sector);
CREATE INDEX idx_snapshot_tv ON item_daily_snapshot (traded_value DESC);
CREATE INDEX idx_snapshot_ret ON item_daily_snapshot (ret_1d);
CREATE INDEX idx_snapshot_name_lower ON item_daily_snapshot (lower(name) text_pattern_ops);

-- Deterministically generated daily market report. facts_json holds every
-- number used, so the prose can never contain a figure absent from the data.
CREATE TABLE market_reports (
    date         date PRIMARY KEY,
    headline     text NOT NULL,
    summary      text NOT NULL,
    body_json    jsonb NOT NULL,
    facts_json   jsonb NOT NULL,
    generator    text NOT NULL,     -- 'deterministic-v1'
    generated_at timestamptz NOT NULL DEFAULT now()
);

-- Standalone macro series (Old School Bond, trading activity, realized vol).
CREATE TABLE macro_series (
    code       text NOT NULL,
    date       date NOT NULL,
    value      double precision NOT NULL,
    provenance text NOT NULL CHECK (provenance IN ('OBSERVED','RECONSTRUCTED','BACKCAST')),
    source     text NOT NULL,
    PRIMARY KEY (code, date)
);
