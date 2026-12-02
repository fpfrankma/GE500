-- GE500 data foundation, migration 001.
-- Conventions:
--   * All timestamps are timestamptz stored in UTC.
--   * interval_start is the SOURCE interval timestamp (start of the averaging window,
--     as reported by prices.runescape.wiki). ingested_at is OUR wall clock. Never conflate.
--   * provenance records how a row entered the database:
--       observed          -> fetched by our collector at/near real time (includes the
--                            72h self-heal window, which serves identical source data)
--       source_historical -> bulk-backfilled from a source's own history (e.g. /timeseries)
--       derived           -> computed by us from other rows
--       backcast          -> modeled/approximated history; NEVER present as observation

CREATE TABLE items (
    item_id                  integer PRIMARY KEY,
    name                     text NOT NULL,
    examine                  text,
    members                  boolean,
    buy_limit                integer,
    ge_value                 integer,
    high_alch                integer,
    low_alch                 integer,
    icon                     text,
    -- true when the row was auto-created because a price feed referenced an item id
    -- the mapping has not delivered yet (e.g. newly released item). Cleared by the
    -- next successful mapping ingest that includes the id.
    is_stub                  boolean NOT NULL DEFAULT false,
    first_seen_at            timestamptz NOT NULL DEFAULT now(),
    last_seen_at             timestamptz NOT NULL DEFAULT now(),
    removed_from_mapping_at  timestamptz
);

CREATE TABLE price_observations_hourly (
    item_id            integer NOT NULL REFERENCES items(item_id),
    interval_start     timestamptz NOT NULL,
    -- Average instant-buy price ("high") and instant-sell price ("low") over the hour,
    -- per the wiki real-time prices API. These are trade-derived averages, not an
    -- order-book bid/ask. NULL means no trades on that side during the interval.
    avg_high_price     numeric,
    avg_low_price      numeric,
    high_price_volume  bigint NOT NULL DEFAULT 0,
    low_price_volume   bigint NOT NULL DEFAULT 0,
    provenance         text NOT NULL DEFAULT 'observed'
                       CHECK (provenance IN ('observed','source_historical','derived','backcast')),
    ingested_at        timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (item_id, interval_start)
);
CREATE INDEX idx_hourly_interval ON price_observations_hourly (interval_start);

CREATE TABLE price_observations_daily (
    item_id            integer NOT NULL REFERENCES items(item_id),
    interval_start     timestamptz NOT NULL,   -- UTC midnight opening the 24h window
    avg_high_price     numeric,
    avg_low_price      numeric,
    high_price_volume  bigint NOT NULL DEFAULT 0,
    low_price_volume   bigint NOT NULL DEFAULT 0,
    provenance         text NOT NULL DEFAULT 'observed'
                       CHECK (provenance IN ('observed','source_historical','derived','backcast')),
    ingested_at        timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (item_id, interval_start)
);
CREATE INDEX idx_daily_interval ON price_observations_daily (interval_start);

-- Point-in-time capture of the /latest feed, stored only when an item's tuple
-- (high, high_time, low, low_time) differs from its most recent stored snapshot.
-- fetched_at is our clock: /latest has no interval semantics of its own.
CREATE TABLE latest_price_snapshots (
    item_id     integer NOT NULL REFERENCES items(item_id),
    fetched_at  timestamptz NOT NULL,
    high_price  bigint,
    high_time   timestamptz,
    low_price   bigint,
    low_time    timestamptz,
    PRIMARY KEY (item_id, fetched_at)
);
CREATE INDEX idx_latest_item_time ON latest_price_snapshots (item_id, fetched_at DESC);

CREATE TABLE pipeline_runs (
    run_id           bigserial PRIMARY KEY,
    job_name         text NOT NULL,
    endpoint         text,
    target_interval  timestamptz,
    started_at       timestamptz NOT NULL DEFAULT now(),
    finished_at      timestamptz,
    status           text NOT NULL DEFAULT 'running'
                     CHECK (status IN ('running','success','failure')),
    rows_received    integer,
    rows_inserted    integer,
    rows_skipped     integer,
    error            text
);
CREATE INDEX idx_runs_job_time ON pipeline_runs (job_name, started_at DESC);
CREATE INDEX idx_runs_status_time ON pipeline_runs (status, started_at DESC);

-- Raw source payloads (gzipped), so a future schema mistake never means data loss.
-- Policy (enforced in code): /mapping stored only when content hash changes;
-- /1h and /24h stored on every ingest; /latest not archived (the change-only
-- snapshot table already captures its information content).
CREATE TABLE raw_payloads (
    payload_id     bigserial PRIMARY KEY,
    endpoint       text NOT NULL,
    params         jsonb,
    fetched_at     timestamptz NOT NULL DEFAULT now(),
    sha256         text NOT NULL,
    byte_size_raw  integer NOT NULL,
    content_gzip   bytea NOT NULL
);
CREATE INDEX idx_raw_endpoint_time ON raw_payloads (endpoint, fetched_at DESC);
