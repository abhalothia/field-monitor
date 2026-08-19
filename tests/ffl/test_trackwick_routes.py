from __future__ import annotations

from fastapi.testclient import TestClient

from ffl.app import create_app
from ffl.persistence import repository


def test_trackwick_routes_are_manager_only_and_never_return_connection_details(tmp_path):
    app = create_app(str(tmp_path / "trackwick-routes.db"), manager_api_token="manager-secret")
    with TestClient(app) as client:
        manager = repository.create_person(app.state.conn, "Fortune COO", "operations_lead")
        app.state.manager_person_id = manager.id

        denied = client.get("/api/v1/trackwick/health")
        board_denied = client.get("/api/v1/trackwick/board")
        metrics_denied = client.get("/api/v1/trackwick/metrics")
        metrics = client.get("/api/v1/trackwick/metrics", headers={"X-FFL-Manager-Token": "manager-secret"})
        health = client.get("/api/v1/trackwick/health", headers={"X-FFL-Manager-Token": "manager-secret"})
        board = client.get("/api/v1/trackwick/board", headers={"X-FFL-Manager-Token": "manager-secret"})

    assert denied.status_code == 403
    assert board_denied.status_code == 403
    assert metrics_denied.status_code == 403
    assert metrics.status_code == 200
    assert health.status_code == 200
    assert board.status_code == 200
    assert health.json() == {"source_key": "trackwick-fortune-paddy", "state": "not_configured"}
    assert "api-key" not in repr(metrics.json()).lower()
    assert "customer" not in repr(health.json()).lower()
    assert board.json()["source"] == {"state": "not_configured", "last_synced_at": None}


def test_trackwick_refresh_without_server_configuration_is_safe(tmp_path):
    app = create_app(str(tmp_path / "trackwick-refresh.db"), manager_api_token="manager-secret")
    with TestClient(app) as client:
        manager = repository.create_person(app.state.conn, "Fortune COO", "operations_lead")
        app.state.manager_person_id = manager.id

        response = client.post("/api/v1/trackwick/refresh", headers={"X-FFL-Manager-Token": "manager-secret"})

    assert response.status_code == 200
    assert response.json() == {
        "source_key": "trackwick-fortune-paddy",
        "state": "unavailable",
        "valid_count": 0,
        "quarantined_count": 0,
    }


def test_trackwick_cron_refresh_requires_only_the_server_cron_secret(tmp_path, monkeypatch):
    monkeypatch.setenv("CRON_SECRET", "cron-secret")
    app = create_app(str(tmp_path / "trackwick-cron.db"))
    with TestClient(app) as client:
        manager = repository.create_person(app.state.conn, "Fortune COO", "operations_lead")
        app.state.manager_person_id = manager.id
        denied = client.post("/api/v1/trackwick/cron-refresh")
        allowed = client.post(
            "/api/v1/trackwick/cron-refresh",
            headers={"Authorization": "Bearer cron-secret"},
        )
        scheduled_get = client.get(
            "/api/v1/trackwick/cron-refresh",
            headers={"Authorization": "Bearer cron-secret"},
        )

    assert denied.status_code == 403
    assert allowed.status_code == 200
    assert allowed.json() == {
        "source_key": "trackwick-fortune-paddy",
        "state": "unavailable",
        "valid_count": 0,
        "quarantined_count": 0,
    }
    assert scheduled_get.status_code == 200
    assert scheduled_get.json() == allowed.json()


def test_command_centre_board_is_manager_only_and_literal_safe(tmp_path):
    app = create_app(str(tmp_path / "command-centre-board.db"), manager_api_token="manager-secret")
    with TestClient(app) as client:
        manager = repository.create_person(app.state.conn, "Fortune COO", "operations_lead")
        app.state.manager_person_id = manager.id
        source = repository.create_source_registry(
            app.state.conn, "trackwick-fortune-paddy", "TrackWick", "trackwick",
            "reported context", "partner", manager.id, ["farm_task_context"],
            "v1", "v1", {}, enabled=True,
        )
        now = "2026-08-03T10:00:00+05:30"
        app.state.conn.execute(
            """INSERT INTO trackwick_parties (
                id, source_id, party_kind, provider_identifier, display_name,
                source_fingerprint, mapping_version, data_quality_status,
                first_seen_at, last_seen_at, created_at
            ) VALUES ('route-farmer', ?, 'farmer', 'private-provider-farmer',
                      'Ramesh Kumar', ?, 'v1', 'valid', ?, ?, ?)""",
            (source.id, "a" * 64, now, now, now),
        )
        app.state.conn.execute(
            """INSERT INTO trackwick_tasks (
                id, source_id, provider_task_id, farmer_party_id, task_type, task_status,
                provider_created_at, source_fingerprint, mapping_version,
                data_quality_status, first_seen_at, last_seen_at, created_at
            ) VALUES ('route-task', ?, 'private-provider-task', 'route-farmer',
                      'RAW ACTION SENTINEL 4419', 'pending', ?, ?, 'v1', 'valid', ?, ?, ?)""",
            (source.id, now, "b" * 64, now, now, now),
        )
        app.state.conn.execute(
            """INSERT INTO trackwick_location_observations (
                id, source_id, party_id, task_id, provider_location_key,
                location_kind, location_confidence, latitude, longitude, observed_at,
                source_fingerprint, mapping_version, data_quality_status,
                first_seen_at, last_seen_at, created_at
            ) VALUES ('route-location', ?, 'route-farmer', 'route-task', 'private-location',
                      'visit_location', 'declared', 27.95, 78.27, ?, ?, 'v1', 'valid', ?, ?, ?)""",
            (source.id, now, "c" * 64, now, now, now),
        )
        app.state.conn.execute(
            """INSERT INTO trackwick_visits (
                task_id, source_id, observed_at, crop_stage, water_condition,
                crop_condition_score, kit_status, source_fingerprint, mapping_version,
                data_quality_status, first_seen_at, last_seen_at, created_at
            ) VALUES ('route-task', ?, ?, 'tillering', 'adequate', 7.5, 'taken',
                      ?, 'v1', 'valid', ?, ?, ?)""",
            (source.id, now, "d" * 64, now, now, now),
        )
        app.state.conn.commit()
        denied = client.get("/api/v1/trackwick/command-centre-board")
        allowed = client.get(
            "/api/v1/trackwick/command-centre-board",
            headers={"X-FFL-Manager-Token": "manager-secret"},
        )
        legacy_board = client.get(
            "/api/v1/trackwick/board",
            headers={"X-FFL-Manager-Token": "manager-secret"},
        )

    assert denied.status_code == 403
    assert allowed.status_code == 200
    assert legacy_board.status_code == 200
    serialized = repr([allowed.json(), legacy_board.json()]).lower()
    assert allowed.json()["inbox"][0]["label"] == "Field work"
    assert allowed.json()["map"] == {
        "points": [{
            "id": "task_id:route-task", "latitude": 27.95, "longitude": 78.27,
            "kind": "visit_location", "confidence": "declared", "observed_at": now,
            "label": "Field observation", "has_disease": False,
            "health": {"crop_condition_score": 7.5, "crop_stage": "tillering", "water_condition": "adequate", "kit_status": "taken"},
            "input_kinds": [], "input_approval": None, "related_farm": None,
            "subject": {"kind": "farmer", "id": "route-farmer", "name": "Ramesh Kumar", "place": None, "farmer_name": "Ramesh Kumar", "open_work": 1},
        }], "places": [], "total_points": 1, "truncated": False,
    }
    assert "task_type" not in allowed.json()["inbox"][0]
    assert "raw action sentinel 4419" not in serialized
    for forbidden in ("crm_status", "provider_tag", "registration_status", "pb1", "1718"):
        assert forbidden not in serialized


def test_po_rhythm_exposes_observed_cadence_and_queue_age_not_a_performance_score(tmp_path):
    app = create_app(str(tmp_path / "po-rhythm.db"), manager_api_token="manager-secret")
    with TestClient(app) as client:
        manager = repository.create_person(app.state.conn, "Fortune COO", "operations_lead")
        app.state.manager_person_id = manager.id
        source = repository.create_source_registry(
            app.state.conn, "trackwick-fortune-paddy", "TrackWick", "trackwick",
            "reported context", "partner", manager.id, ["farm_task_context"],
            "v1", "v1", {}, enabled=True,
        )
        stamp = "2026-08-09T10:00:00+05:30"
        for party_id, kind, name in (("po-1", "field_worker", "Asha PO"), ("farmer-1", "farmer", "Reported farmer")):
            app.state.conn.execute(
                """INSERT INTO trackwick_parties (
                    id, source_id, party_kind, provider_identifier, display_name,
                    source_fingerprint, mapping_version, data_quality_status,
                    first_seen_at, last_seen_at, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'v1', 'valid', ?, ?, ?)""",
                (party_id, source.id, kind, "private-" + party_id, name, "a" * 64, stamp, stamp, stamp),
            )
        for number, observed_at in ((1, "2026-08-08T11:00:00+05:30"), (2, "2026-08-09T11:00:00+05:30")):
            task_id = "visit-" + str(number)
            app.state.conn.execute(
                """INSERT INTO trackwick_tasks (
                    id, source_id, provider_task_id, farmer_party_id, field_worker_party_id,
                    task_type, task_status, provider_created_at, source_fingerprint,
                    mapping_version, data_quality_status, first_seen_at, last_seen_at, created_at
                ) VALUES (?, ?, ?, 'farmer-1', 'po-1', 'visit', 'completed', ?, ?, 'v1', 'valid', ?, ?, ?)""",
                (task_id, source.id, "private-" + task_id, observed_at, "b" * 64, stamp, stamp, stamp),
            )
            app.state.conn.execute(
                """INSERT INTO trackwick_visits (
                    task_id, source_id, observed_at, kit_status, source_fingerprint,
                    mapping_version, data_quality_status, first_seen_at, last_seen_at, created_at
                ) VALUES (?, ?, ?, 'taken', ?, 'v1', 'valid', ?, ?, ?)""",
                (task_id, source.id, observed_at, "c" * 64, stamp, stamp, stamp),
            )
        app.state.conn.execute(
            """INSERT INTO trackwick_worker_days (
                id, source_id, field_worker_party_id, observed_on, attendance_status,
                reported_start_time, reported_total_time, source_fingerprint,
                mapping_version, data_quality_status, first_seen_at, last_seen_at, created_at
            ) VALUES ('day-1', ?, 'po-1', '2026-08-09', 'present', '09:00', '06:00', ?, 'v1', 'valid', ?, ?, ?)""",
            (source.id, "d" * 64, stamp, stamp, stamp),
        )
        app.state.conn.execute(
            """INSERT INTO trackwick_tasks (
                id, source_id, provider_task_id, field_worker_party_id, task_type, task_status,
                provider_created_at, source_fingerprint, mapping_version, data_quality_status,
                first_seen_at, last_seen_at, created_at
            ) VALUES ('open-old', ?, 'private-open', 'po-1', 'follow_up', 'pending',
                      '2026-07-01T09:00:00+05:30', ?, 'v1', 'valid', ?, ?, ?)""",
            (source.id, "e" * 64, stamp, stamp, stamp),
        )
        app.state.conn.commit()
        denied = client.get("/api/v1/trackwick/po-rhythm")
        allowed = client.get("/api/v1/trackwick/po-rhythm", headers={"X-FFL-Manager-Token": "manager-secret"})

    assert denied.status_code == 403
    assert allowed.status_code == 200
    payload = allowed.json()
    assert payload["window"] == {"days": 21, "from": "2026-07-20", "through": "2026-08-09", "basis": "latest reported field day"}
    assert payload["workers"] == [{
        "id": "po-1", "name": "Asha PO", "reported_visits": 2, "days_with_visits": 2,
        "visits_per_active_day": 1.0, "reported_present_days": 1,
        "median_reported_field_minutes": 360, "field_span_days": 1,
        "median_reported_start_minutes": 540, "start_time_days": 1,
    }]
    assert payload["queue"] == {
        "open_count": 1,
        "aging": {"zero_to_seven_days": 0, "eight_to_thirty_days": 0, "over_thirty_days": 1, "unknown_opened_at": 0},
        "follow_up_dated_count": 0,
    }
    assert "performance score" in " ".join(payload["limitations"])
    assert "private-open" not in repr(payload)
