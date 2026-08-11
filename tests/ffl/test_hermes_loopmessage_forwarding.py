import json

from fastapi.testclient import TestClient

from ffl.app import create_app
from ffl.communications.forwarding import forwarded_webhook_signature
from ffl.communications.loopmessage import LoopMessageProvider


FORWARD_SECRET = "field-monitor-forward-secret-value"
FORWARDED_AT = "1786410000"


def _provider(webhook_authorization=None):
    return LoopMessageProvider(
        organization_api_key="organization-key",
        webhook_authorization=webhook_authorization,
        sender_id="hermes-whatsapp-sender",
        whatsapp_channel_enabled=True,
        whatsapp_capability_proof="sandbox-verified",
        whatsapp_capability_proof_ref="loopmessage-whatsapp-fixture-1",
    )


def _headers(raw_body: bytes, **overrides):
    values = {
        "X-FFL-Forwarded-At": FORWARDED_AT,
        "X-FFL-Forward-Signature": forwarded_webhook_signature(
            FORWARD_SECRET, FORWARDED_AT, raw_body,
        ),
        "Content-Type": "application/json",
    }
    values.update(overrides)
    return values


def test_forward_signature_matches_the_shared_hermes_contract_vector():
    assert forwarded_webhook_signature(
        FORWARD_SECRET,
        FORWARDED_AT,
        b'{"event":"message_inbound","channel":"whatsapp"}',
    ) == "sha256=4f2054afd4e8d5402c459d5c1a3087c50979ea63d61da978f2da32388c821f23"


def test_signed_forward_accepts_and_deduplicates_without_provider_webhook_secret(tmp_path, monkeypatch):
    monkeypatch.setattr("ffl.communications.forwarding.time.time", lambda: float(FORWARDED_AT))
    app = create_app(
        str(tmp_path / "forwarded.db"), communication_provider=_provider(),
        communication_receipt_key="receipt-key",
        hermes_loopmessage_forward_secret=FORWARD_SECRET,
    )
    raw_body = json.dumps({
        "event": "message_inbound",
        "channel": "whatsapp",
        "contact": "+15550000001",
        "sender": "hermes-whatsapp-sender",
        "text": "field update",
        "message_type": "text",
        "message_id": "whatsapp-message-1",
        "webhook_id": "whatsapp-webhook-1",
    }, separators=(",", ":")).encode("utf-8")

    with TestClient(app) as client:
        accepted = client.post(
            "/api/v1/communications/loopmessage/forwarded",
            content=raw_body, headers=_headers(raw_body),
        )
        duplicate = client.post(
            "/api/v1/communications/loopmessage/forwarded",
            content=raw_body, headers=_headers(raw_body),
        )

        assert accepted.status_code == 200
        assert accepted.json()["status"] == "accepted"
        assert duplicate.status_code == 200
        assert duplicate.json()["status"] == "duplicate"
        assert app.state.conn.execute("SELECT count(*) FROM communication_events").fetchone()[0] == 1
        assert app.state.conn.execute("SELECT count(*) FROM communication_receipts").fetchone()[0] == 1


def test_forward_rejects_forged_stale_and_provider_authorization(tmp_path, monkeypatch):
    monkeypatch.setattr("ffl.communications.forwarding.time.time", lambda: float(FORWARDED_AT))
    app = create_app(
        str(tmp_path / "rejected.db"), communication_provider=_provider("loop-provider-secret"),
        communication_receipt_key="receipt-key",
        hermes_loopmessage_forward_secret=FORWARD_SECRET,
    )
    raw_body = b'{"event":"message_inbound"}'

    with TestClient(app) as client:
        forged = client.post(
            "/api/v1/communications/loopmessage/forwarded",
            content=raw_body,
            headers={
                "X-FFL-Forwarded-At": FORWARDED_AT,
                "X-FFL-Forward-Signature": "sha256=wrong",
                "Content-Type": "application/json",
            },
        )
        stale_at = str(int(FORWARDED_AT) - 301)
        stale = client.post(
            "/api/v1/communications/loopmessage/forwarded",
            content=raw_body,
            headers={
                "X-FFL-Forwarded-At": stale_at,
                "X-FFL-Forward-Signature": forwarded_webhook_signature(
                    FORWARD_SECRET, stale_at, raw_body,
                ),
                "Content-Type": "application/json",
            },
        )
        provider_only = client.post(
            "/api/v1/communications/loopmessage/forwarded",
            content=raw_body,
            headers={"Authorization": "loop-provider-secret", "Content-Type": "application/json"},
        )

        assert forged.status_code == 401
        assert stale.status_code == 401
        assert provider_only.status_code == 401
        assert app.state.conn.execute("SELECT count(*) FROM communication_events").fetchone()[0] == 0


def test_forwarded_delivery_strips_routing_namespace_and_does_not_require_sender():
    provider = _provider()
    event = provider.normalize_webhook({
        "event": "message_delivered",
        "channel": "whatsapp",
        "contact": "+15550000001",
        "message_id": "outbound-message-1",
        "webhook_id": "delivery-webhook-1",
        "passthrough": "ffl:private-context-token",
    })

    assert event["passthrough"] == "private-context-token"
    assert event["sender_fingerprint"] is None
