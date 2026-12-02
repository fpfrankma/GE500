-- GE500 migration 006: 5-minute observations.
--
-- Hourly bars are fine for an index but too coarse for trading research: a
-- flip's whole life can be shorter than one bar. The 5-minute feed gives 12x
-- the resolution for modelling whether an offer would actually have filled.
--
-- Same shape and same guarantees as price_observations_hourly: interval_start
-- is the SOURCE interval label, ingestion is idempotent on the primary key, and
-- provenance distinguishes what our collector saw from what we backfilled.
CREATE TABLE price_observations_5m (
    item_id            integer NOT NULL REFERENCES items(item_id),
    interval_start     timestamptz NOT NULL,
    avg_high_price     numeric,
    avg_low_price      numeric,
    high_price_volume  bigint NOT NULL DEFAULT 0,
    low_price_volume   bigint NOT NULL DEFAULT 0,
    provenance         text NOT NULL DEFAULT 'observed'
                       CHECK (provenance IN ('observed','source_historical','derived','backcast')),
    ingested_at        timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (item_id, interval_start)
);
CREATE INDEX idx_5m_interval ON price_observations_5m (interval_start);
CREATE INDEX idx_5m_item_time ON price_observations_5m (item_id, interval_start DESC);
