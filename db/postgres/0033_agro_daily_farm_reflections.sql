-- Reviewed daily WhatsApp crop reflections and their exact inbound evidence.
-- The transport receipt and storage objects stay private; this ledger exposes
-- only reviewed answers, deterministic scores, and authorized evidence links.

BEGIN;

SET LOCAL search_path = agro, pg_catalog;

CREATE TABLE IF NOT EXISTS agro_communication_farm_reflections (
    id TEXT PRIMARY KEY,
    workflow_run_id TEXT NOT NULL UNIQUE REFERENCES agro_communication_workflow_runs(id),
    farm_id TEXT NOT NULL REFERENCES agro_farms(id),
    allocation_id TEXT NOT NULL REFERENCES agro_crop_allocations(id),
    profile_id TEXT NOT NULL REFERENCES agro_communication_profiles(id),
    reflection_on DATE NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('collecting', 'reviewed', 'rejected')),
    crop_stage_answer TEXT,
    condition_answer TEXT CHECK (
        condition_answer IS NULL OR condition_answer IN ('on_track', 'watch', 'urgent')
    ),
    support_answer TEXT,
    reviewed_summary TEXT,
    reported_health_score INTEGER CHECK (
        reported_health_score IS NULL OR reported_health_score BETWEEN 0 AND 100
    ),
    evidence_completeness_score INTEGER NOT NULL DEFAULT 0 CHECK (
        evidence_completeness_score BETWEEN 0 AND 100
    ),
    reviewed_by_person_id TEXT REFERENCES agro_people(id),
    reviewed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL,
    UNIQUE (profile_id, allocation_id, reflection_on),
    CHECK (
        (status = 'reviewed' AND reviewed_by_person_id IS NOT NULL AND reviewed_at IS NOT NULL
         AND crop_stage_answer IS NOT NULL AND condition_answer IS NOT NULL
         AND support_answer IS NOT NULL AND reviewed_summary IS NOT NULL
         AND reported_health_score IS NOT NULL)
        OR (status != 'reviewed' AND reviewed_by_person_id IS NULL AND reviewed_at IS NULL
            AND reported_health_score IS NULL)
    )
);

CREATE TABLE IF NOT EXISTS agro_communication_farm_reflection_events (
    id TEXT PRIMARY KEY,
    reflection_id TEXT NOT NULL REFERENCES agro_communication_farm_reflections(id),
    event_id TEXT NOT NULL UNIQUE REFERENCES agro_communication_events(id),
    candidate_id TEXT NOT NULL UNIQUE REFERENCES agro_communication_candidates(id),
    captured_at TIMESTAMPTZ NOT NULL
);

CREATE INDEX IF NOT EXISTS agro_idx_communication_farm_reflections_farm_date
    ON agro_communication_farm_reflections (farm_id, reflection_on DESC);
CREATE INDEX IF NOT EXISTS agro_idx_communication_farm_reflections_review_queue
    ON agro_communication_farm_reflections (status, updated_at);
CREATE INDEX IF NOT EXISTS agro_idx_communication_farm_reflections_allocation
    ON agro_communication_farm_reflections (allocation_id, reflection_on DESC);
CREATE INDEX IF NOT EXISTS agro_idx_communication_farm_reflection_events_reflection
    ON agro_communication_farm_reflection_events (reflection_id, captured_at);

REVOKE ALL ON TABLE agro_communication_farm_reflections FROM PUBLIC;
REVOKE ALL ON TABLE agro_communication_farm_reflection_events FROM PUBLIC;

COMMIT;
