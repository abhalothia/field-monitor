-- Per-contact intelligence for the WhatsApp auto-reply assistant:
--   1. contact profiles — admin-authored core info + an optional custom system
--      prompt, so the assistant knows who it is talking to; and
--   2. conversation turns — a bounded plaintext memory of recent inbound/outbound
--      messages per phone, so replies have continuity instead of re-greeting.
--
-- These relations exist only to make the assistant contextual. They are not
-- exposed to Supabase's Data API and never establish a person, portal role,
-- farm, or operating relationship.

BEGIN;

SET LOCAL search_path = agro, pg_catalog;

CREATE TABLE IF NOT EXISTS agro_communication_contact_profiles (
    id TEXT PRIMARY KEY,
    phone TEXT NOT NULL UNIQUE,
    display_name TEXT,
    core_info TEXT,
    custom_prompt TEXT,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL,
    created_by_person_id TEXT REFERENCES agro_people(id),
    CONSTRAINT agro_contact_profile_core_len CHECK (core_info IS NULL OR length(core_info) <= 4000),
    CONSTRAINT agro_contact_profile_prompt_len CHECK (custom_prompt IS NULL OR length(custom_prompt) <= 4000)
);

CREATE TABLE IF NOT EXISTS agro_communication_auto_reply_turns (
    id TEXT PRIMARY KEY,
    phone TEXT NOT NULL,
    direction TEXT NOT NULL CHECK (direction IN ('in', 'out')),
    body TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL
);

CREATE INDEX IF NOT EXISTS agro_auto_reply_turns_phone_time
    ON agro_communication_auto_reply_turns (phone, created_at);

INSERT INTO agro_communication_schema_migrations (version, applied_at)
VALUES ('0046-agro-communication-contact-intelligence', CURRENT_TIMESTAMP)
ON CONFLICT (version) DO NOTHING;

COMMIT;
