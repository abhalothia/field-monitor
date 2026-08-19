-- Bind worker health evidence to the exact configured sender without storing it.
-- Existing snapshots have no binding and intentionally fail closed until refresh.

BEGIN;

SET LOCAL search_path = agro, pg_catalog;

ALTER TABLE agro_communication_provider_health
    ADD COLUMN IF NOT EXISTS sender_fingerprint TEXT;

ALTER TABLE agro_communication_provider_health
    DROP CONSTRAINT IF EXISTS agro_communication_provider_health_sender_fingerprint_check;
ALTER TABLE agro_communication_provider_health
    ADD CONSTRAINT agro_communication_provider_health_sender_fingerprint_check
    CHECK (sender_fingerprint IS NULL OR sender_fingerprint ~ '^[0-9a-f]{64}$');

REVOKE ALL ON TABLE agro_communication_provider_health FROM PUBLIC;

COMMIT;
