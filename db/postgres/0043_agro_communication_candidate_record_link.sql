-- Make every accepted communication candidate recoverable from one canonical
-- record link.  Publication creates the record and this link in one transaction.

BEGIN;

SET LOCAL search_path = agro, pg_catalog;

CREATE UNIQUE INDEX IF NOT EXISTS agro_idx_communication_candidates_accepted_record
    ON agro_communication_candidates (accepted_record_type, accepted_record_id)
    WHERE accepted_record_type = 'field_signal' AND accepted_record_id IS NOT NULL;

REVOKE ALL ON TABLE agro_communication_candidates FROM PUBLIC;

INSERT INTO agro_communication_schema_migrations (version, applied_at)
VALUES ('0043-agro-communication-candidate-record-link', CURRENT_TIMESTAMP)
ON CONFLICT (version) DO NOTHING;

COMMIT;
