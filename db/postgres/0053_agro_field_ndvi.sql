-- Cached Sentinel-2 NDVI (crop vigor from space) per farmer field. NDVI is
-- expensive (processing units) and Sentinel-2 revisits every ~5 days, so we
-- cache one value per field and refresh at most weekly. Populated on demand
-- from the farmer's GPS point (trackwick_location_observations).

BEGIN;

SET LOCAL search_path = agro, pg_catalog;

CREATE TABLE IF NOT EXISTS agro_field_ndvi (
    party_id TEXT PRIMARY KEY,
    latitude DOUBLE PRECISION,
    longitude DOUBLE PRECISION,
    ndvi_mean DOUBLE PRECISION,
    ndvi_class TEXT,
    window_to TEXT,
    fetched_at TEXT NOT NULL
);

INSERT INTO agro_communication_schema_migrations (version, applied_at)
VALUES ('0053-agro-field-ndvi', CURRENT_TIMESTAMP)
ON CONFLICT (version) DO NOTHING;

COMMIT;
