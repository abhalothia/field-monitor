-- Private, replay-safe, media-only communication interpretation ledger.
-- Drafts remain sender-confirmable and manager-publishable; this migration
-- neither enables traffic nor creates candidates or canonical farm records.

BEGIN;

SET LOCAL search_path = agro, pg_catalog;

CREATE TABLE IF NOT EXISTS agro_communication_interpretations (
    id TEXT PRIMARY KEY,
    event_id TEXT NOT NULL UNIQUE REFERENCES agro_communication_events(id),
    interaction_run_id TEXT REFERENCES agro_communication_interaction_runs(id),
    reflection_id TEXT REFERENCES agro_communication_farm_reflections(id),
    profile_id TEXT NOT NULL REFERENCES agro_communication_profiles(id),
    endpoint_id TEXT NOT NULL REFERENCES agro_communication_endpoints(id),
    allocation_id TEXT NOT NULL REFERENCES agro_crop_allocations(id),
    actor_person_id TEXT NOT NULL REFERENCES agro_people(id),
    interpreter_version TEXT,
    model TEXT,
    evidence_refs_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    evidence_digest TEXT,
    input_digest TEXT,
    output_digest TEXT,
    draft_json JSONB,
    status TEXT NOT NULL CHECK (status IN (
        'pending', 'waiting_for_evidence', 'awaiting_confirmation',
        'review_required', 'confirmed', 'declined', 'submitted'
    )),
    claim_token TEXT,
    claim_expires_at TIMESTAMPTZ,
    attempt_started_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL,
    CHECK ((status = 'awaiting_confirmation' AND draft_json IS NOT NULL)
        OR status <> 'awaiting_confirmation')
);

-- The event unique constraint indexes event_id.  These indexes cover every
-- remaining FK and the worker's locked, partial pending queue.
CREATE INDEX IF NOT EXISTS agro_idx_communication_interpretations_interaction
    ON agro_communication_interpretations (interaction_run_id)
    WHERE interaction_run_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS agro_idx_communication_interpretations_reflection
    ON agro_communication_interpretations (reflection_id)
    WHERE reflection_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS agro_idx_communication_interpretations_profile
    ON agro_communication_interpretations (profile_id);
CREATE INDEX IF NOT EXISTS agro_idx_communication_interpretations_endpoint
    ON agro_communication_interpretations (endpoint_id);
CREATE INDEX IF NOT EXISTS agro_idx_communication_interpretations_allocation
    ON agro_communication_interpretations (allocation_id);
CREATE INDEX IF NOT EXISTS agro_idx_communication_interpretations_actor
    ON agro_communication_interpretations (actor_person_id);
CREATE INDEX IF NOT EXISTS agro_idx_communication_interpretations_claimable
    ON agro_communication_interpretations (status, claim_expires_at, created_at, id)
    WHERE status IN ('pending', 'waiting_for_evidence')
      AND claim_token IS NULL
      AND attempt_started_at IS NULL;

CREATE OR REPLACE FUNCTION agro_reject_communication_interpretation_capture_mutation()
RETURNS trigger
LANGUAGE plpgsql
AS $function$
BEGIN
    RAISE EXCEPTION 'communication interpretation capture is immutable';
END;
$function$;

DROP TRIGGER IF EXISTS agro_communication_interpretations_capture_immutable
    ON agro_communication_interpretations;
CREATE TRIGGER agro_communication_interpretations_capture_immutable
    BEFORE UPDATE OF id, event_id, interaction_run_id, reflection_id, profile_id,
                     endpoint_id, allocation_id, actor_person_id, created_at
    ON agro_communication_interpretations
    FOR EACH ROW EXECUTE FUNCTION agro_reject_communication_interpretation_capture_mutation();

DROP TRIGGER IF EXISTS agro_communication_interpretations_no_delete
    ON agro_communication_interpretations;
CREATE TRIGGER agro_communication_interpretations_no_delete
    BEFORE DELETE ON agro_communication_interpretations
    FOR EACH ROW EXECUTE FUNCTION agro_reject_communication_interpretation_capture_mutation();

REVOKE ALL ON TABLE agro_communication_interpretations FROM PUBLIC;
REVOKE ALL ON FUNCTION agro_reject_communication_interpretation_capture_mutation() FROM PUBLIC;

COMMIT;
