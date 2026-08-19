from pathlib import Path

from fastapi.testclient import TestClient

from ffl.api import communications_cron_routes
from ffl.app import create_app
from ffl.communications import persistence
from ffl.communications.loopmessage import LoopMessageProvider
from ffl.persistence.database import open_connection
from ffl.persistence.schema import create_schema


def _enable_vercel_cron(monkeypatch) -> None:
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setenv("CRON_SECRET", "test-cron-secret")
    monkeypatch.setenv("FFL_VERCEL_COMMUNICATIONS_WORKER_ENABLED", "true")


def test_communications_cron_requires_vercel_secret_and_explicit_enablement(tmp_path, monkeypatch):
    monkeypatch.setenv("CRON_SECRET", "test-cron-secret")
    app = create_app(str(tmp_path / "api.db"), launch_password="pilot-password")
    with TestClient(app) as client:
        unauthenticated = client.get("/api/v1/communications/cron")
        authenticated_but_disabled = client.get(
            "/api/v1/communications/cron",
            headers={"Authorization": "Bearer test-cron-secret"},
        )

    assert unauthenticated.status_code == 403
    assert authenticated_but_disabled.status_code == 503


def test_communications_cron_requires_a_dedicated_database_role(tmp_path, monkeypatch):
    _enable_vercel_cron(monkeypatch)
    app = create_app(str(tmp_path / "api.db"))
    with TestClient(app) as client:
        response = client.get(
            "/api/v1/communications/cron",
            headers={"Authorization": "Bearer test-cron-secret"},
        )

    assert response.status_code == 503


def test_communications_cron_runs_one_content_free_cycle_on_dedicated_database(tmp_path, monkeypatch):
    _enable_vercel_cron(monkeypatch)
    communications_database = tmp_path / "communications.db"
    observed = {}

    def fake_run_once(connection, provider, receipt_key, alert_sender):
        del provider, alert_sender
        observed["database"] = Path(connection.execute("PRAGMA database_list").fetchone()[2])
        observed["receipt_key"] = receipt_key
        return {"receipts_processed": 1, "admin_query_replies_sent": 0}

    monkeypatch.setattr(communications_cron_routes, "run_once", fake_run_once)
    monkeypatch.setattr(communications_cron_routes, "configured_alert_sender", lambda: None)
    app = create_app(
        str(tmp_path / "api.db"),
        communication_database_url="sqlite:////" + str(communications_database).lstrip("/"),
        communication_receipt_key="test-receipt-key",
        launch_password="pilot-password",
    )
    with TestClient(app) as client:
        response = client.get(
            "/api/v1/communications/cron",
            headers={"Authorization": "Bearer test-cron-secret"},
        )

    assert response.status_code == 200
    assert response.json() == {
        "status": "processed",
        "receipts_processed": 1,
        "admin_query_replies_sent": 0,
    }
    assert observed == {
        "database": communications_database,
        "receipt_key": "test-receipt-key",
    }


def test_direct_webhook_uses_the_dedicated_communications_database(tmp_path):
    communications_database = tmp_path / "communications.db"
    provider = LoopMessageProvider(
        organization_api_key="organization-key",
        webhook_authorization="webhook-secret",
        sender_id="fortune-whatsapp-sender",
        whatsapp_channel_enabled=True,
        whatsapp_capability_proof="sandbox-verified",
        whatsapp_capability_proof_ref="reviewed-sandbox-proof",
    )
    app = create_app(
        str(tmp_path / "api.db"),
        communication_provider=provider,
        communication_database_url="sqlite:////" + str(communications_database).lstrip("/"),
        communication_receipt_key="test-receipt-key",
    )
    communications_connection = open_connection(app.state.communication_database_target)
    try:
        create_schema(communications_connection)
        persistence.create_communications_schema(communications_connection)
    finally:
        communications_connection.close()

    with TestClient(app) as client:
        response = client.post(
            "/api/v1/communications/loopmessage/webhook",
            headers={"Authorization": "webhook-secret"},
            json={
                "event": "message_inbound",
                "channel": "whatsapp",
                "contact": "+15550000001",
                "sender": "fortune-whatsapp-sender",
                "text": "test",
                "message_type": "text",
                "message_id": "message-1",
                "webhook_id": "webhook-1",
                "api_version": "1.0",
            },
        )

    assert response.status_code == 200
    assert response.json()["status"] == "accepted"
    api_connection = open_connection(app.state.database_target)
    try:
        assert api_connection.execute(
            "SELECT count(*) FROM communication_receipts",
        ).fetchone()[0] == 0
    finally:
        api_connection.close()
    communications_connection = open_connection(app.state.communication_database_target)
    try:
        assert communications_connection.execute(
            "SELECT count(*) FROM communication_receipts",
        ).fetchone()[0] == 1
    finally:
        communications_connection.close()
