-- Private audit records for bounded, owner/admin WhatsApp read commands.
-- These commands intentionally retain only a one-way input fingerprint, typed
-- arguments, and a deterministic result; raw WhatsApp text remains sealed in
-- the receipt workflow and is never exposed through the browser data API.

BEGIN;

SET LOCAL search_path = agro, pg_catalog;

CREATE TABLE IF NOT EXISTS agro_communication_admin_queries (
    id TEXT PRIMARY KEY,
    event_id TEXT NOT NULL UNIQUE REFERENCES agro_communication_events(id),
    person_id TEXT NOT NULL REFERENCES agro_people(id),
    endpoint_id TEXT NOT NULL REFERENCES agro_communication_endpoints(id),
    portal_id TEXT NOT NULL REFERENCES agro_customer_portals(id),
    intent TEXT NOT NULL CHECK (intent IN (
        'operating.summary.read', 'disease.reported.read',
        'visit.coverage.read', 'farm.status.read', 'farm.disease.read'
    )),
    input_fingerprint TEXT NOT NULL CHECK (
        char_length(input_fingerprint) = 64 AND input_fingerprint = lower(input_fingerprint)
    ),
    arguments_json JSONB NOT NULL,
    result_json JSONB NOT NULL,
    reply_text TEXT NOT NULL,
    reply_status TEXT NOT NULL CHECK (reply_status IN (
        'pending', 'dispatching', 'accepted', 'failed', 'unknown'
    )),
    provider_message_id TEXT UNIQUE,
    reply_updated_at TIMESTAMPTZ NOT NULL,
    created_at TIMESTAMPTZ NOT NULL
);

CREATE INDEX IF NOT EXISTS agro_idx_communication_admin_queries_person_created
    ON agro_communication_admin_queries (person_id, created_at);
CREATE INDEX IF NOT EXISTS agro_idx_communication_admin_queries_reply
    ON agro_communication_admin_queries (reply_status, reply_updated_at);

REVOKE ALL ON TABLE agro_communication_admin_queries FROM PUBLIC;

COMMIT;
