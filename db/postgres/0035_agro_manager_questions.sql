-- Audited browser owner/admin questions over prepared, read-only operating
-- projections. Raw question prose is not retained and this table grants no
-- database, tool, or write authority.

BEGIN;

SET LOCAL search_path = agro, pg_catalog;

CREATE TABLE IF NOT EXISTS agro_manager_question_events (
    id TEXT PRIMARY KEY,
    portal_id TEXT NOT NULL REFERENCES agro_customer_portals(id),
    person_id TEXT NOT NULL REFERENCES agro_people(id),
    input_fingerprint TEXT NOT NULL CHECK (
        char_length(input_fingerprint) = 64 AND input_fingerprint = lower(input_fingerprint)
    ),
    intent TEXT NOT NULL CHECK (intent IN (
        'operating.summary.read', 'disease.reported.read',
        'visit.coverage.read', 'farm.status.read', 'farm.disease.read'
    )),
    arguments_json JSONB NOT NULL,
    result_json JSONB NOT NULL,
    answer_text TEXT NOT NULL,
    source_label TEXT NOT NULL,
    as_of TEXT,
    limitations_json JSONB NOT NULL,
    links_json JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL
);

CREATE INDEX IF NOT EXISTS agro_idx_manager_question_events_portal_created
    ON agro_manager_question_events (portal_id, created_at DESC);
CREATE INDEX IF NOT EXISTS agro_idx_manager_question_events_person_created
    ON agro_manager_question_events (person_id, created_at DESC);

REVOKE ALL ON TABLE agro_manager_question_events FROM PUBLIC;

COMMIT;
