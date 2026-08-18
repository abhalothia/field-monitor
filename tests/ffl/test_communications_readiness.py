import json
import sqlite3
from datetime import datetime, timezone

import pytest

from ffl.communications import persistence
from ffl.communications.fake import FakeLoopMessageProvider
from ffl.communications.service import refresh_provider_health
from ffl.communications.provider_health import sender_fingerprint
from ffl.communications.loopmessage import LoopMessageProvider
from ffl.communications.readiness import WhatsAppReadinessConfig, whatsapp_readiness
from ffl.persistence.schema import create_schema


def _provider(**overrides):
    values = {
        "organization_api_key": "organization-api-secret",
        "webhook_authorization": "dashboard-webhook-secret",
        "sender_id": "+15550000001",
        "whatsapp_channel_enabled": True,
        "whatsapp_capability_proof": "sandbox-verified",
        "whatsapp_capability_proof_ref": "reviewed-ticket-123",
    }
    values.update(overrides)
    return LoopMessageProvider(**values)


def test_readiness_is_ready_only_when_the_complete_private_whatsapp_lane_is_attested():
    config = WhatsAppReadinessConfig.from_loopmessage_provider(
        _provider(), receipt_key_configured=True, context_token_key_configured=True,
        private_worker_attested=True
    )

    report = whatsapp_readiness(config)

    assert report == {
        "provider": {
            "health_current": False,
        },
        "transport": "whatsapp_only",
        "status": "inbound_ready",
        "live_inbound_eligible": True,
        "live_outbound_eligible": False,
        "checks": {
            "api_configured": True,
            "webhook_authorization_configured": True,
            "receipt_key_configured": True,
            "context_token_key_configured": True,
            "dedicated_sender_configured": True,
            "whatsapp_channel_enabled": True,
            "whatsapp_capability_proof_verified": True,
            "whatsapp_capability_proof_reference_configured": True,
            "private_worker_attested": True,
        },
        "ordinary_workflow_transport_supported": False,
        "private_worker_required": True,
        "gaps": ["ordinary_workflow_transport_not_enabled"],
    }


def test_readiness_fails_closed_and_reveals_no_secret_or_sender_value():
    config = WhatsAppReadinessConfig.from_loopmessage_provider(
        _provider(
            webhook_authorization="",
            sender_id="+15550000001",
            whatsapp_channel_enabled=False,
            whatsapp_capability_proof="unreviewed",
            whatsapp_capability_proof_ref="",
        ),
        receipt_key_configured=False,
        context_token_key_configured=False,
        private_worker_attested=False,
    )

    report = whatsapp_readiness(config)
    rendered = json.dumps(report)

    assert report["status"] == "blocked"
    assert report["live_inbound_eligible"] is False
    assert report["live_outbound_eligible"] is False
    assert report["gaps"] == [
        "webhook_authorization_not_configured",
        "receipt_key_not_configured",
        "context_token_key_not_configured",
        "whatsapp_channel_not_enabled",
        "whatsapp_sandbox_proof_not_verified",
        "whatsapp_sandbox_proof_reference_not_recorded",
        "private_worker_not_attested",
    ]
    for protected_value in ("dashboard-webhook-secret", "+15550000001", "unreviewed"):
        assert protected_value not in rendered


def test_nonempty_proof_is_not_treated_as_a_validated_whatsapp_capability():
    config = WhatsAppReadinessConfig.from_loopmessage_provider(
        _provider(whatsapp_capability_proof="claim-only"),
        receipt_key_configured=True,
        context_token_key_configured=True,
        private_worker_attested=True,
    )

    report = whatsapp_readiness(config)

    assert report["checks"]["whatsapp_capability_proof_verified"] is False
    assert report["gaps"] == ["whatsapp_sandbox_proof_not_verified"]
    assert report["live_inbound_eligible"] is False
    assert report["live_outbound_eligible"] is False


def test_readiness_returns_only_content_free_provider_evidence(ffl_db):
    create_schema(ffl_db)
    persistence.create_communications_schema(ffl_db)
    provider = FakeLoopMessageProvider()
    assert refresh_provider_health(ffl_db, provider) is True
    config = WhatsAppReadinessConfig.from_loopmessage_provider(
        provider,
        receipt_key_configured=True,
        context_token_key_configured=True,
        private_worker_attested=True,
    )

    report = whatsapp_readiness(config, persistence.provider_health(ffl_db, provider.name))

    assert report["provider"] == {
        "health_current": False,
    }
    rendered = json.dumps(report)
    for protected in ("+15550000001", "organization-api-secret", "dashboard-webhook-secret"):
        assert protected not in rendered


@pytest.mark.parametrize(
    ("status", "whatsapp_state", "expected_healthy"),
    [
        ("active", "active", True),
        ("active", "degradation", False),
        ("active", "outage", False),
        ("inactive", "active", False),
        ("unknown", "active", False),
    ],
)
def test_health_refresh_requires_both_exact_active_sender_and_active_whatsapp_state(
    ffl_db, monkeypatch, status, whatsapp_state, expected_healthy,
):
    monkeypatch.setenv("FFL_COMMUNICATION_PROVIDER_HEALTH_SENDER_FINGERPRINT_KEY", "h" * 32)
    create_schema(ffl_db)
    persistence.create_communications_schema(ffl_db)
    provider = FakeLoopMessageProvider()
    provider.get_sender_details = lambda sender_id: __import__(
        "ffl.communications.loopmessage_contract", fromlist=["SenderDetails"]
    ).SenderDetails(sender_id, status, whatsapp_state)

    assert refresh_provider_health(ffl_db, provider) is expected_healthy
    snapshot = persistence.provider_health(ffl_db, provider.name)
    assert snapshot is not None
    assert snapshot["sender_found"] is True
    assert snapshot["sender_active"] is (status == "active")
    assert snapshot["whatsapp_state"] == whatsapp_state


def test_health_refresh_rejects_an_exact_sender_id_mismatch_without_leaking_it(ffl_db, monkeypatch):
    from ffl.communications.loopmessage_contract import SenderDetails

    monkeypatch.setenv("FFL_COMMUNICATION_PROVIDER_HEALTH_SENDER_FINGERPRINT_KEY", "h" * 32)
    create_schema(ffl_db)
    persistence.create_communications_schema(ffl_db)
    provider = FakeLoopMessageProvider()
    provider.get_sender_details = lambda _sender_id: SenderDetails(
        "different-sender", "active", "active",
    )

    assert refresh_provider_health(ffl_db, provider) is False
    snapshot = persistence.provider_health(ffl_db, provider.name)
    assert snapshot is not None
    assert snapshot["sender_found"] is True
    assert snapshot["sender_active"] is False
    assert snapshot["whatsapp_state"] == "unknown"
    assert "different-sender" not in json.dumps(snapshot)


def test_readiness_requires_current_health_bound_to_the_configured_sender(monkeypatch):
    monkeypatch.setenv("FFL_COMMUNICATION_PROVIDER_HEALTH_SENDER_FINGERPRINT_KEY", "r" * 32)
    provider = _provider(
        ordinary_proactive_proof="conversation-window-proven",
        ordinary_proactive_proof_ref="reviewed-ordinary-proof",
    )
    config = WhatsAppReadinessConfig.from_loopmessage_provider(
        provider,
        receipt_key_configured=True,
        context_token_key_configured=True,
        private_worker_attested=True,
    )
    now = datetime(2026, 8, 10, 12, 0, tzinfo=timezone.utc)
    bound = {
        "sender_found": True,
        "sender_active": True,
        "whatsapp_state": "active",
        "sender_fingerprint": sender_fingerprint(provider.name, provider.sender_id),
        "checked_at": now.isoformat(),
    }

    ready = whatsapp_readiness(config, bound, now=now)
    wrong_sender = whatsapp_readiness(
        config, {**bound, "sender_fingerprint": "0" * 64}, now=now,
    )

    assert ready["provider"] == {"health_current": True}
    assert ready["live_outbound_eligible"] is True
    assert wrong_sender["provider"] == {"health_current": False}
    assert wrong_sender["gaps"] == ["provider_health_not_current"]
    rendered = json.dumps(wrong_sender)
    for protected in (bound["sender_fingerprint"], bound["checked_at"], provider.sender_id):
        assert protected not in rendered


@pytest.mark.parametrize(
    ("proof_ref", "capability_configured", "ordinary_supported"),
    [
        ("r" * 200, True, True),
        ("r" * 201, False, False),
        (" \t ", False, False),
        ("review\x00reference", False, False),
        (42, False, False),
    ],
)
def test_readiness_uses_the_bounded_safe_contract_for_both_proof_references(
    proof_ref, capability_configured, ordinary_supported,
):
    config = WhatsAppReadinessConfig.from_loopmessage_provider(
        _provider(
            whatsapp_capability_proof_ref=proof_ref,
            ordinary_proactive_proof="conversation-window-proven",
            ordinary_proactive_proof_ref=proof_ref,
        ),
        receipt_key_configured=True,
        context_token_key_configured=True,
        private_worker_attested=True,
    )

    report = whatsapp_readiness(config)

    assert report["checks"]["whatsapp_capability_proof_reference_configured"] is capability_configured
    assert report["ordinary_workflow_transport_supported"] is ordinary_supported


def test_sender_health_binding_migration_and_sqlite_mirror_are_private(ffl_db):
    create_schema(ffl_db)
    persistence.create_communications_schema(ffl_db)

    columns = {
        row["name"] for row in ffl_db.execute("PRAGMA table_info(communication_provider_health)")
    }
    migration = open(
        "db/postgres/0042_agro_communication_sender_bound_provider_health.sql", encoding="utf-8",
    ).read()

    assert "sender_fingerprint" in columns
    assert "ADD COLUMN IF NOT EXISTS sender_fingerprint TEXT" in migration
    assert "REVOKE ALL ON TABLE agro_communication_provider_health FROM PUBLIC" in migration


@pytest.mark.parametrize("fingerprint", ["a" * 63, "A" * 64, "g" * 64, "a" * 65])
def test_fresh_sqlite_health_schema_rejects_non_lowercase_hex_fingerprints(ffl_db, fingerprint):
    create_schema(ffl_db)
    persistence.create_communications_schema(ffl_db)

    with pytest.raises(sqlite3.IntegrityError):
        ffl_db.execute(
            """INSERT INTO communication_provider_health
               (provider, sender_found, sender_active, whatsapp_state, sender_fingerprint, checked_at)
               VALUES ('loopmessage', 1, 1, 'active', ?, '2026-08-18T00:00:00+00:00')""",
            (fingerprint,),
        )


def test_upgraded_sqlite_health_schema_quarantines_invalid_legacy_fingerprint_and_enforces_parity(ffl_db):
    create_schema(ffl_db)
    ffl_db.executescript(
        """
        CREATE TABLE communication_provider_health (
            provider TEXT PRIMARY KEY,
            sender_found INTEGER NOT NULL,
            sender_active INTEGER NOT NULL,
            whatsapp_state TEXT NOT NULL,
            sender_fingerprint TEXT,
            checked_at TEXT NOT NULL
        );
        INSERT INTO communication_provider_health VALUES
            ('loopmessage', 1, 1, 'active', 'INVALID-LEGACY-FINGERPRINT', '2026-08-18T00:00:00+00:00');
        """,
    )
    ffl_db.commit()

    persistence.create_communications_schema(ffl_db)

    stored = ffl_db.execute(
        "SELECT sender_fingerprint FROM communication_provider_health WHERE provider = 'loopmessage'",
    ).fetchone()
    assert stored["sender_fingerprint"] is None
    with pytest.raises(sqlite3.IntegrityError):
        ffl_db.execute(
            "UPDATE communication_provider_health SET sender_fingerprint = ? WHERE provider = 'loopmessage'",
            ("A" * 64,),
        )
