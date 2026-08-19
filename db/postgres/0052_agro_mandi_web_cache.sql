-- Daily cache of web-grounded mandi price summaries (Gemini Google-Search
-- grounding), used when no data.gov.in API key is configured. One row per
-- district, refreshed at most once/day, so grounded lookups aren't repeated on
-- every message. The summary is prose (price + date + source), presented with
-- an "approximate" caveat since it is web-sourced, not the official feed.

BEGIN;

SET LOCAL search_path = agro, pg_catalog;

CREATE TABLE IF NOT EXISTS agro_mandi_web_cache (
    district TEXT PRIMARY KEY,
    summary TEXT NOT NULL,
    source TEXT,
    fetched_date TEXT NOT NULL
);

INSERT INTO agro_communication_schema_migrations (version, applied_at)
VALUES ('0052-agro-mandi-web-cache', CURRENT_TIMESTAMP)
ON CONFLICT (version) DO NOTHING;

COMMIT;
