-- Durable, bounded follow-up and escalation steps for weekly WhatsApp runs.
-- A step is captured once; reminder interactions can be bound only once and
-- every provider attempt still passes through the existing private outbox.

BEGIN;

SET LOCAL search_path = agro, pg_catalog;

CREATE TABLE IF NOT EXISTS agro_communication_workflow_run_steps (
    id TEXT PRIMARY KEY,
    workflow_run_id TEXT NOT NULL REFERENCES agro_communication_workflow_runs(id),
    sequence_number INTEGER NOT NULL CHECK (sequence_number > 0),
    kind TEXT NOT NULL CHECK (kind IN ('reminder', 'escalation')),
    due_at TIMESTAMPTZ NOT NULL,
    status TEXT NOT NULL CHECK (status IN (
        'pending', 'ready', 'dispatched', 'suppressed', 'failed', 'unknown',
        'open', 'resolved', 'cancelled'
    )),
    interaction_run_id TEXT UNIQUE REFERENCES agro_communication_interaction_runs(id),
    owner_id TEXT REFERENCES agro_people(id),
    resolved_by_person_id TEXT REFERENCES agro_people(id),
    resolution_note TEXT,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL,
    UNIQUE (workflow_run_id, sequence_number),
    CHECK (
        (kind = 'reminder' AND owner_id IS NULL)
        OR (kind = 'escalation' AND owner_id IS NOT NULL)
    ),
    CHECK (
        (status = 'resolved' AND resolved_by_person_id IS NOT NULL AND resolution_note IS NOT NULL)
        OR (status != 'resolved' AND resolved_by_person_id IS NULL AND resolution_note IS NULL)
    )
);

CREATE INDEX IF NOT EXISTS agro_idx_communication_workflow_run_steps_due
    ON agro_communication_workflow_run_steps (status, due_at, kind);
CREATE INDEX IF NOT EXISTS agro_idx_communication_workflow_run_steps_run
    ON agro_communication_workflow_run_steps (workflow_run_id, sequence_number);

CREATE OR REPLACE FUNCTION agro_reject_workflow_step_capture_mutation()
RETURNS trigger
LANGUAGE plpgsql
AS $function$
BEGIN
    RAISE EXCEPTION 'communication workflow step capture is immutable';
END;
$function$;

CREATE OR REPLACE FUNCTION agro_validate_workflow_step_interaction_binding()
RETURNS trigger
LANGUAGE plpgsql
AS $function$
BEGIN
    IF OLD.interaction_run_id IS NULL AND NEW.interaction_run_id IS NOT NULL THEN
        RETURN NEW;
    END IF;
    RAISE EXCEPTION 'communication workflow step interaction binding is immutable';
END;
$function$;

DROP TRIGGER IF EXISTS agro_communication_workflow_run_steps_capture_immutable
    ON agro_communication_workflow_run_steps;
CREATE TRIGGER agro_communication_workflow_run_steps_capture_immutable
    BEFORE UPDATE OF id, workflow_run_id, sequence_number, kind, due_at, owner_id, created_at
    ON agro_communication_workflow_run_steps
    FOR EACH ROW EXECUTE FUNCTION agro_reject_workflow_step_capture_mutation();

DROP TRIGGER IF EXISTS agro_communication_workflow_run_steps_interaction_bind_once
    ON agro_communication_workflow_run_steps;
CREATE TRIGGER agro_communication_workflow_run_steps_interaction_bind_once
    BEFORE UPDATE OF interaction_run_id ON agro_communication_workflow_run_steps
    FOR EACH ROW EXECUTE FUNCTION agro_validate_workflow_step_interaction_binding();

DROP TRIGGER IF EXISTS agro_communication_workflow_run_steps_no_delete
    ON agro_communication_workflow_run_steps;
CREATE TRIGGER agro_communication_workflow_run_steps_no_delete
    BEFORE DELETE ON agro_communication_workflow_run_steps
    FOR EACH ROW EXECUTE FUNCTION agro_reject_workflow_step_capture_mutation();

REVOKE ALL ON TABLE agro_communication_workflow_run_steps FROM PUBLIC;
REVOKE ALL ON FUNCTION agro_reject_workflow_step_capture_mutation() FROM PUBLIC;
REVOKE ALL ON FUNCTION agro_validate_workflow_step_interaction_binding() FROM PUBLIC;

COMMIT;
