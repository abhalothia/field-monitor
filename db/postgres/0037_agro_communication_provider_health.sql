-- Private, content-free LoopMessage sender health observed only by the worker.
-- This evidence neither enables traffic nor grants contact, consent, or endpoint
-- authority; the sender identifier and provider response are deliberately absent.

BEGIN;

SET LOCAL search_path = agro, pg_catalog;

CREATE TABLE IF NOT EXISTS agro_communication_provider_health (
    provider TEXT PRIMARY KEY,
    sender_found BOOLEAN NOT NULL,
    sender_active BOOLEAN NOT NULL,
    whatsapp_state TEXT NOT NULL CHECK (
        whatsapp_state IN ('active', 'degradation', 'outage', 'unknown')
    ),
    checked_at TIMESTAMPTZ NOT NULL,
    CHECK (NOT sender_active OR sender_found)
);

REVOKE ALL ON TABLE agro_communication_provider_health FROM PUBLIC;

COMMIT;
