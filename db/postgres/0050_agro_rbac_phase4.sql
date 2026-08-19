-- RBAC phase 4: field-officer identities + a review queue for scoped writes.
--
-- Field officers have no phone in the TrackWick data, so they are provisioned
-- explicitly (phone -> officer party). Farmers and field officers can submit
-- update requests about records in their own scope; these are captured for an
-- owner/admin to review rather than mutating the read-only source. TEXT/INTEGER
-- only for SQLite+Postgres parity.

BEGIN;

SET LOCAL search_path = agro, pg_catalog;

CREATE TABLE IF NOT EXISTS agro_field_officer_identities (
    phone TEXT PRIMARY KEY,
    officer_party_id TEXT,
    display_name TEXT,
    created_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS agro_record_update_requests (
    id TEXT PRIMARY KEY,
    requester_phone TEXT NOT NULL,
    requester_role TEXT NOT NULL,
    subject TEXT NOT NULL CHECK (length(subject) BETWEEN 1 AND 2000),
    target_hint TEXT,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected')),
    resolution TEXT,
    resolved_by_phone TEXT,
    created_at TIMESTAMPTZ NOT NULL,
    resolved_at TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS agro_record_update_requests_status ON agro_record_update_requests (status, created_at);

INSERT INTO agro_communication_schema_migrations (version, applied_at)
VALUES ('0050-agro-rbac-phase4', CURRENT_TIMESTAMP)
ON CONFLICT (version) DO NOTHING;

COMMIT;
