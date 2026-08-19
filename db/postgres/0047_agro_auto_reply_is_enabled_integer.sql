-- Fix: the auto-reply rules `is_enabled` flag was created as BOOLEAN, but the
-- repository code (shared with SQLite, which has no boolean type) compares and
-- writes it as the integer 0/1. On PostgreSQL that raised
--   operator does not exist: boolean = integer
-- on the first query in the auto-reply path, which poisoned the request's
-- transaction and silently broke per-contact lookups and conversation memory.
-- Store it as INTEGER on both dialects.

BEGIN;

SET LOCAL search_path = agro, pg_catalog;

DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'agro'
          AND table_name = 'agro_communication_auto_reply_rules'
          AND column_name = 'is_enabled'
          AND data_type = 'boolean'
    ) THEN
        ALTER TABLE agro_communication_auto_reply_rules
            ALTER COLUMN is_enabled DROP DEFAULT,
            ALTER COLUMN is_enabled TYPE INTEGER USING (CASE WHEN is_enabled THEN 1 ELSE 0 END),
            ALTER COLUMN is_enabled SET DEFAULT 1;
    END IF;
END $$;

INSERT INTO agro_communication_schema_migrations (version, applied_at)
VALUES ('0047-agro-auto-reply-is-enabled-integer', CURRENT_TIMESTAMP)
ON CONFLICT (version) DO NOTHING;

COMMIT;
