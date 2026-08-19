-- Fortune's own writable operating notes — data owners/admins record directly
-- (decisions, procurement facts, reminders) that does NOT come from the
-- read-only TrackWick ingest. Every note is attributed to its author's phone
-- and role for a simple audit trail. TEXT/INTEGER only for SQLite+Postgres
-- parity.

BEGIN;

SET LOCAL search_path = agro, pg_catalog;

CREATE TABLE IF NOT EXISTS agro_operating_notes (
    id TEXT PRIMARY KEY,
    author_phone TEXT NOT NULL,
    author_role TEXT NOT NULL,
    note TEXT NOT NULL CHECK (length(note) BETWEEN 1 AND 4000),
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'archived')),
    created_at TIMESTAMPTZ NOT NULL
);

CREATE INDEX IF NOT EXISTS agro_operating_notes_created ON agro_operating_notes (created_at);

INSERT INTO agro_communication_schema_migrations (version, applied_at)
VALUES ('0049-agro-operating-notes', CURRENT_TIMESTAMP)
ON CONFLICT (version) DO NOTHING;

COMMIT;
