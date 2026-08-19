from ffl.persistence import repository
from ffl.services import agent_notifications
from ffl.services import agent_execution
from ffl.services import operating_groups
from fastapi.testclient import TestClient
from ffl.app import create_app
from datetime import datetime, timezone


def _seed_source(conn):
    owner = repository.create_person(conn, "Manager", "operations_lead")
    now = "2026-08-01T12:00:00+00:00"
    conn.execute("""INSERT INTO source_registry VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""", (
        "source-1", "trackwick-fortune-paddy", "Private field data", "partner", "farm context", "source", owner.id,
        None, None, "[]", None, None, "v1", "v1", "{}", 1, now,
    ))
    for party_id, name in (("farmer-visit", "Visited farmer"), ("farmer-new", "New farmer"), ("farmer-stale", "Stale farmer")):
        conn.execute("""INSERT INTO trackwick_parties (id, source_id, party_kind, provider_identifier,
            display_name, source_fingerprint, mapping_version, data_quality_status, first_seen_at, last_seen_at, created_at)
            VALUES (?, 'source-1', 'farmer', ?, ?, ?, 'v1', 'valid', ?, ?, ?)""",
            (party_id, party_id, name, "a" * 64, now, now, now))
    conn.execute("""INSERT INTO trackwick_tasks (id, source_id, provider_task_id, farmer_party_id, task_type, task_status,
        provider_created_at, provider_completed_at, source_fingerprint, mapping_version, data_quality_status, first_seen_at, last_seen_at, created_at)
        VALUES ('visit-task', 'source-1', 'visit-1', 'farmer-visit', 'Visit', 'completed', ?, ?, ?, 'v1', 'valid', ?, ?, ?)""",
        (now, now, "b" * 64, now, now, now))
    conn.execute("""INSERT INTO trackwick_visits (task_id, source_id, observed_at, kit_status, source_fingerprint,
        mapping_version, data_quality_status, first_seen_at, last_seen_at, created_at)
        VALUES ('visit-task', 'source-1', ?, 'unknown', ?, 'v1', 'valid', ?, ?, ?)""", (now, "c" * 64, now, now, now))
    conn.execute("""INSERT INTO trackwick_visit_findings (id, visit_task_id, source_id, finding_kind, reported_value,
        source_field, declared_severity, observed_at, source_fingerprint, mapping_version, data_quality_status, first_seen_at, last_seen_at, created_at)
        VALUES ('disease-1', 'visit-task', 'source-1', 'disease', 'blast', 'disease', 'high', ?, ?, 'v1', 'valid', ?, ?, ?)""",
        (now, "d" * 64, now, now, now))
    conn.execute("""INSERT INTO trackwick_tasks (id, source_id, provider_task_id, farmer_party_id, task_type, task_status,
        provider_created_at, provider_completed_at, source_fingerprint, mapping_version, data_quality_status, first_seen_at, last_seen_at, created_at)
        VALUES ('registration-task', 'source-1', 'registration-1', 'farmer-new', 'Registration', 'completed', ?, ?, ?, 'v1', 'valid', ?, ?, ?)""",
        (now, now, "e" * 64, now, now, now))
    conn.execute("""INSERT INTO trackwick_registrations (id, task_id, source_id, farmer_party_id, registration_status,
        source_fingerprint, mapping_version, data_quality_status, first_seen_at, last_seen_at, created_at)
        VALUES ('registration-1', 'registration-task', 'source-1', 'farmer-new', 'completed', ?, 'v1', 'valid', ?, ?, ?)""",
        ("f" * 64, now, now, now))
    conn.commit()
    return owner


def _active_portal_and_group(conn, owner):
    now = "2026-08-17T12:00:00+00:00"
    conn.execute(
        """INSERT INTO customer_portals
           (id, slug, display_name, hostname, status, created_at)
           VALUES ('fortune-portal', 'fortune', 'Fortune Rice',
                   'fortune.agroceo.com', 'active', ?)""",
        (now,),
    )
    conn.execute(
        """INSERT INTO portal_identities
           (id, person_id, phone_e164, auth_subject, identity_status,
            invited_at, verified_at, last_authenticated_at, created_at)
           VALUES ('identity-manager', ?, '+15550100001', 'auth-manager',
                   'active', ?, ?, ?, ?)""",
        (owner.id, now, now, now, now),
    )
    conn.execute(
        """INSERT INTO portal_memberships
           (id, portal_id, person_id, identity_id, portal_role,
            membership_status, invited_at, activated_at, created_at)
           VALUES ('membership-manager', 'fortune-portal', ?, 'identity-manager', 'admin',
                   'active', NULL, ?, ?)""",
        (owner.id, now, now),
    )
    conn.commit()
    group = operating_groups.create_group(
        conn, portal_id="fortune-portal", group_key="pilot-operations",
        name="Pilot operations", group_type="team",
        created_by_person_id=owner.id, now=now,
    )
    operating_groups.add_member(
        conn, group.id, owner.id, "admin", "manual", owner.id,
        starts_on="2026-08-17", now=now,
    )
    return group


def test_agents_are_typed_code_definitions_and_saved_text_never_becomes_live(ffl_db):
    owner = _seed_source(ffl_db)
    _active_portal_and_group(ffl_db, owner)
    checks = agent_notifications.default_agents(ffl_db)
    assert [item["name"] for item in checks] == [
        "No update in 7 days", "Urgent reported problems",
    ]
    assert checks[0]["count"] == 1
    assert checks[1]["count"] == 1
    assert checks[0]["status"] == checks[1]["status"] == "enabled"

    created = repository.create_agent_notification(
        ffl_db, owner.id, "Priority farmers", "Tell me when a farmer has repeated disease reports.",
    )
    changed = repository.update_agent_notification(ffl_db, created.id, enabled=False)
    assert changed.enabled is False
    board = agent_notifications.board(ffl_db)
    assert board["definition_source"] == "code"
    assert board["editable"] is False
    assert [item["id"] for item in board["agents"]] == [
        "weekly-farm-reflection", "farmer-no-update-7d", "disease-watch",
    ]
    weekly, no_update, disease = board["agents"]
    assert weekly["status"] == "disabled"
    assert weekly["groups"][0]["group_key"] == "pilot-operations"
    assert weekly["editable"] is False
    assert no_update["status"] == disease["status"] == "enabled"
    assert no_update["recipient_count"] == disease["recipient_count"] == 1
    assert no_update["recipient_roles"] == disease["recipient_roles"] == ["admin", "field_worker"]
    assert all(item["latest_run"] is None for item in board["agents"])
    planned = agent_execution.plan_agent_run(
        ffl_db, agent_key="farmer-no-update-7d", portal_id="fortune-portal",
        scheduled_for="2026-08-18T00:00:00+00:00",
        now="2026-08-18T00:00:00+00:00",
    )
    latest = agent_notifications.board(ffl_db)["agents"][1]["latest_run"]
    assert latest == {
        "id": planned.id, "scheduled_for": "2026-08-18T00:00:00+00:00",
        "status": "planned", "selected_count": 1, "handed_off_count": 0,
        "suppressed_count": 0, "completed_count": 0, "workflow_run_count": 0,
    }
    assert board["custom_agents"] == [{
        "id": created.id, "name": "Priority farmers",
        "instruction": "Tell me when a farmer has repeated disease reports.",
        "enabled": False, "status": "in_review", "updated_at": changed.updated_at,
    }]


def test_agent_routes_are_manager_only_and_read_only(tmp_path):
    app = create_app(str(tmp_path / "agents.db"), manager_api_token="manager-secret")
    with TestClient(app) as client:
        manager = repository.create_person(app.state.conn, "Manager", "operations_lead")
        app.state.manager_person_id = manager.id
        assert client.get("/api/v1/agents").status_code == 403
        blocked_post = client.post("/api/v1/agents", headers={"X-FFL-Manager-Token": "manager-secret"}, json={
            "instruction": "Tell me when disease reports repeat.",
        })
        blocked_patch = client.patch(
            "/api/v1/agents/farmer-no-update-7d",
            headers={"X-FFL-Manager-Token": "manager-secret"}, json={"enabled": False},
        )
        board = client.get("/api/v1/agents", headers={"X-FFL-Manager-Token": "manager-secret"})

    assert blocked_post.status_code == 405
    assert blocked_patch.status_code in {404, 405}
    assert board.json()["definition_source"] == "code"
    assert board.json()["editable"] is False
    assert all(agent["definition_source"] == "code" for agent in board.json()["agents"])


def test_agent_activity_accepts_postgres_timestamp_values():
    value = datetime(2026, 8, 1, tzinfo=timezone.utc)
    assert agent_notifications._parse_time(value) == value
