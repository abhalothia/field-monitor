-- Admin-configured auto-reply rules for inbound WhatsApp messages.
--
-- A rule is a narrow match -> reply pair.  The first enabled rule (by position)
-- that matches an inbound message's transient text produces exactly one
-- automatic reply.  This relation never records message contents and is not
-- exposed to Supabase's Data API; it only stores admin-authored rule text.

BEGIN;

SET LOCAL search_path = agro, pg_catalog;

CREATE TABLE IF NOT EXISTS agro_communication_auto_reply_rules (
    id TEXT PRIMARY KEY,
    match_type TEXT NOT NULL CHECK (match_type IN ('any', 'exact', 'contains', 'starts_with')),
    pattern TEXT,
    reply_text TEXT NOT NULL CHECK (length(reply_text) BETWEEN 1 AND 1000),
    is_enabled BOOLEAN NOT NULL DEFAULT TRUE,
    position INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL,
    created_by_person_id TEXT REFERENCES agro_people(id),
    CONSTRAINT agro_auto_reply_pattern_shape CHECK (
        (match_type = 'any' AND pattern IS NULL)
        OR (match_type <> 'any' AND pattern IS NOT NULL AND length(pattern) BETWEEN 1 AND 200)
    )
);

INSERT INTO agro_communication_schema_migrations (version, applied_at)
VALUES ('0045-agro-communication-auto-reply-rules', CURRENT_TIMESTAMP)
ON CONFLICT (version) DO NOTHING;

COMMIT;
