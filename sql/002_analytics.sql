-- GE500 migration 002: derived analytics layer + Weirdgloop source table.

-- Deterministic daily analytical dataset, derived from price_observations_daily.
-- Reproducible: `analytics derive` deletes and recomputes any date range from
-- source observations. Raw observations are never modified.
--
-- representative_price ("blended daily price"): the volume-weighted blend of
-- the day's two side-averages:
--     (avg_high * vol_high + avg_low * vol_low) / (vol_high + vol_low)
-- falling back to the single available side when only one side traded, and to
-- the plain mean of available sides when both volumes are zero. This equals a
-- true daily VWAP only if the source's side-averages are unit-weighted, which
-- the source does not guarantee — so we do NOT call it VWAP.
CREATE TABLE daily_price_stats (
    item_id               integer NOT NULL REFERENCES items(item_id),
    date                  date NOT NULL,          -- UTC day the 24h window opens
    representative_price  numeric,
    avg_high              numeric,
    avg_low               numeric,
    volume_high           bigint NOT NULL DEFAULT 0,
    volume_low            bigint NOT NULL DEFAULT 0,
    total_volume          bigint NOT NULL DEFAULT 0,
    traded_value          numeric,                -- gp notional: high*volH + low*volL
    return_1d             double precision,       -- vs exactly 1 calendar day earlier
    return_7d             double precision,       -- vs exactly 7 calendar days earlier
    return_30d            double precision,
    volatility_7d         double precision,       -- stdev of return_1d, trailing 7d, min 5 obs
    volatility_30d        double precision,       -- trailing 30d, min 15 obs
    moving_average_7d     numeric,                -- trailing incl. today, min 4 obs
    moving_average_30d    numeric,                -- min 15 obs
    high_30d              numeric,
    low_30d               numeric,
    observation_count     integer,                -- priced days in trailing 30d incl. today
    source_quality        text NOT NULL CHECK (source_quality IN ('two_sided','one_sided','zero_volume')),
    source_provenance     text NOT NULL,          -- provenance of the underlying observation row
    provenance            text NOT NULL DEFAULT 'derived' CHECK (provenance = 'derived'),
    derived_at            timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (item_id, date)
);
CREATE INDEX idx_dps_date ON daily_price_stats (date);

-- Weirdgloop historical GE data (api.weirdgloop.org) is a DIFFERENT source
-- (official in-game guide prices) from the wiki real-time feed. It is kept in
-- its own table and never merged into price observation tables: comparisons
-- and any future splicing must be explicit and documented.
CREATE TABLE daily_prices_weirdgloop (
    item_id      integer NOT NULL REFERENCES items(item_id),
    date         date NOT NULL,
    price        numeric NOT NULL,   -- official guide price for the day
    volume       bigint,             -- present only for some items/periods
    ingested_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (item_id, date)
);
CREATE INDEX idx_wg_date ON daily_prices_weirdgloop (date);
