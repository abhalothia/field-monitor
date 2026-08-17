-- Private portal groups for code-defined operating agents. Groups select
-- reviewed people; they are not provider group chats and never grant portal
-- authority, verify a phone, or create consent.

BEGIN;

SET LOCAL search_path = agro, pg_catalog;

CREATE TABLE IF NOT EXISTS agro_operating_groups (
    id TEXT PRIMARY KEY,
    portal_id TEXT NOT NULL REFERENCES agro_customer_portals(id),
    group_key TEXT NOT NULL CHECK (
        group_key = lower(group_key)
        AND char_length(group_key) BETWEEN 2 AND 80
        AND group_key ~ '^[a-z][a-z0-9-]*$'
    ),
    name TEXT NOT NULL CHECK (char_length(btrim(name)) BETWEEN 1 AND 120),
    group_type TEXT NOT NULL CHECK (group_type IN ('district', 'team', 'farmer_cohort')),
    district_context_key TEXT,
    status TEXT NOT NULL CHECK (status IN ('active', 'paused', 'archived')),
    created_by_person_id TEXT NOT NULL REFERENCES agro_people(id),
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL,
    UNIQUE (portal_id, group_key),
    CHECK (
        (group_type = 'district' AND district_context_key IS NOT NULL)
        OR (group_type IN ('team', 'farmer_cohort') AND district_context_key IS NULL)
    )
);

CREATE TABLE IF NOT EXISTS agro_operating_group_memberships (
    id TEXT PRIMARY KEY,
    group_id TEXT NOT NULL REFERENCES agro_operating_groups(id),
    person_id TEXT NOT NULL REFERENCES agro_people(id),
    member_kind TEXT NOT NULL CHECK (member_kind IN ('admin', 'field_worker', 'farmer')),
    membership_source TEXT NOT NULL CHECK (membership_source IN ('manual', 'district', 'reviewed_rule')),
    starts_on DATE NOT NULL,
    ends_on DATE,
    status TEXT NOT NULL CHECK (status IN ('active', 'ended')),
    reviewed_by_person_id TEXT NOT NULL REFERENCES agro_people(id),
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL,
    CHECK (
        (status = 'active' AND ends_on IS NULL)
        OR (status = 'ended' AND ends_on IS NOT NULL)
    )
);

CREATE INDEX IF NOT EXISTS agro_idx_operating_groups_portal_status
    ON agro_operating_groups (portal_id, status, group_key);
CREATE INDEX IF NOT EXISTS agro_idx_operating_groups_creator
    ON agro_operating_groups (created_by_person_id);
CREATE INDEX IF NOT EXISTS agro_idx_operating_group_memberships_group
    ON agro_operating_group_memberships (group_id, status, member_kind, person_id);
CREATE INDEX IF NOT EXISTS agro_idx_operating_group_memberships_person
    ON agro_operating_group_memberships (person_id, status, group_id);
CREATE INDEX IF NOT EXISTS agro_idx_operating_group_memberships_reviewer
    ON agro_operating_group_memberships (reviewed_by_person_id);
CREATE UNIQUE INDEX IF NOT EXISTS agro_idx_operating_group_memberships_one_active
    ON agro_operating_group_memberships (group_id, person_id)
    WHERE status = 'active';

REVOKE ALL ON TABLE agro_operating_groups FROM PUBLIC, anon, authenticated;
REVOKE ALL ON TABLE agro_operating_group_memberships FROM PUBLIC, anon, authenticated;

-- Code and reviewed operator paths use the existing private runtime role.
-- Browser clients still receive only same-origin, contact-free projections.
GRANT SELECT, INSERT, UPDATE ON TABLE agro_operating_groups TO agro_vc_runtime;
GRANT SELECT, INSERT, UPDATE ON TABLE agro_operating_group_memberships TO agro_vc_runtime;

COMMIT;
