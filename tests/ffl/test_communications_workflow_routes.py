"""Manager API coverage for the bounded weekly WhatsApp campaign controls."""

from dataclasses import replace
from datetime import datetime, timezone
import json

from fastapi.testclient import TestClient

from ffl.app import create_app
from ffl.communications import persistence
from ffl.communications.campaigns import (
    process_due_workflow_steps,
    schedule_due_weekly_workflows,
)
from ffl.communications.fake import FakeLoopMessageProvider
from ffl.communications.outbox import dispatch_due_workflows
from ffl.persistence import repository
from ffl.seed import seed_pilot
from ffl.services import agent_execution, operating_groups


def test_manager_can_publish_observe_resolve_and_pause_weekly_workflow(tmp_path, monkeypatch):
    provider = FakeLoopMessageProvider()
    app = create_app(
        str(tmp_path / "weekly-workflow-route.db"),
        communication_provider=provider,
        manager_api_token="manager-secret",
        communication_receipt_key="receipt-secret",
    )
    headers = {"X-FFL-Manager-Token": "manager-secret"}
    with TestClient(app) as client:
        seed = seed_pilot(app.state.conn)
        app.state.manager_person_id = seed["manager_id"]
        now = "2026-08-07T12:00:00+00:00"
        farmer = repository.create_person(app.state.conn, "Route Farmer", "grower")
        app.state.conn.execute(
            "INSERT INTO customer_portals VALUES (?, ?, ?, ?, 'active', ?)",
            ("route-portal", "route-portal", "Route Portal", "route.example.test", now),
        )
        for person_id, identity_id, phone, role in (
            (seed["manager_id"], "route-manager-identity", "+919811111111", "admin"),
            (farmer.id, "route-farmer-identity", "+919822222222", "farmer"),
        ):
            app.state.conn.execute(
                """INSERT INTO portal_identities
                   (id, person_id, phone_e164, auth_subject, identity_status, invited_at,
                    verified_at, last_authenticated_at, created_at)
                   VALUES (?, ?, ?, ?, 'active', ?, ?, NULL, ?)""",
                (identity_id, person_id, phone, identity_id, now, now, now),
            )
            app.state.conn.execute(
                """INSERT INTO portal_memberships
                   (id, portal_id, person_id, identity_id, portal_role, membership_status,
                    invited_at, activated_at, created_at)
                   VALUES (?, 'route-portal', ?, ?, ?, 'active', ?, ?, ?)""",
                (identity_id + "-membership", person_id, identity_id, role, now, now, now),
            )
        repository.create_person_operating_relationship(
            app.state.conn, farmer.id, "crop_allocation", seed["allocation_id"], "grower",
            "2026-06-01", provenance="reviewed route farmer coverage",
        )
        app.state.conn.commit()
        profile = persistence.create_communication_profile(
            app.state.conn, "route-portal", farmer.id, "hi-IN", "Asia/Kolkata",
        )
        endpoint = persistence.verify_endpoint(
            app.state.conn, profile["id"], "loopmessage", "+919833333333",
            "reviewed route roster", seed["manager_id"],
        )
        persistence.set_scoped_consent(
            app.state.conn, profile["id"], endpoint["id"], "weekly_farmer_checkin",
            "crop_allocation", seed["allocation_id"], True,
            "signed weekly route consent", seed["manager_id"],
        )
        template = persistence.create_template(
            app.state.conn, "route-weekly", 1, "hi-IN", "weekly_farmer_checkin",
            "Weekly farm check-in", seed["manager_id"],
            provider_template_id="route-weekly-v1", provider_approval_state="approved",
        )
        template = persistence.publish_template(
            app.state.conn, template["id"], seed["manager_id"],
        )
        weekly = replace(
            agent_execution.get_agent_definition("weekly-farm-reflection"),
            enabled=True, group_keys=("route-pilot",),
        )
        monkeypatch.setattr(
            agent_execution, "get_agent_definition", lambda _key: weekly,
        )
        group = operating_groups.create_group(
            app.state.conn, portal_id="route-portal", group_key="route-pilot",
            name="Route pilot", group_type="farmer_cohort",
            created_by_person_id=seed["manager_id"], now=now,
        )
        operating_groups.add_member(
            app.state.conn, group.id, farmer.id, "farmer", "manual",
            seed["manager_id"], starts_on="2026-08-07", now=now,
        )

        created = client.post(
            "/api/v1/communications/workflows/weekly",
            headers=headers,
            json={
                "portal_id": "route-portal", "template_id": template["id"], "day_of_week": 0,
            },
        )
        assert created.status_code == 201
        version_id = created.json()["id"]
        assert created.json()["trigger"]["follow_up_hours"] == [24, 48]
        duplicate = client.post(
            "/api/v1/communications/workflows/weekly",
            headers=headers,
            json={
                "portal_id": "route-portal", "template_id": template["id"], "day_of_week": 0,
            },
        )
        assert duplicate.status_code == 422
        assert "already published" in duplicate.json()["detail"]

        scheduled = schedule_due_weekly_workflows(
            app.state.conn, "2026-08-10T04:00:00+00:00",
        )
        assert len(scheduled) == 1
        dispatch_due_workflows(
            app.state.conn, provider, "2026-08-10T04:00:00+00:00",
            clock=lambda: datetime(2026, 8, 10, 4, tzinfo=timezone.utc),
        )
        process_due_workflow_steps(
            app.state.conn, provider, "2026-08-13T04:00:00+00:00",
            clock=lambda: datetime(2026, 8, 13, 4, tzinfo=timezone.utc),
        )

        overview = client.get(
            "/api/v1/communications/workflow-runs?portal_id=route-portal", headers=headers,
        )
        assert overview.status_code == 200
        assert len(overview.json()["runs"]) == 1
        escalation = next(
            step for step in overview.json()["runs"][0]["steps"] if step["kind"] == "escalation"
        )
        assert escalation["status"] == "open"
        rendered = json.dumps(overview.json(), sort_keys=True)
        assert "+919833333333" not in rendered
        assert "address" not in rendered

        control = client.get(
            "/api/v1/communications/control?portal_id=route-portal", headers=headers,
        )
        assert control.status_code == 200
        assert control.json()["portal"] == {"id": "route-portal", "name": "Route Portal"}
        assert control.json()["workflows"][0]["id"] == version_id
        assert control.json()["workflows"][0]["open_escalation_count"] == 1
        assert len(control.json()["runs"]) == 1
        assert control.json()["reflection_queue"] == []
        assert "+919833333333" not in json.dumps(control.json(), sort_keys=True)

        resolved = client.post(
            "/api/v1/communications/workflow-escalations/{}/resolve".format(escalation["id"]),
            headers=headers,
            json={"resolution_note": "Farmer reached by field lead."},
        )
        assert resolved.status_code == 200
        assert resolved.json()["status"] == "resolved"
        assert resolved.json()["resolved_by_person_id"] == seed["manager_id"]

        paused = client.post(
            "/api/v1/communications/workflows/{}/pause".format(version_id), headers=headers,
        )
        assert paused.status_code == 200
        assert paused.json()["status"] == "paused"


def test_weekly_workflow_controls_are_manager_only(tmp_path):
    app = create_app(
        str(tmp_path / "weekly-workflow-denied.db"),
        communication_provider=FakeLoopMessageProvider(),
        manager_api_token="manager-secret",
        communication_receipt_key="receipt-secret",
    )
    with TestClient(app) as client:
        seed = seed_pilot(app.state.conn)
        app.state.manager_person_id = seed["manager_id"]

        assert client.get("/api/v1/communications/workflow-runs").status_code == 403
        assert client.get("/api/v1/communications/control").status_code == 403
        assert client.post(
            "/api/v1/communications/workflows/weekly",
            json={"portal_id": "anything", "template_id": "anything", "day_of_week": 0},
        ).status_code == 403
