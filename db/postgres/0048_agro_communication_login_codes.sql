-- One-time WhatsApp sign-in codes for the cohesive LoopMessage portal login.
--
-- A short-lived, hashed 6-digit code is delivered over the same LoopMessage
-- WhatsApp sender as the assistant. Columns are TEXT/INTEGER only (epoch
-- seconds, no boolean/timestamp) so the shared SQLite+Postgres repository code
-- behaves identically on both dialects.

BEGIN;

SET LOCAL search_path = agro, pg_catalog;

CREATE TABLE IF NOT EXISTS agro_communication_login_codes (
    phone TEXT PRIMARY KEY,
    code_hash TEXT NOT NULL,
    expires_epoch INTEGER NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    created_epoch INTEGER NOT NULL
);

INSERT INTO agro_communication_schema_migrations (version, applied_at)
VALUES ('0048-agro-communication-login-codes', CURRENT_TIMESTAMP)
ON CONFLICT (version) DO NOTHING;

COMMIT;
