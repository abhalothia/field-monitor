-- Private, phone-free execution ledger for code-defined operating agents.
-- A run freezes canonical people and group reasons, then links only to the
-- existing communication workflow/outbox path. It never authorizes a send.

BEGIN;

SET LOCAL search_path = agro, pg_catalog;

CREATE TABLE IF NOT EXISTS agro_operating_agent_runs (
    id TEXT PRIMARY KEY,
    portal_id TEXT NOT NULL REFERENCES agro_customer_portals(id),
    agent_key TEXT NOT NULL CHECK (
        agent_key = lower(agent_key)
        AND char_length(agent_key) BETWEEN 2 AND 80
        AND agent_key ~ '^[a-z][a-z0-9-]*$'
    ),
    agent_version INTEGER NOT NULL CHECK (agent_version > 0),
    definition_json JSONB NOT NULL CHECK (jsonb_typeof(definition_json) = 'object'),
    scheduled_for TIMESTAMPTZ NOT NULL,
    status TEXT NOT NULL CHECK (status IN (
        'planned', 'handed_off', 'suppressed', 'completed', 'cancelled'
    )),
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL,
    UNIQUE (portal_id, agent_key, agent_version, scheduled_for)
);

CREATE TABLE IF NOT EXISTS agro_operating_agent_run_recipients (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES agro_operating_agent_runs(id),
    person_id TEXT NOT NULL REFERENCES agro_people(id),
    recipient_role TEXT NOT NULL CHECK (recipient_role IN ('admin', 'field_worker', 'farmer')),
    group_reasons_json JSONB NOT NULL CHECK (
        jsonb_typeof(group_reasons_json) = 'array'
        AND jsonb_array_length(group_reasons_json) > 0
    ),
    status TEXT NOT NULL CHECK (status IN ('selected', 'handed_off', 'suppressed', 'completed')),
    suppression_reason TEXT,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL,
    UNIQUE (run_id, person_id),
    CHECK (
        (status = 'suppressed' AND suppression_reason IS NOT NULL)
        OR (status <> 'suppressed' AND suppression_reason IS NULL)
    )
);

CREATE TABLE IF NOT EXISTS agro_operating_agent_workflow_links (
    id TEXT PRIMARY KEY,
    run_recipient_id TEXT NOT NULL REFERENCES agro_operating_agent_run_recipients(id),
    workflow_run_id TEXT NOT NULL UNIQUE REFERENCES agro_communication_workflow_runs(id),
    created_at TIMESTAMPTZ NOT NULL
);

CREATE INDEX IF NOT EXISTS agro_idx_operating_agent_runs_portal_status
    ON agro_operating_agent_runs (portal_id, status, scheduled_for DESC);
CREATE INDEX IF NOT EXISTS agro_idx_operating_agent_run_recipients_person
    ON agro_operating_agent_run_recipients (person_id, status, run_id);
CREATE INDEX IF NOT EXISTS agro_idx_operating_agent_workflow_links_recipient
    ON agro_operating_agent_workflow_links (run_recipient_id, workflow_run_id);

REVOKE ALL ON TABLE agro_operating_agent_runs FROM PUBLIC, anon, authenticated;
REVOKE ALL ON TABLE agro_operating_agent_run_recipients FROM PUBLIC, anon, authenticated;
REVOKE ALL ON TABLE agro_operating_agent_workflow_links FROM PUBLIC, anon, authenticated;

GRANT SELECT, INSERT ON TABLE agro_operating_agent_runs TO agro_vc_runtime;
GRANT UPDATE (status, updated_at) ON TABLE agro_operating_agent_runs TO agro_vc_runtime;
GRANT SELECT, INSERT ON TABLE agro_operating_agent_run_recipients TO agro_vc_runtime;
GRANT UPDATE (status, suppression_reason, updated_at)
    ON TABLE agro_operating_agent_run_recipients TO agro_vc_runtime;
GRANT SELECT, INSERT ON TABLE agro_operating_agent_workflow_links TO agro_vc_runtime;

COMMIT;
