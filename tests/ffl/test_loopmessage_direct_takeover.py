import json
from pathlib import Path

from fastapi.testclient import TestClient

from ffl.app import create_app
from ffl.communications.loopmessage import LoopMessageProvider
from ffl.communications.loopmessage_ingress import MAX_WEBHOOK_BODY_BYTES
from ffl.communications.service import process_pending_communications


ROOT = Path(__file__).resolve().parents[2]


def _provider():
    return LoopMessageProvider(
        organization_api_key="organization-key",
        webhook_authorization="direct-webhook-secret",
        sender_id="fortune-whatsapp-sender-id",
        whatsapp_channel_enabled=True,
        whatsapp_capability_proof="sandbox-verified",
        whatsapp_capability_proof_ref="reviewed-direct-contract-proof",
    )


def _payload(**overrides):
    payload = {
        "event": "message_inbound",
        "channel": "whatsapp",
        "contact": "+15550000001",
        "sender": "fortune-whatsapp-sender-id",
        "text": "crop update",
        "message_type": "text",
        "message_id": "provider-message-1",
        "webhook_id": "provider-webhook-1",
        "api_version": "1.0",
    }
    payload.update(overrides)
    return payload


def test_direct_provider_webhook_accepts_every_direct_sender_contact_then_resolves_identity_privately(tmp_path):
    provider = _provider()
    app = create_app(
        str(tmp_path / "direct.db"),
        communication_provider=provider,
        communication_receipt_key="private-receipt-key",
        communication_context_token_key="private-context-token-key-value",
    )

    with TestClient(app) as client:
        accepted = client.post(
            "/api/v1/communications/loopmessage/webhook",
            json=_payload(),
            headers={"Authorization": "direct-webhook-secret"},
        )

        assert accepted.status_code == 200
        assert accepted.json()["status"] == "accepted"
        assert process_pending_communications(
            app.state.conn, provider, "private-receipt-key",
        ) == 1
        review = app.state.conn.execute(
            "SELECT state, reason FROM communication_inbound_reviews",
        ).fetchone()
        assert tuple(review) == ("identity_review", "endpoint_unresolved")
        assert app.state.conn.execute(
            "SELECT count(*) FROM communication_candidates",
        ).fetchone()[0] == 0


def test_direct_provider_webhook_quarantines_other_senders_groups_and_oversized_bodies(tmp_path):
    provider = _provider()
    app = create_app(
        str(tmp_path / "direct-rejected.db"),
        communication_provider=provider,
        communication_receipt_key="private-receipt-key",
    )

    cases = [
        json.dumps(_payload(sender="other-sender")).encode("utf-8"),
        json.dumps(_payload(group={"id": "group-1"})).encode("utf-8"),
        b"{" + b" " * MAX_WEBHOOK_BODY_BYTES + b"}",
    ]
    with TestClient(app) as client:
        unauthorized = client.post(
            "/api/v1/communications/loopmessage/webhook",
            json=_payload(),
            headers={"Authorization": "wrong-secret"},
        )
        assert unauthorized.status_code == 401

        for body in cases:
            response = client.post(
                "/api/v1/communications/loopmessage/webhook",
                content=body,
                headers={
                    "Authorization": "direct-webhook-secret",
                    "Content-Type": "application/json",
                },
            )
            assert response.status_code == 200
            assert response.json()["status"] == "quarantined"

        assert app.state.conn.execute(
            "SELECT count(*) FROM communication_events",
        ).fetchone()[0] == 0
        assert app.state.conn.execute(
            "SELECT count(*) FROM communication_quarantines",
        ).fetchone()[0] == 3


def test_reaction_targets_context_but_never_becomes_an_instruction():
    event = _provider().normalize_webhook(_payload(
        event="message_reaction",
        message_type="reaction",
        reaction="like",
    ))

    assert event["reply_to_message_id"] == "provider-message-1"
    assert event["intent"] is None


def test_direct_dark_path_never_enables_template_campaign_or_farm_truth(tmp_path):
    provider = _provider()
    app = create_app(
        str(tmp_path / "dark-path.db"),
        communication_provider=provider,
        communication_receipt_key="private-receipt-key",
        communication_context_token_key="private-context-token-key-value",
    )

    # A direct event can be durably processed while still having no approved
    # endpoint/context. That must not turn provider capability into a campaign,
    # candidate, or canonical farm write.
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/communications/loopmessage/webhook",
            json=_payload(webhook_id="dark-path-webhook", message_id="dark-path-message"),
            headers={"Authorization": "direct-webhook-secret"},
        )
        assert response.json()["status"] == "accepted"
        assert process_pending_communications(
            app.state.conn, provider, "private-receipt-key",
        ) == 1
        assert app.state.conn.execute(
            "SELECT count(*) FROM communication_candidates",
        ).fetchone()[0] == 0
        assert app.state.conn.execute("SELECT count(*) FROM field_signals").fetchone()[0] == 0

    assert provider.whatsapp_template_transport_enabled is False
    assert not hasattr(provider, "send_campaign")


def test_runbook_and_vercel_config_use_the_authenticated_minute_worker():
    runbook = (ROOT / "docs/ffl/LOOPMESSAGE-RUNBOOK.md").read_text()
    vercel = json.loads((ROOT / "vercel.json").read_text())

    assert {
        "path": "/api/v1/communications/cron",
        "schedule": "* * * * *",
    } in vercel["crons"]
    assert vercel["functions"]["index.py"]["maxDuration"] == 300
    assert "https://api.agroceo.co/api/v1/communications/loopmessage/webhook" in runbook
    assert "FFL_COMMUNICATION_DATABASE_URL" in runbook
    assert "FFL_VERCEL_COMMUNICATIONS_WORKER_ENABLED=true" in runbook
    assert "Hermes is not involved" in runbook
