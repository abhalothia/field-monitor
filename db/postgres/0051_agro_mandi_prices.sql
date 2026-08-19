-- Daily mandi (market) prices cached from data.gov.in (Agmarknet), scoped to
-- Fortune's districts. One row per market x commodity x arrival date. Refreshed
-- daily and served per farmer (their district) without noise.

BEGIN;

SET LOCAL search_path = agro, pg_catalog;

CREATE TABLE IF NOT EXISTS agro_mandi_prices (
    id TEXT PRIMARY KEY,
    state TEXT NOT NULL,
    district TEXT NOT NULL,
    market TEXT NOT NULL,
    commodity TEXT NOT NULL,
    variety TEXT,
    min_price INTEGER,
    max_price INTEGER,
    modal_price INTEGER,
    arrival_date TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    UNIQUE (state, district, market, commodity, arrival_date)
);

CREATE INDEX IF NOT EXISTS agro_mandi_prices_district ON agro_mandi_prices (district, commodity, arrival_date);

INSERT INTO agro_communication_schema_migrations (version, applied_at)
VALUES ('0051-agro-mandi-prices', CURRENT_TIMESTAMP)
ON CONFLICT (version) DO NOTHING;

COMMIT;
