"""Owner/admin browser questions stay typed, audited, and read-only."""

import json

from fastapi.testclient import TestClient

from ffl.app import create_app
from ffl.persistence import repository
from ffl.seed import seed_pilot


def _active_membership(
    conn, *, portal_id: str, person_id: str, phone_e164: str, role: str, now: str,
) -> None:
    identity_id = "identity-" + person_id
    conn.execute(
        """INSERT INTO portal_identities
           (id, person_id, phone_e164, auth_subject, identity_status, invited_at,
            verified_at, last_authenticated_at, created_at)
           VALUES (?, ?, ?, ?, 'active', ?, ?, NULL, ?)""",
        (identity_id, person_id, phone_e164, "auth-" + person_id, now, now, now),
    )
    conn.execute(
        """INSERT INTO portal_memberships
           (id, portal_id, person_id, identity_id, portal_role, membership_status,
            invited_at, activated_at, created_at)
           VALUES (?, ?, ?, ?, ?, 'active', ?, ?, ?)""",
        ("membership-" + person_id, portal_id, person_id, identity_id, role, now, now, now),
    )
    conn.commit()


def test_aakash_owner_and_daksh_admin_can_ask_the_same_grounded_questions(tmp_path):
    app = create_app(str(tmp_path / "admin-questions.db"), manager_api_token="manager-secret")
    headers = {"X-FFL-Manager-Token": "manager-secret"}
    with TestClient(app) as client:
        seed = seed_pilot(app.state.conn)
        aakash = repository.create_person(app.state.conn, "Aakash Bhalothia", "farm_manager")
        daksh = repository.create_person(app.state.conn, "Daksh Bhatia", "farm_manager")
        now = "2026-08-11T12:00:00+00:00"
        app.state.conn.execute(
            "INSERT INTO customer_portals VALUES (?, ?, ?, ?, 'active', ?)",
            ("fortune-portal", "fortune", "Fortune Farms", "fortune.example.test", now),
        )
        _active_membership(
            app.state.conn, portal_id="fortune-portal", person_id=aakash.id,
            phone_e164="+15550101001", role="owner", now=now,
        )
        _active_membership(
            app.state.conn, portal_id="fortune-portal", person_id=daksh.id,
            phone_e164="+15550101002", role="admin", now=now,
        )

        for person, expected_role in ((aakash, "owner"), (daksh, "admin")):
            app.state.manager_person_id = person.id
            response = client.post(
                "/api/v1/admin/questions", headers=headers,
                json={"question": "Which farmers need a visit?"},
            )
            assert response.status_code == 200
            answer = response.json()
            assert answer["intent"] == "visit.coverage.read"
            assert answer["write_capability"] is False
            assert answer["source"]
            assert "reported" in answer["answer"].casefold()
            assert answer["links"] == [{"label": "Open farmer follow-up", "href": "/actions"}]
            membership = app.state.conn.execute(
                "SELECT portal_role FROM portal_memberships WHERE person_id = ?", (person.id,),
            ).fetchone()
            assert membership["portal_role"] == expected_role

        stored = [dict(row) for row in app.state.conn.execute(
            "SELECT * FROM manager_question_events ORDER BY created_at, id",
        ).fetchall()]
        assert len(stored) == 2
        assert app.state.conn.execute("SELECT COUNT(*) FROM field_signals").fetchone()[0] == 0
        rendered = json.dumps(stored, sort_keys=True)
        assert "Which farmers need a visit?" not in rendered
        assert all(len(row["input_fingerprint"]) == 64 for row in stored)

        app.state.manager_person_id = daksh.id
        recent = client.get("/api/v1/admin/questions/recent", headers=headers)
        assert recent.status_code == 200
        assert len(recent.json()["items"]) == 1
        assert recent.json()["items"][0]["intent"] == "visit.coverage.read"
        assert seed["manager_id"] not in rendered


def test_browser_questions_require_both_manager_auth_and_active_portal_membership(tmp_path):
    app = create_app(str(tmp_path / "admin-question-denied.db"), manager_api_token="manager-secret")
    with TestClient(app) as client:
        seed = seed_pilot(app.state.conn)
        app.state.manager_person_id = seed["manager_id"]
        now = "2026-08-11T12:00:00+00:00"
        app.state.conn.execute(
            "INSERT INTO customer_portals VALUES (?, ?, ?, ?, 'active', ?)",
            ("fortune-portal", "fortune", "Fortune Farms", "fortune.example.test", now),
        )
        app.state.conn.execute(
            """INSERT INTO portal_identities
               (id, person_id, phone_e164, auth_subject, identity_status, invited_at,
                verified_at, last_authenticated_at, created_at)
               VALUES ('invited-identity', ?, '+15550100001', NULL, 'invited', ?, NULL, NULL, ?)""",
            (seed["manager_id"], now, now),
        )
        app.state.conn.execute(
            """INSERT INTO portal_memberships
               (id, portal_id, person_id, identity_id, portal_role, membership_status,
                invited_at, activated_at, created_at)
               VALUES ('invited-manager', 'fortune-portal', ?, 'invited-identity', 'owner', 'invited', ?, NULL, ?)""",
            (seed["manager_id"], now, now),
        )
        app.state.conn.commit()

        assert client.post(
            "/api/v1/admin/questions", json={"question": "What needs attention?"},
        ).status_code == 403
        denied = client.post(
            "/api/v1/admin/questions",
            headers={"X-FFL-Manager-Token": "manager-secret"},
            json={"question": "What needs attention?"},
        )
        assert denied.status_code == 403
        assert app.state.conn.execute(
            "SELECT COUNT(*) AS count FROM manager_question_events",
        ).fetchone()["count"] == 0
