-- 2026-08-12 — day-ahead electricity prices (ENTSO-E Transparency Platform)
--
-- Backing store for the dynamic energy price the AI Agent quotes to residents in
-- the Netherlands and Belgium. Filled by scripts/fetch_energy_prices.py on a cron;
-- read by n8n (node "Fetch Energy Price") through the read-only views below.
--
-- The table stays EMPTY until an ENTSO-E API token is installed. Every reader is
-- written to degrade to "no price context" on an empty table, so applying this
-- migration changes nothing about the bot's behaviour today.
--
-- Apply:
--   docker exec -i maihome-postgres psql -U maihome -d maihome_data \
--     -v ON_ERROR_STOP=1 -f - < migrations/2026-08-12_energy_prices.sql

BEGIN;

CREATE TABLE IF NOT EXISTS energy_prices (
    -- Bidding zone, not country: ENTSO-E prices a market area.
    --   NL = 10YNL----------L   BE = 10YBE----------2
    bidding_zone   text        NOT NULL CHECK (bidding_zone IN ('NL', 'BE')),
    -- Delivery hour, always stored as UTC instants. Local time is a display concern.
    ts_start       timestamptz NOT NULL,
    ts_end         timestamptz NOT NULL,
    -- ENTSO-E publishes EUR/MWh. Stored verbatim; /1000 for the €/kWh a resident
    -- recognises from their bill. Can be negative — that is real, not a bug.
    price_eur_mwh  numeric(12, 4) NOT NULL,
    source         text        NOT NULL DEFAULT 'entsoe:A44',
    fetched_at     timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (bidding_zone, ts_start),
    CONSTRAINT energy_prices_interval_sane CHECK (ts_end > ts_start)
);

COMMENT ON TABLE energy_prices IS
    'Day-ahead electricity prices per bidding zone (ENTSO-E document A44). '
    'Written by scripts/fetch_energy_prices.py; read by n8n. Empty until a token exists.';

-- The only access pattern that matters: "price for this zone around now".
CREATE INDEX IF NOT EXISTS idx_energy_prices_zone_time
    ON energy_prices (bidding_zone, ts_start DESC);

-- Current delivery hour, one row per zone at most. Empty when prices are stale
-- or absent — which is exactly the "stay quiet" signal the readers rely on.
CREATE OR REPLACE VIEW energy_price_now AS
SELECT DISTINCT ON (bidding_zone)
       bidding_zone,
       ts_start,
       ts_end,
       price_eur_mwh,
       round(price_eur_mwh / 1000.0, 4) AS price_eur_kwh,
       fetched_at
FROM   energy_prices
WHERE  now() >= ts_start
  AND  now() <  ts_end
ORDER  BY bidding_zone, ts_start DESC;

COMMENT ON VIEW energy_price_now IS
    'The price for the hour we are in right now, per zone. No row = no price known.';

-- Everything still ahead of us today and tomorrow, for "when is it cheapest to
-- run the washing machine" — the question this whole integration exists to answer.
CREATE OR REPLACE VIEW energy_price_upcoming AS
SELECT bidding_zone,
       ts_start,
       ts_end,
       price_eur_mwh,
       round(price_eur_mwh / 1000.0, 4) AS price_eur_kwh
FROM   energy_prices
WHERE  ts_end > now()
  AND  ts_start < now() + interval '36 hours'
ORDER  BY bidding_zone, ts_start;

COMMENT ON VIEW energy_price_upcoming IS
    'Remaining priced hours in the published window (up to ~36h ahead).';

-- n8n reads, never writes. The fetcher connects as maihome (owner) instead.
GRANT SELECT ON energy_prices, energy_price_now, energy_price_upcoming TO n8n_app;
GRANT SELECT ON energy_prices, energy_price_now, energy_price_upcoming TO n8n_agent_ro;

COMMIT;
