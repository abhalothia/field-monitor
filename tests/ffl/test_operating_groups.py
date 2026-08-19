from pathlib import Path
import sqlite3

import pytest

from ffl.persistence import repository
from ffl.services import operating_groups


ROOT = Path(__file__).resolve().parents[2]
MIGRATION = ROOT / "db" / "postgres" / "0036_agro_operating_groups.sql"
RUN_MIGRATION = ROOT / "db" / "postgres" / "0040_agro_operating_agent_runs.sql"
NOW = "2026-08-17T12:00:00+00:00"


def _portal(conn, people):
    conn.execute(
        """INSERT INTO customer_portals
           (id, slug, display_name, hostname, status, created_at)
           VALUES ('fortune-portal', 'fortune', 'Fortune Rice',
                   'fortune.agroceo.com', 'active', ?)""",
        (NOW,),
    )
    for person, role in people:
        identity_id = "identity-" + person.id
        conn.execute(
            """INSERT INTO portal_identities
               (id, person_id, phone_e164, auth_subject, identity_status,
                invited_at, verified_at, last_authenticated_at, created_at)
               VALUES (?, ?, ?, ?, 'active', ?, ?, ?, ?)""",
            (
                identity_id, person.id,
                "+1555" + str(len(identity_id)).zfill(7) + str(len(role)),
                "auth-" + person.id, NOW, NOW, NOW, NOW,
            ),
        )
        conn.execute(
            """INSERT INTO portal_memberships
               (id, portal_id, person_id, identity_id, portal_role,
                membership_status, invited_at, activated_at, created_at)
               VALUES (?, 'fortune-portal', ?, ?, ?, 'active', NULL, ?, ?)""",
            ("membership-" + person.id, person.id, identity_id, role, NOW, NOW),
        )
    conn.commit()


def test_private_group_migration_is_small_and_not_data_api_exposed():
    sql = MIGRATION.read_text(encoding="utf-8")

    assert "CREATE TABLE IF NOT EXISTS agro_operating_groups" in sql
    assert "CREATE TABLE IF NOT EXISTS agro_operating_group_memberships" in sql
    assert "UNIQUE (portal_id, group_key)" in sql
    assert "WHERE status = 'active'" in sql
    assert "REVOKE ALL ON TABLE agro_operating_groups FROM PUBLIC, anon, authenticated" in sql
    assert "REVOKE ALL ON TABLE agro_operating_group_memberships FROM PUBLIC, anon, authenticated" in sql


def test_agent_run_migration_is_phone_free_private_and_links_existing_workflows():
    sql = RUN_MIGRATION.read_text(encoding="utf-8")

    assert "CREATE TABLE IF NOT EXISTS agro_operating_agent_runs" in sql
    assert "CREATE TABLE IF NOT EXISTS agro_operating_agent_run_recipients" in sql
    assert "CREATE TABLE IF NOT EXISTS agro_operating_agent_workflow_links" in sql
    assert "REFERENCES agro_communication_workflow_runs(id)" in sql
    assert "phone" not in "\n".join(
        line for line in sql.splitlines() if not line.lstrip().startswith("--")
    ).lower()
    assert "REVOKE ALL ON TABLE agro_operating_agent_runs FROM PUBLIC, anon, authenticated" in sql
    assert "GRANT UPDATE (status, updated_at) ON TABLE agro_operating_agent_runs" in sql


def test_people_can_belong_to_multiple_groups_and_audience_deduplicates(ffl_db):
    admin = repository.create_person(ffl_db, "Admin", "operations_lead")
    worker = repository.create_person(ffl_db, "Worker", "field_operator")
    farmer = repository.create_person(ffl_db, "Farmer", "grower")
    _portal(ffl_db, ((admin, "admin"), (worker, "field_worker"), (farmer, "farmer")))

    meerut = operating_groups.create_group(
        ffl_db, portal_id="fortune-portal", group_key="meerut",
        name="Meerut", group_type="district", created_by_person_id=admin.id,
        district_context_key="up:meerut", now=NOW,
    )
    basmati = operating_groups.create_group(
        ffl_db, portal_id="fortune-portal", group_key="basmati-kharif",
        name="Basmati Kharif", group_type="farmer_cohort",
        created_by_person_id=admin.id, now=NOW,
    )
    operating_groups.add_member(
        ffl_db, meerut.id, worker.id, "field_worker", "manual", admin.id,
        starts_on="2026-08-17", now=NOW,
    )
    operating_groups.add_member(
        ffl_db, meerut.id, farmer.id, "farmer", "manual", admin.id,
        starts_on="2026-08-17", now=NOW,
    )
    operating_groups.add_member(
        ffl_db, basmati.id, farmer.id, "farmer", "manual", admin.id,
        starts_on="2026-08-17", now=NOW,
    )

    assert [group.group_key for group in operating_groups.groups_for_person(ffl_db, farmer.id)] == [
        "basmati-kharif", "meerut",
    ]
    audience = operating_groups.resolve_audience(
        ffl_db, portal_id="fortune-portal", group_keys=("meerut", "basmati-kharif"),
        recipient_roles=("farmer",),
    )
    assert audience.person_ids == (farmer.id,)
    assert [group["group_key"] for group in audience.groups] == ["basmati-kharif", "meerut"]
    assert audience.membership_reasons[farmer.id] == ("basmati-kharif", "meerut")


@pytest.mark.parametrize("authority_state", ("future", "ended"))
def test_noncurrent_group_membership_is_not_an_audience_authority(ffl_db, authority_state):
    admin = repository.create_person(ffl_db, "Admin", "operations_lead")
    farmer = repository.create_person(ffl_db, "Farmer", "grower")
    _portal(ffl_db, ((admin, "admin"), (farmer, "farmer")))
    group = operating_groups.create_group(
        ffl_db, portal_id="fortune-portal", group_key="pilot-farmers",
        name="Pilot farmers", group_type="farmer_cohort",
        created_by_person_id=admin.id, now=NOW,
    )
    operating_groups.add_member(
        ffl_db, group.id, farmer.id, "farmer", "manual", admin.id,
        starts_on="2026-08-20" if authority_state == "future" else "2026-08-17",
        now=NOW,
    )
    membership = ffl_db.execute(
        "SELECT id FROM operating_group_memberships WHERE group_id = ?", (group.id,),
    ).fetchone()
    if authority_state == "ended":
        operating_groups.end_member(
            ffl_db, membership["id"], admin.id,
            ends_on="2026-08-18", now=NOW,
        )

    assert operating_groups.resolve_audience(
        ffl_db, portal_id="fortune-portal", group_keys=("pilot-farmers",),
        recipient_roles=("farmer",), as_of="2026-08-19",
    ).person_ids == ()
    assert operating_groups.groups_for_person(
        ffl_db, farmer.id, as_of="2026-08-19",
    ) == ()
    if authority_state == "future":
        assert operating_groups.resolve_audience(
            ffl_db, portal_id="fortune-portal", group_keys=("pilot-farmers",),
            recipient_roles=("farmer",), as_of="2026-08-20",
        ).person_ids == (farmer.id,)


def test_sqlite_group_and_agent_snapshots_match_postgres_shape_constraints(ffl_db):
    admin = repository.create_person(ffl_db, "Admin", "operations_lead")
    farmer = repository.create_person(ffl_db, "Farmer", "grower")
    _portal(ffl_db, ((admin, "admin"), (farmer, "farmer")))
    timestamp = NOW

    def insert_group(identifier, key, name):
        ffl_db.execute(
            """INSERT INTO operating_groups
               (id, portal_id, group_key, name, group_type, district_context_key,
                status, created_by_person_id, created_at, updated_at)
               VALUES (?, 'fortune-portal', ?, ?, 'farmer_cohort', NULL,
                       'active', ?, ?, ?)""",
            (identifier, key, name, admin.id, timestamp, timestamp),
        )

    with pytest.raises(sqlite3.IntegrityError):
        insert_group("bad-uppercase", "Pilot", "Pilot farmers")
    with pytest.raises(sqlite3.IntegrityError):
        insert_group("bad-character", "pilot_farmers", "Pilot farmers")
    with pytest.raises(sqlite3.IntegrityError):
        insert_group("bad-name", "pilot-farmers", "   ")
    insert_group("good-group", "pilot-farmers", "Pilot farmers")

    def insert_run(identifier, key, definition):
        ffl_db.execute(
            """INSERT INTO operating_agent_runs
               (id, portal_id, agent_key, agent_version, definition_json,
                scheduled_for, status, created_at, updated_at)
               VALUES (?, 'fortune-portal', ?, 1, ?, ?, 'planned', ?, ?)""",
            (identifier, key, definition, timestamp, timestamp, timestamp),
        )

    with pytest.raises(sqlite3.IntegrityError):
        insert_run("bad-run-key", "Weekly_Reflection", "{}")
    with pytest.raises(sqlite3.IntegrityError):
        insert_run("bad-run-definition", "weekly-reflection", "[]")
    insert_run("good-run", "weekly-reflection", "{}")
    for identifier, reasons in (("bad-reasons-object", "{}"), ("bad-reasons-empty", "[]")):
        with pytest.raises(sqlite3.IntegrityError):
            ffl_db.execute(
                """INSERT INTO operating_agent_run_recipients
                   (id, run_id, person_id, recipient_role, group_reasons_json,
                    status, suppression_reason, created_at, updated_at)
                   VALUES (?, 'good-run', ?, 'farmer', ?, 'selected', NULL, ?, ?)""",
                (identifier, farmer.id, reasons, timestamp, timestamp),
            )


def test_group_member_kind_cannot_elevate_portal_authority(ffl_db):
    admin = repository.create_person(ffl_db, "Admin", "operations_lead")
    farmer = repository.create_person(ffl_db, "Farmer", "grower")
    _portal(ffl_db, ((admin, "admin"), (farmer, "farmer")))
    group = operating_groups.create_group(
        ffl_db, portal_id="fortune-portal", group_key="pilot-farmers",
        name="Pilot farmers", group_type="farmer_cohort",
        created_by_person_id=admin.id, now=NOW,
    )

    with pytest.raises(ValueError, match="portal role"):
        operating_groups.add_member(
            ffl_db, group.id, farmer.id, "admin", "manual", admin.id,
            starts_on="2026-08-17", now=NOW,
        )


def test_district_reconciliation_uses_reviewed_scope_and_stable_key(ffl_db):
    admin = repository.create_person(ffl_db, "Admin", "operations_lead")
    worker = repository.create_person(ffl_db, "Worker", "field_operator")
    _portal(ffl_db, ((admin, "admin"), (worker, "field_worker")))
    unit = repository.create_operating_unit(ffl_db, "Meerut farm")
    ffl_db.execute(
        """INSERT INTO operating_unit_locations
           (id, operating_unit_id, country_code, state_name, district_name,
            district_context_key, subdistrict_name, village_name, pincode,
            verification_method, verified_by_person_id, verified_at, status,
            supersedes_location_id, created_at)
           VALUES ('location-meerut', ?, 'IN', 'Uttar Pradesh', 'Meerut',
                   'up:meerut', NULL, NULL, NULL, 'field_verified', ?, ?,
                   'active', NULL, ?)""",
        (unit.id, admin.id, NOW, NOW),
    )
    repository.create_person_operating_relationship(
        ffl_db, worker.id, "operating_unit", unit.id, "field_operator",
        "2026-08-01", reviewed_by_person_id=admin.id,
    )
    group = operating_groups.create_group(
        ffl_db, portal_id="fortune-portal", group_key="meerut",
        name="Meerut", group_type="district", created_by_person_id=admin.id,
        district_context_key="up:meerut", now=NOW,
    )

    result = operating_groups.reconcile_district_group(
        ffl_db, group.id, reviewed_by_person_id=admin.id,
        as_of="2026-08-17", now=NOW,
    )

    assert result == {"added": 1, "ended": 0, "active": 1}
    assert operating_groups.resolve_audience(
        ffl_db, portal_id="fortune-portal", group_keys=("meerut",),
        recipient_roles=("field_worker",),
    ).person_ids == (worker.id,)


def test_district_reconciliation_preserves_manual_membership(ffl_db):
    admin = repository.create_person(ffl_db, "Admin", "operations_lead")
    worker = repository.create_person(ffl_db, "Worker", "field_operator")
    _portal(ffl_db, ((admin, "admin"), (worker, "field_worker")))
    unit = repository.create_operating_unit(ffl_db, "Meerut farm")
    ffl_db.execute(
        """INSERT INTO operating_unit_locations
           (id, operating_unit_id, country_code, state_name, district_name,
            district_context_key, subdistrict_name, village_name, pincode,
            verification_method, verified_by_person_id, verified_at, status,
            supersedes_location_id, created_at)
           VALUES ('location-manual', ?, 'IN', 'Uttar Pradesh', 'Meerut',
                   'up:meerut', NULL, NULL, NULL, 'field_verified', ?, ?,
                   'active', NULL, ?)""",
        (unit.id, admin.id, NOW, NOW),
    )
    repository.create_person_operating_relationship(
        ffl_db, worker.id, "operating_unit", unit.id, "field_operator",
        "2026-08-01", reviewed_by_person_id=admin.id,
    )
    group = operating_groups.create_group(
        ffl_db, portal_id="fortune-portal", group_key="meerut",
        name="Meerut", group_type="district", created_by_person_id=admin.id,
        district_context_key="up:meerut", now=NOW,
    )
    membership = operating_groups.add_member(
        ffl_db, group.id, worker.id, "field_worker", "manual", admin.id,
        starts_on="2026-08-17", now=NOW,
    )

    result = operating_groups.reconcile_district_group(
        ffl_db, group.id, reviewed_by_person_id=admin.id,
        as_of="2026-08-17", now=NOW,
    )

    assert result == {"added": 0, "ended": 0, "active": 1}
    active = ffl_db.execute(
        """SELECT id, membership_source FROM operating_group_memberships
           WHERE group_id = ? AND status = 'active'""",
        (group.id,),
    ).fetchall()
    assert [(row["id"], row["membership_source"]) for row in active] == [
        (membership.id, "manual"),
    ]
