-- Private, single-attempt sender confirmations for governed media drafts.
-- This records outbound delivery state and opaque correlation only.  It does
-- not publish a candidate, change farm truth, or enable provider traffic.

BEGIN;

SET LOCAL search_path = agro, pg_catalog;

CREATE TABLE IF NOT EXISTS agro_communication_interpretation_confirmations (
    interpretation_id TEXT PRIMARY KEY
        REFERENCES agro_communication_interpretations(id),
    context_token_hash TEXT NOT NULL UNIQUE CHECK (
        length(context_token_hash) = 64
        AND context_token_hash = lower(context_token_hash)
    ),
    provider_message_id TEXT UNIQUE,
    status TEXT NOT NULL CHECK (status IN (
        'pending', 'dispatching', 'accepted', 'failed', 'unknown', 'confirmed', 'declined'
    )),
    final_send_reserved_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL,
    CHECK ((status = 'dispatching' AND final_send_reserved_at IS NOT NULL)
        OR status <> 'dispatching')
);

CREATE INDEX IF NOT EXISTS agro_idx_interpretation_confirmations_open
    ON agro_communication_interpretation_confirmations (status, interpretation_id)
    WHERE status = 'accepted';

CREATE OR REPLACE FUNCTION agro_reject_interpretation_confirmation_delete()
RETURNS trigger
LANGUAGE plpgsql
AS $function$
BEGIN
    RAISE EXCEPTION 'communication interpretation confirmations are append-only';
END;
$function$;

DROP TRIGGER IF EXISTS agro_communication_interpretation_confirmations_no_delete
    ON agro_communication_interpretation_confirmations;
CREATE TRIGGER agro_communication_interpretation_confirmations_no_delete
    BEFORE DELETE ON agro_communication_interpretation_confirmations
    FOR EACH ROW EXECUTE FUNCTION agro_reject_interpretation_confirmation_delete();

REVOKE ALL ON TABLE agro_communication_interpretation_confirmations FROM PUBLIC;
REVOKE ALL ON FUNCTION agro_reject_interpretation_confirmation_delete() FROM PUBLIC;

COMMIT;
