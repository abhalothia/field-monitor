from __future__ import annotations

from fastapi.testclient import TestClient

from ffl.app import create_app
from ffl.persistence import repository
from ffl.services import farmer_coverage


NOW = "2026-08-09T18:00:00+05:30"


def _seed_coverage(conn, manager):
    source = repository.create_source_registry(
        conn, "trackwick-fortune-paddy", "TrackWick", "trackwick", "reported context", "partner",
        manager.id, ["farm_task_context"], "v1", "v1", {}, enabled=True,
    )
    stamp = "2026-08-09T10:00:00+05:30"
    for party_id, code, name in (("farmer-1", "FC-100", "Linked recent"), ("farmer-3", "FC-300", "Linked never")):
        conn.execute(
            """INSERT INTO trackwick_parties (
                id, source_id, party_kind, provider_identifier, display_name,
                source_fingerprint, mapping_version, data_quality_status,
                first_seen_at, last_seen_at, created_at
            ) VALUES (?, ?, 'farmer', ?, ?, ?, 'v1', 'valid', ?, ?, ?)""",
            (party_id, source.id, code, name, "a" * 64, stamp, stamp, stamp),
        )
    records = []
    for task_id, code in (("task-1", "FC-100"), ("task-2", "FC-200"), ("task-3", "FC-300")):
        records.append(("farmer_tasks", "task:" + task_id, stamp, "fortune-paddy", {
            "task_id": task_id, "farmer_code": code, "kit_status": "taken", "task_status": "active",
        }))
    records.extend([
        ("visits", "visit:one", stamp, "fortune-paddy", {
            "visit_id": "visit-one", "task_id": "task-1", "performed_at": "2026-08-08T09:00:00+05:30", "visit_status": "completed",
        }),
        ("visits", "visit:two", stamp, "fortune-paddy", {
            "visit_id": "visit-two", "task_id": "task-2", "performed_at": "2026-07-01T09:00:00+05:30", "visit_status": "completed",
        }),
    ])
    repository.create_trackolap_records(conn, source.id, None, None, records, status="published")
    return source


def test_farmer_coverage_only_lists_exact_private_source_links(ffl_db, owner):
    _seed_coverage(ffl_db, owner)

    coverage = farmer_coverage.farmer_coverage_for_source(ffl_db, as_of=NOW)

    assert coverage["summary"] == {
        "eligible_farmers": 3,
        "recently_visited": 1,
        "overdue_after_visit": 1,
        "never_visited": 1,
        "linked_farmer_count": 2,
        "unmatched_eligible_count": 1,
    }
    assert coverage["items"] == [
        {"id": "farmer-3", "name": "Linked never", "coverage_state": "never_visited", "last_valid_visit_at": None},
        {"id": "farmer-1", "name": "Linked recent", "coverage_state": "recently_visited", "last_valid_visit_at": "2026-08-08T03:30:00+00:00"},
    ]
    rendered = repr(coverage)
    assert "FC-100" not in rendered
    assert "FC-200" not in rendered
    assert "FC-300" not in rendered


def test_farmer_coverage_route_requires_manager_access_and_redacts_source_codes(tmp_path):
    app = create_app(str(tmp_path / "farmer-coverage.db"), manager_api_token="manager-secret")
    with TestClient(app) as client:
        manager = repository.create_person(app.state.conn, "Fortune COO", "operations_lead")
        app.state.manager_person_id = manager.id
        _seed_coverage(app.state.conn, manager)
        denied = client.get("/api/v1/trackwick/farmer-coverage")
        allowed = client.get("/api/v1/trackwick/farmer-coverage", params={"as_of": NOW}, headers={"X-FFL-Manager-Token": "manager-secret"})

    assert denied.status_code == 403
    assert allowed.status_code == 200
    assert allowed.json()["summary"]["linked_farmer_count"] == 2
    assert "FC-100" not in repr(allowed.json())
