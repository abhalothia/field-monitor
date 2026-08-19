from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import sqlite3
import threading
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from ffl.app import create_app
from ffl.api import routes as routes_module
from ffl.communications import persistence
from ffl.communications import private
from ffl.communications import service as communications_service
from ffl.communications.fake import FakeLoopMessageProvider
from ffl.communications.loopmessage import LoopMessageProvider
from ffl.communications.loopmessage_client import LoopMessageApiClient
from ffl.communications.ports import AttachmentContent, MessageStatus, ProviderAmbiguousError, ProviderRejectedError
from ffl.communications.service import (
    accept_candidate, process_pending_communication_media, process_pending_communications,
    reconcile_outbound_messages, refresh_provider_health,
    retain_inbound_attachment, send_work_prompt,
)
from ffl.communications.worker import run_once
from ffl.persistence.schema import create_schema
from ffl.persistence import repository
from ffl.persistence.database import open_connection
from ffl.seed import seed_pilot
from ffl.services.evidence import retain_evidence
from ffl.services.operations import create_work_item


def _setup(tmp_path: Path):
    provider = FakeLoopMessageProvider()
    app = create_app(str(tmp_path / "communications.db"), communication_provider=provider, manager_api_token="test-manager-token", communication_receipt_key="test-receipt-key")
    with TestClient(app, headers={"X-FFL-Manager-Token": "test-manager-token"}) as client:
        seed = seed_pilot(app.state.conn)
        app.state.manager_person_id = seed["manager_id"]
        now = "2026-08-07T12:00:00+00:00"
        app.state.conn.execute(
            "INSERT INTO customer_portals VALUES (?, ?, ?, ?, 'active', ?)",
            ("legacy-prompt-portal", "legacy-prompt-portal", "Legacy Prompt Portal", "legacy.example.test", now),
        )
        for person_id, suffix, role in (
            (seed["manager_id"], "manager", "admin"),
            (seed["operator_id"], "operator", "field_worker"),
        ):
            app.state.conn.execute(
                """INSERT INTO portal_identities
                   (id, person_id, phone_e164, auth_subject, identity_status, invited_at, verified_at, last_authenticated_at, created_at)
                   VALUES (?, ?, ?, ?, 'active', ?, ?, NULL, ?)""",
                ("legacy-" + suffix + "-identity", person_id,
                 "+91980000000" + ("1" if suffix == "manager" else "2"),
                 "legacy-" + suffix, now, now, now),
            )
            app.state.conn.execute(
                """INSERT INTO portal_memberships
                   (id, portal_id, person_id, identity_id, portal_role, membership_status, invited_at, activated_at, created_at)
                   VALUES (?, 'legacy-prompt-portal', ?, ?, ?, 'active', ?, ?, ?)""",
                ("legacy-" + suffix + "-membership", person_id,
                 "legacy-" + suffix + "-identity", role, now, now, now),
            )
        repository.create_person_operating_relationship(
            app.state.conn, seed["operator_id"], "crop_allocation", seed["allocation_id"], "field_operator",
            "2026-06-01", provenance="reviewed legacy prompt coverage",
        )
        app.state.conn.commit()
        work = create_work_item(
            app.state.conn, seed["allocation_id"], "WhatsApp irrigation check", seed["operator_id"],
            "2026-07-10T09:00:00+00:00", initial_status="planned",
        )
        profile = persistence.create_communication_profile(
            app.state.conn, "legacy-prompt-portal", seed["operator_id"], "hi-IN", "Asia/Kolkata",
        )
        endpoint = persistence.verify_endpoint(
            app.state.conn, profile["id"], "loopmessage", "+15550000001", "reviewed roster", seed["manager_id"],
        )
        consent = persistence.set_consent(app.state.conn, endpoint["id"], "work_prompt", True, "signed field pilot")
        persistence.set_scoped_consent(
            app.state.conn, profile["id"], endpoint["id"], "work_prompt", "crop_allocation", seed["allocation_id"],
            True, "signed field pilot", seed["manager_id"],
        )
        template = persistence.create_template(
            app.state.conn, "irrigation_check", 1, "hi-IN", "work_prompt",
            "FFL: सिंचाई जांच / Inspect irrigation. Reply REPORT_DEVIATION if needed.", seed["manager_id"],
            provider_template_id="fake-whatsapp-template-v1", provider_approval_state="approved",
        )
        template = persistence.publish_template(app.state.conn, template["id"], seed["manager_id"])
        yield client, app.state.conn, provider, seed, work, endpoint, consent, template


def _send_prompt(client, work, endpoint, template, seed):
    response = client.post(
        "/api/v1/work-items/{}/communication-prompts".format(work.id),
        json={"endpoint_id": endpoint["id"], "template_id": template["id"], "initiated_by_person_id": seed["manager_id"], "idempotency_key": "prompt:" + work.id},
    )
    assert response.status_code == 201
    return response.json()


def _inbound(client, provider, event_id, message_id="inbound-1", **additional):
    payload = {
        "event": "message_inbound", "contact": "+15550000001", "text": "REPORT_DEVIATION",
        "message_type": "attachments", "attachments": ["https://evidence.example.invalid/photo.jpg"],
        "message_id": message_id, "webhook_id": event_id, "api_version": "1.0", "sender": "fake-whatsapp-sender",
    }
    payload.update(additional)
    response = client.post(
        "/api/v1/communications/loopmessage/webhook", json=payload,
        headers={"Authorization": provider.webhook_authorization},
    )
    process_pending_communications(client.app.state.conn, provider, "test-receipt-key")
    return response


def _create_signal_candidate(conn, seed, endpoint, suffix):
    event, _created = persistence.record_event_with_receipt(
        conn,
        "loopmessage",
        "atomic-webhook-" + suffix,
        "atomic-message-" + suffix,
        "message_inbound",
        endpoint["address"],
        endpoint["id"],
        {"message_type": "text"},
        "protected-receipt-" + suffix,
    )
    candidate = persistence.create_candidate(
        conn,
        event["id"],
        None,
        seed["allocation_id"],
        None,
        endpoint["id"],
        "signal",
        {"observed_at": event["received_at"], "attachment_ids": []},
    )
    signal_template = conn.execute(
        "SELECT id, version FROM signal_templates WHERE name = 'crop_exception'",
    ).fetchone()
    return candidate, signal_template


def _accept_signal(conn, candidate, signal_template, reviewer_id):
    return accept_candidate(
        conn,
        candidate["id"],
        reviewer_id,
        signal_template_id=signal_template["id"],
        signal_template_version=signal_template["version"],
        signal_values={"severity": "high", "photo_url": "reviewed-in-app"},
    )


def test_sqlite_duplicate_webhook_replay_returns_the_original_event(ffl_db):
    persistence.create_communications_schema(ffl_db)
    arguments = (
        "loopmessage",
        "official-webhook-id",
        "official-message-id",
        "message_inbound",
        "+15550000001",
        None,
        {"message_type": "text"},
        "protected-receipt",
    )

    first, first_created = persistence.record_event_with_receipt(ffl_db, *arguments)
    duplicate, duplicate_created = persistence.record_event_with_receipt(ffl_db, *arguments)

    assert first_created is True
    assert duplicate_created is False
    assert duplicate["id"] == first["id"]
    assert ffl_db.execute("SELECT count(*) FROM communication_events").fetchone()[0] == 1
    assert ffl_db.execute("SELECT count(*) FROM communication_receipts").fetchone()[0] == 1


def test_signal_candidate_publication_rolls_back_the_record_after_a_crash(tmp_path, monkeypatch):
    for _client, conn, _provider, seed, _work, endpoint, _consent, _template in _setup(tmp_path):
        candidate, signal_template = _create_signal_candidate(conn, seed, endpoint, "crash")
        real_record = communications_service.season.record_field_signal
        commit_arguments = []

        def crash_after_record(*args, **kwargs):
            commit_arguments.append(kwargs.get("commit", True))
            real_record(*args, **kwargs)
            raise RuntimeError("simulated publication crash")

        monkeypatch.setattr(communications_service.season, "record_field_signal", crash_after_record)
        with pytest.raises(RuntimeError, match="simulated publication crash"):
            _accept_signal(conn, candidate, signal_template, seed["manager_id"])

        assert commit_arguments == [False]
        assert conn.execute("SELECT count(*) FROM field_signals").fetchone()[0] == 0
        stored = persistence.get_candidate(conn, candidate["id"])
        assert stored is not None
        assert stored["status"] == "review"
        assert stored["accepted_record_id"] is None


def test_signal_candidate_publication_replay_returns_one_recoverable_record(tmp_path):
    for _client, conn, _provider, seed, _work, endpoint, _consent, _template in _setup(tmp_path):
        candidate, signal_template = _create_signal_candidate(conn, seed, endpoint, "replay")

        first = _accept_signal(conn, candidate, signal_template, seed["manager_id"])
        replay = _accept_signal(conn, candidate, signal_template, seed["manager_id"])

        assert replay["id"] == first["id"]
        assert replay["accepted_record_id"] == first["accepted_record_id"]
        assert conn.execute("SELECT count(*) FROM field_signals").fetchone()[0] == 1
        linked = conn.execute(
            "SELECT id FROM field_signals WHERE id = ?",
            (first["accepted_record_id"],),
        ).fetchone()
        assert linked is not None


def test_concurrent_managers_publish_exactly_one_signal_for_a_candidate(tmp_path, monkeypatch):
    for _client, conn, _provider, seed, _work, endpoint, _consent, _template in _setup(tmp_path):
        candidate, signal_template = _create_signal_candidate(conn, seed, endpoint, "concurrent")
        database_path = str(tmp_path / "communications.db")
        rendezvous = threading.Barrier(2)
        thread_state = threading.local()
        real_get_candidate = communications_service.persistence.get_candidate

        def synchronized_first_read(connection, candidate_id):
            row = real_get_candidate(connection, candidate_id)
            if not getattr(thread_state, "initial_read_complete", False):
                thread_state.initial_read_complete = True
                rendezvous.wait(timeout=5)
            return row

        monkeypatch.setattr(communications_service.persistence, "get_candidate", synchronized_first_read)

        def publish():
            worker_conn = open_connection(database_path)
            try:
                return _accept_signal(worker_conn, candidate, signal_template, seed["manager_id"])
            finally:
                worker_conn.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = [future.result(timeout=10) for future in (pool.submit(publish), pool.submit(publish))]

        assert {outcome["accepted_record_id"] for outcome in outcomes} == {
            outcomes[0]["accepted_record_id"],
        }
        assert conn.execute("SELECT count(*) FROM field_signals").fetchone()[0] == 1


def test_candidate_to_record_link_is_unique_in_sqlite_and_forward_postgres_migration(tmp_path):
    for _client, conn, _provider, seed, _work, endpoint, _consent, _template in _setup(tmp_path):
        first, _signal_template = _create_signal_candidate(conn, seed, endpoint, "unique-first")
        second, _signal_template = _create_signal_candidate(conn, seed, endpoint, "unique-second")
        conn.execute(
            """UPDATE communication_candidates
               SET status = 'accepted', accepted_record_type = 'field_signal', accepted_record_id = 'record-one'
               WHERE id = ?""",
            (first["id"],),
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                """UPDATE communication_candidates
                   SET status = 'accepted', accepted_record_type = 'field_signal', accepted_record_id = 'record-one'
                   WHERE id = ?""",
                (second["id"],),
            )
        conn.rollback()
        conn.execute(
            """UPDATE communication_candidates
               SET status = 'accepted', accepted_record_type = 'farm_reflection',
                   accepted_record_id = 'shared-reflection'
               WHERE id IN (?, ?)""",
            (first["id"], second["id"]),
        )
        conn.commit()
        assert conn.execute(
            """SELECT count(*) FROM communication_candidates
               WHERE accepted_record_type = 'farm_reflection'
                 AND accepted_record_id = 'shared-reflection'""",
        ).fetchone()[0] == 2

    migration = Path("db/postgres/0043_agro_communication_candidate_record_link.sql").read_text(encoding="utf-8")
    assert "CREATE UNIQUE INDEX IF NOT EXISTS agro_idx_communication_candidates_accepted_record" in migration
    assert "ON agro_communication_candidates (accepted_record_type, accepted_record_id)" in migration
    assert "WHERE accepted_record_type = 'field_signal' AND accepted_record_id IS NOT NULL" in migration
    assert "0043-agro-communication-candidate-record-link" in migration


def test_consent_backed_prompt_inbound_attachment_replay_and_human_exception_acceptance(tmp_path):
    for client, conn, provider, seed, work, endpoint, _consent, template in _setup(tmp_path):
        prompt = _send_prompt(client, work, endpoint, template, seed)
        replayed_prompt = _send_prompt(client, work, endpoint, template, seed)
        assert prompt["status"] == "accepted"
        assert replayed_prompt["id"] == prompt["id"]
        assert len(provider.sent) == 1
        assert provider.sent[0]["contact"] == "+15550000001"
        assert provider.sent[0]["text"] == "FFL: सिंचाई जांच / Inspect irrigation. Reply REPORT_DEVIATION if needed."

        first = _inbound(
            client, provider, "webhook-inbound-1",
            reply_to_message_id=prompt["provider_message_id"],
        )
        replay = _inbound(
            client, provider, "webhook-inbound-1",
            reply_to_message_id=prompt["provider_message_id"],
        )
        assert first.status_code == 200
        assert replay.json()["status"] == "duplicate"

        candidate = client.get("/api/v1/communications/inbox").json()["candidates"][0]
        candidate_id = candidate["id"]
        assert candidate["id"] == candidate_id
        assert candidate["work_item_id"] == work.id
        assert candidate["allocation_id"] == seed["allocation_id"]
        assert "draft_json" not in candidate
        assert conn.execute("SELECT count(*) FROM communication_attachments").fetchone()[0] == 1
        assert conn.execute("SELECT count(*) FROM exception_records").fetchone()[0] == 0

        unretained = client.post(
            "/api/v1/communications/candidates/{}/accept".format(candidate_id),
            json={"reviewer_id": seed["manager_id"], "exception_owner_id": seed["manager_id"],
                  "exception_fallback_owner_id": seed["lead_id"], "severity": "high"},
        )
        assert unretained.status_code == 422
        attachment_id = json.loads(conn.execute(
            "SELECT draft_json FROM communication_candidates WHERE id = ?", (candidate_id,),
        ).fetchone()[0])["attachment_ids"][0]
        evidence_artifact_id = retain_inbound_attachment(
            conn, attachment_id, b"retained exception photo", "image/jpeg", str(tmp_path / "evidence"),
        )
        accepted = client.post(
            "/api/v1/communications/candidates/{}/accept".format(candidate_id),
            json={"reviewer_id": seed["manager_id"], "exception_owner_id": seed["manager_id"],
                  "exception_fallback_owner_id": seed["lead_id"], "severity": "high",
                  "evidence_artifact_id": evidence_artifact_id},
        )
        assert accepted.status_code == 200
        assert accepted.json()["accepted_record_type"] == "exception_record"
        assert conn.execute("SELECT count(*) FROM exception_records").fetchone()[0] == 1
        assert repository.get_work_item(conn, work.id).status == "planned"


def test_receipt_redacts_raw_context_token_and_replay_correlates_by_digest(tmp_path):
    for client, conn, provider, seed, work, endpoint, _consent, template in _setup(tmp_path):
        prompt = _send_prompt(client, work, endpoint, template, seed)
        raw_token = provider.sent[0]["passthrough"]
        response = client.post(
            "/api/v1/communications/loopmessage/webhook",
            json={
                "event": "message_inbound",
                "contact": "+15550000001",
                "text": "REPORT_DEVIATION",
                "message_type": "text",
                "message_id": "digest-inbound",
                "webhook_id": "digest-receipt",
                "passthrough": raw_token,
                "sender": "fake-whatsapp-sender",
            },
            headers={"Authorization": provider.webhook_authorization},
        )
        receipt = conn.execute(
            """SELECT receipt.ciphertext
               FROM communication_receipts receipt
               JOIN communication_events event ON event.id = receipt.event_id
               WHERE event.provider_event_id = 'digest-receipt'"""
        ).fetchone()
        persisted_payload = private.open_receipt("test-receipt-key", receipt["ciphertext"])

        assert response.status_code == 200
        assert raw_token not in receipt["ciphertext"]
        assert raw_token not in json.dumps(persisted_payload, sort_keys=True)
        assert "passthrough" not in persisted_payload
        assert persisted_payload["_ffl_context_token_hash"] == hashlib.sha256(
            raw_token.encode("utf-8")
        ).hexdigest()

        assert process_pending_communications(conn, provider, "test-receipt-key") == 1
        candidate = conn.execute(
            """SELECT candidate.work_item_id, candidate.allocation_id
               FROM communication_candidates candidate
               JOIN communication_events event ON event.id = candidate.event_id
               WHERE event.provider_event_id = 'digest-receipt'"""
        ).fetchone()
        assert candidate["work_item_id"] == work.id
        assert candidate["allocation_id"] == seed["allocation_id"]
        assert conn.execute(
            "SELECT status FROM communication_prompts WHERE id = ?", (prompt["id"],),
        ).fetchone()[0] == "responded"


def test_invalid_signature_opt_out_and_delivery_failure_remain_visible(tmp_path):
    for client, conn, provider, seed, work, endpoint, _consent, template in _setup(tmp_path):
        invalid = client.post("/api/v1/communications/loopmessage/webhook", json={}, headers={"Authorization": "wrong"})
        assert invalid.status_code == 401
        assert conn.execute("SELECT count(*) FROM communication_events").fetchone()[0] == 0

        prompt = _send_prompt(client, work, endpoint, template, seed)
        assert client.get("/api/v1/communications/health").json()["awaiting_response_count"] == 1
        failed = client.post(
            "/api/v1/communications/loopmessage/webhook",
            json={"event": "message_failed", "contact": "+15550000001", "text": "",
                  "message_id": prompt["provider_message_id"], "webhook_id": "webhook-failed-1", "sender": "fake-whatsapp-sender"},
            headers={"Authorization": provider.webhook_authorization},
        )
        assert failed.status_code == 200
        assert process_pending_communications(conn, provider, "test-receipt-key") == 1
        assert client.get("/api/v1/communications/health").json()["failed_delivery_count"] == 1
        assert repository.get_work_item(conn, work.id).status == "planned"

        persistence.set_consent(conn, endpoint["id"], "work_prompt", False, "operator opted out")
        suppressed = client.post(
            "/api/v1/work-items/{}/communication-prompts".format(work.id),
            json={"endpoint_id": endpoint["id"], "template_id": template["id"], "initiated_by_person_id": seed["manager_id"], "idempotency_key": "suppressed:" + work.id},
        )
        assert suppressed.status_code == 422
        assert "consent" in suppressed.json()["detail"]
        assert len(provider.sent) == 1


@pytest.mark.parametrize(("event", "expected"), [
    ("message_scheduled", "scheduled"),
    ("message_delivered", "delivered"),
    ("message_failed", "failed"),
    ("unknown", "unknown"),
])
def test_lifecycle_callback_reconciles_once_without_domain_side_effects(tmp_path, event, expected):
    for client, conn, provider, seed, work, endpoint, consent, template in _setup(tmp_path):
        prompt = _send_prompt(client, work, endpoint, template, seed)
        before = {
            "candidates": conn.execute("SELECT count(*) FROM communication_candidates").fetchone()[0],
            "consents": conn.execute("SELECT count(*) FROM communication_consents").fetchone()[0],
            "verifications": conn.execute(
                "SELECT count(*) FROM communication_endpoint_verifications"
            ).fetchone()[0],
        }
        payload = {
            "event": event,
            "contact": "+15550000001",
            "text": "",
            "message_id": prompt["provider_message_id"],
            "webhook_id": "lifecycle-" + event,
            "sender": "fake-whatsapp-sender",
            "error_code": 500 if event == "message_failed" else None,
        }
        payload = {key: value for key, value in payload.items() if value is not None}

        first = client.post(
            "/api/v1/communications/loopmessage/webhook", json=payload,
            headers={"Authorization": provider.webhook_authorization},
        )
        assert first.status_code == 200
        assert process_pending_communications(conn, provider, "test-receipt-key") == 1
        replay = client.post(
            "/api/v1/communications/loopmessage/webhook", json=payload,
            headers={"Authorization": provider.webhook_authorization},
        )
        assert replay.json()["status"] == "duplicate"
        assert process_pending_communications(conn, provider, "test-receipt-key") == 0

        assert conn.execute(
            "SELECT status FROM communication_prompts WHERE id = ?", (prompt["id"],),
        ).fetchone()[0] == expected
        assert repository.get_work_item(conn, work.id).status == "planned"
        assert conn.execute("SELECT count(*) FROM communication_candidates").fetchone()[0] == before["candidates"]
        assert conn.execute("SELECT count(*) FROM communication_consents").fetchone()[0] == before["consents"]
        assert conn.execute(
            "SELECT count(*) FROM communication_endpoint_verifications"
        ).fetchone()[0] == before["verifications"]
        assert persistence.has_active_consent(conn, consent["endpoint_id"], "work_prompt") is True


def test_uncorrelated_lifecycle_callback_is_review_only_and_error_code_has_no_provider_prose(tmp_path):
    for client, conn, provider, _seed, work, endpoint, consent, _template in _setup(tmp_path):
        payload = {
            "event": "message_failed",
            "contact": "+15550000001",
            "text": "",
            "message_id": "uncorrelated-provider-message",
            "webhook_id": "uncorrelated-lifecycle",
            "sender": "fake-whatsapp-sender",
            "error_code": 500,
            "provider_error_message": "private provider prose must stay sealed",
        }
        assert client.post(
            "/api/v1/communications/loopmessage/webhook", json=payload,
            headers={"Authorization": provider.webhook_authorization},
        ).status_code == 200
        assert process_pending_communications(conn, provider, "test-receipt-key") == 1

        event = conn.execute(
            "SELECT status, envelope_json FROM communication_events WHERE provider_event_id = 'uncorrelated-lifecycle'"
        ).fetchone()
        assert event["status"] == "review_required"
        assert event["envelope_json"] == (
            '{"api_version":null,"error_code":500,"message_type":"text",'
            '"sender_fingerprint":"' + hashlib.sha256(
                b"loopmessage:sender:fake-whatsapp-sender"
            ).hexdigest() + '"}'
        )
        receipt = conn.execute(
            """SELECT receipt.ciphertext FROM communication_receipts receipt
               JOIN communication_events event ON event.id = receipt.event_id
               WHERE event.provider_event_id = 'uncorrelated-lifecycle'"""
        ).fetchone()
        sealed = private.open_receipt("test-receipt-key", receipt["ciphertext"])
        assert sealed["provider_error_message"] == "private provider prose must stay sealed"
        assert "provider_error_message" not in event["envelope_json"]
        assert conn.execute("SELECT count(*) FROM communication_candidates").fetchone()[0] == 0
        assert persistence.has_active_consent(conn, consent["endpoint_id"], "work_prompt") is True
        assert repository.get_work_item(conn, work.id).status == "planned"


def test_audience_status_is_evidence_only_and_cannot_activate_an_endpoint_or_consent(tmp_path):
    for _client, conn, provider, _seed, _work, endpoint, _consent, _template in _setup(tmp_path):
        conn.execute("UPDATE communication_endpoints SET status = 'disabled' WHERE id = ?", (endpoint["id"],))
        conn.execute(
            "UPDATE communication_consents SET status = 'revoked', revoked_at = ? WHERE endpoint_id = ?",
            ("2026-08-17T00:00:00+00:00", endpoint["id"]),
        )
        conn.commit()

        audience = provider.get_audience_status("+15550000001")

        assert audience.status == "unknown"
        assert conn.execute(
            "SELECT status FROM communication_endpoints WHERE id = ?", (endpoint["id"],),
        ).fetchone()[0] == "disabled"
        assert persistence.has_active_consent(conn, endpoint["id"], "work_prompt") is False


def test_private_worker_records_only_redacted_sender_health(tmp_path):
    for _client, conn, provider, _seed, _work, _endpoint, _consent, _template in _setup(tmp_path):
        assert refresh_provider_health(conn, provider) is True
        snapshot = persistence.provider_health(conn, provider.name)

        assert snapshot is not None
        assert snapshot["provider"] == "loopmessage"
        assert snapshot["sender_found"] is True
        assert snapshot["sender_active"] is True
        assert snapshot["whatsapp_state"] == "active"
        rendered = json.dumps(snapshot)
        for protected in ("fake-whatsapp-sender", "+15550000001", "fake-loopmessage-organization-key"):
            assert protected not in rendered


def test_health_refresh_uses_a_domain_separated_sender_binding(tmp_path, monkeypatch):
    from ffl.communications.provider_health import sender_fingerprint

    monkeypatch.setenv("FFL_COMMUNICATION_PROVIDER_HEALTH_SENDER_FINGERPRINT_KEY", "s" * 32)
    for _client, conn, provider, _seed, _work, _endpoint, _consent, _template in _setup(tmp_path):
        assert refresh_provider_health(conn, provider) is True
        snapshot = persistence.provider_health(conn, provider.name)

        assert snapshot is not None
        assert snapshot["sender_fingerprint"] == sender_fingerprint(provider.name, provider.sender_id)
        assert snapshot["sender_fingerprint"] != sender_fingerprint("other-provider", provider.sender_id)


def test_legacy_work_prompt_rechecks_scoped_policy_before_provider_call(tmp_path):
    for client, conn, provider, seed, work, endpoint, _consent, template in _setup(tmp_path):
        conn.execute(
            "UPDATE communication_scoped_consents SET status = 'revoked', revoked_at = ? WHERE endpoint_id = ?",
            ("2026-08-10T03:00:00+00:00", endpoint["id"]),
        )
        conn.commit()

        response = client.post(
            "/api/v1/work-items/{}/communication-prompts".format(work.id),
            json={"endpoint_id": endpoint["id"], "template_id": template["id"],
                  "idempotency_key": "scoped-revoked:" + work.id},
        )

        assert response.status_code == 201
        assert response.json()["status"] == "failed"
        assert provider.sent == []


def test_ambiguous_context_requires_review_and_signal_acceptance_uses_canonical_record(tmp_path):
    for client, conn, provider, seed, work, endpoint, _consent, template in _setup(tmp_path):
        first_prompt = _send_prompt(client, work, endpoint, template, seed)
        second_work = create_work_item(
            conn, seed["allocation_id"], "Second open prompt", seed["operator_id"],
            "2026-07-11T09:00:00+00:00", initial_status="planned",
        )
        _send_prompt(client, second_work, endpoint, template, seed)
        ambiguous = _inbound(client, provider, "webhook-ambiguous", message_id="inbound-ambiguous", text="crop looks fine")
        assert ambiguous.status_code == 200
        assert client.get("/api/v1/communications/inbox").json()["candidates"] == []
        ambiguous_event = conn.execute(
            "SELECT id FROM communication_events WHERE provider_event_id = 'webhook-ambiguous'",
        ).fetchone()
        assert conn.execute(
            "SELECT state FROM communication_inbound_reviews WHERE event_id = ?", (ambiguous_event["id"],),
        ).fetchone()["state"] == "context_review"
        assert conn.execute(
            "SELECT 1 FROM communication_candidates WHERE event_id = ?", (ambiguous_event["id"],),
        ).fetchone() is None
        assert {
            row["status"]
            for row in conn.execute("SELECT status FROM communication_interaction_runs").fetchall()
        } == {"dispatched"}
        # Exact provider reply correlation resolves the intended run even while
        # both prompts remain open. Endpoint history alone is never authority.
        resolved = _inbound(
            client, provider, "webhook-signal", message_id="inbound-signal",
            text="SUBMIT_EVIDENCE", reply_to_message_id=first_prompt["provider_message_id"],
        )
        signal_candidate = client.get("/api/v1/communications/inbox").json()["candidates"][-1]
        assert resolved.status_code == 200
        signal_template = conn.execute("SELECT id, version FROM signal_templates WHERE name = 'crop_exception'").fetchone()
        invalid = client.post(
            "/api/v1/communications/candidates/{}/accept".format(signal_candidate["id"]),
            json={"reviewer_id": seed["manager_id"], "signal_template_id": signal_template["id"], "signal_template_version": signal_template["version"], "signal_values": {"severity": "high"}},
        )
        assert invalid.status_code == 422
        assert conn.execute("SELECT count(*) FROM field_signals").fetchone()[0] == 0
        retained_evidence = retain_evidence(conn, b"reviewed image bytes", "image/jpeg", created_by_person_id=seed["operator_id"])
        unlinked = client.post(
            "/api/v1/communications/candidates/{}/accept".format(signal_candidate["id"]),
            json={"reviewer_id": seed["manager_id"], "signal_template_id": signal_template["id"], "signal_template_version": signal_template["version"], "signal_values": {"severity": "high", "photo_url": "reviewed-in-app"}, "evidence_artifact_id": retained_evidence.id},
        )
        assert unlinked.status_code == 422
        attachment_id = json.loads(conn.execute("SELECT draft_json FROM communication_candidates WHERE id = ?", (signal_candidate["id"],)).fetchone()[0])["attachment_ids"][0]
        retained_id = retain_inbound_attachment(conn, attachment_id, b"reviewed message image", "image/jpeg", str(tmp_path / "evidence"))
        accepted = client.post(
            "/api/v1/communications/candidates/{}/accept".format(signal_candidate["id"]),
            json={"reviewer_id": seed["manager_id"], "signal_template_id": signal_template["id"], "signal_template_version": signal_template["version"], "signal_values": {"severity": "high", "photo_url": "reviewed-in-app"}, "evidence_artifact_id": retained_id},
        )
        assert accepted.status_code == 200
        assert accepted.json()["accepted_record_type"] == "field_signal"
        assert conn.execute("SELECT count(*) FROM field_signals").fetchone()[0] == 1


def test_admin_communications_paths_redact_endpoints_and_publish_templates(tmp_path):
    provider = FakeLoopMessageProvider()
    app = create_app(str(tmp_path / "admin.db"), communication_provider=provider, manager_api_token="test-manager-token", communication_receipt_key="test-receipt-key")
    with TestClient(app, headers={"X-FFL-Manager-Token": "test-manager-token"}) as client:
        seed = seed_pilot(app.state.conn)
        app.state.manager_person_id = seed["manager_id"]
        endpoint = client.post(
            "/api/v1/communication-endpoints",
            json={"person_id": seed["operator_id"], "provider": "loopmessage", "address": "+15550000002", "locale": "hi-IN"},
        )
        assert endpoint.status_code == 201
        assert endpoint.json()["address_last4"] == "0002"
        assert "address" not in endpoint.json()
        consent = client.post(
            "/api/v1/communication-endpoints/{}/consents".format(endpoint.json()["id"]),
            json={"purpose": "work_prompt", "evidence": "signed pilot consent"},
        )
        assert consent.json()["status"] == "active"
        draft = client.post(
            "/api/v1/communication-templates",
            json={"template_key": "daily_check", "version": 1, "locale": "hi-IN", "purpose": "work_prompt", "body": "Daily check"},
        )
        assert draft.json()["status"] == "draft"
        published = client.post(
            "/api/v1/communication-templates/{}/publish".format(draft.json()["id"]),
        )
        assert published.json()["status"] == "published"


def test_loopmessage_adapter_builds_documented_payload_without_a_network_call():
    provider = LoopMessageProvider(
        "organization-key", "webhook-token", "sender-1", whatsapp_channel_enabled=True,
        whatsapp_capability_proof="sandbox-verified", whatsapp_capability_proof_ref="test-sandbox-proof",
    )
    payload = provider.build_send_payload("+15550000001", "FFL work prompt", None, "prompt-1")

    assert provider.verify_webhook("webhook-token")
    assert not provider.verify_webhook("wrong")
    assert payload == {
        "contact": "+15550000001", "text": "FFL work prompt", "passthrough": "ffl:prompt-1",
        "channel": "whatsapp", "sender": "sender-1",
    }
    assert not LoopMessageProvider(
        "organization-key", None, "sender-1", whatsapp_channel_enabled=True,
        whatsapp_capability_proof="sandbox-verified", whatsapp_capability_proof_ref="test-sandbox-proof",
    ).whatsapp_capability_enabled
    with pytest.raises(RuntimeError, match="validated WhatsApp capability"):
        LoopMessageProvider("key", "token", whatsapp_channel_enabled=True).build_send_payload(
            "+15550000001", "prompt", None, "id"
        )


def test_webhook_receipt_recovers_after_crash_and_replay_creates_one_candidate_and_attachment(tmp_path):
    for client, conn, provider, seed, work, endpoint, _consent, template in _setup(tmp_path):
        _send_prompt(client, work, endpoint, template, seed)
        payload = {
            "event": "message_inbound", "contact": "+15550000001", "text": "REPORT_DEVIATION",
            "message_type": "attachments", "attachments": ["https://private.example.invalid/photo.jpg"],
            "message_id": "crash-inbound", "webhook_id": "crash-receipt-1", "api_version": "1.0", "sender": "fake-whatsapp-sender",
        }
        accepted = client.post("/api/v1/communications/loopmessage/webhook", json=payload, headers={"Authorization": provider.webhook_authorization})
        assert accepted.status_code == 200
        assert conn.execute("SELECT count(*) FROM communication_candidates").fetchone()[0] == 0
        assert "REPORT_DEVIATION" not in conn.execute("SELECT ciphertext FROM communication_receipts").fetchone()[0]
        assert process_pending_communications(conn, provider, "test-receipt-key", crash_after_receipt=True) == 0
        receipt = conn.execute("SELECT status, attempts FROM communication_receipts").fetchone()
        assert tuple(receipt) == ("retryable", 1)

        replay = client.post("/api/v1/communications/loopmessage/webhook", json=payload, headers={"Authorization": provider.webhook_authorization})
        assert replay.json()["status"] == "duplicate"
        assert conn.execute("SELECT status FROM communication_receipts").fetchone()[0] == "queued"
        assert process_pending_communications(conn, provider, "test-receipt-key") == 1
        assert conn.execute("SELECT count(*) FROM communication_candidates").fetchone()[0] == 0
        event = conn.execute(
            "SELECT id FROM communication_events WHERE provider_event_id = 'crash-receipt-1'",
        ).fetchone()
        assert conn.execute(
            "SELECT state FROM communication_inbound_reviews WHERE event_id = ?", (event["id"],),
        ).fetchone()["state"] == "context_review"
        assert conn.execute("SELECT count(*) FROM communication_attachments").fetchone()[0] == 1
        processed_replay = client.post("/api/v1/communications/loopmessage/webhook", json=payload, headers={"Authorization": provider.webhook_authorization})
        assert processed_replay.json()["status"] == "duplicate"
        assert process_pending_communications(conn, provider, "test-receipt-key") == 0
        assert conn.execute("SELECT count(*) FROM communication_candidates").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM communication_attachments").fetchone()[0] == 1


def test_legacy_c5_raw_communications_migration_rebuilds_children_without_raw_payloads(tmp_path):
    conn = sqlite3.connect(str(tmp_path / "legacy-c5.db"))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    create_schema(conn)
    conn.executescript("""
        CREATE TABLE communication_events (
            id TEXT PRIMARY KEY, provider TEXT NOT NULL, provider_event_id TEXT NOT NULL,
            provider_message_id TEXT, event_type TEXT NOT NULL, contact_address TEXT NOT NULL,
            endpoint_id TEXT, payload_json TEXT NOT NULL, status TEXT NOT NULL,
            received_at TEXT NOT NULL, UNIQUE(provider, provider_event_id)
        );
        CREATE INDEX idx_communication_events_contact ON communication_events(provider, contact_address);
        CREATE TABLE communication_attachments (
            id TEXT PRIMARY KEY, event_id TEXT NOT NULL REFERENCES communication_events(id),
            source_url TEXT NOT NULL, media_type TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL
        );
        CREATE TABLE communication_candidates (
            id TEXT PRIMARY KEY, event_id TEXT NOT NULL UNIQUE REFERENCES communication_events(id),
            prompt_id TEXT, allocation_id TEXT, work_item_id TEXT, endpoint_id TEXT,
            kind TEXT NOT NULL, status TEXT NOT NULL, draft_json TEXT NOT NULL,
            accepted_record_type TEXT, accepted_record_id TEXT, reviewed_by_person_id TEXT,
            reviewed_at TEXT, created_at TEXT NOT NULL
        );
        INSERT INTO communication_events VALUES
            ('legacy-event', 'loopmessage', 'legacy-webhook', 'legacy-message', 'message_inbound',
             '+15550000001', NULL, '{"text":"private field report"}', 'received', '2026-07-10T00:00:00+00:00');
        INSERT INTO communication_attachments VALUES
            ('legacy-attachment', 'legacy-event', 'https://private.example.invalid/photo.jpg', 'image/jpeg', 'pending_fetch', '2026-07-10T00:00:00+00:00');
        INSERT INTO communication_candidates VALUES
            ('legacy-candidate', 'legacy-event', NULL, NULL, NULL, NULL, 'signal', 'review',
             '{"text":"private field report"}', NULL, NULL, NULL, NULL, '2026-07-10T00:00:00+00:00');
    """)
    conn.commit()

    persistence.create_communications_schema(conn)

    event = conn.execute("SELECT * FROM communication_events WHERE id = 'legacy-event'").fetchone()
    assert event["status"] == "quarantined"
    assert "payload_json" not in {row["name"] for row in conn.execute("PRAGMA table_info(communication_events)")}
    assert "private field report" not in event["envelope_json"]
    attachment = conn.execute("SELECT * FROM communication_attachments WHERE id = 'legacy-attachment'").fetchone()
    assert attachment["status"] == "unavailable"
    assert "private.example" not in attachment["source_reference"]
    candidate = conn.execute("SELECT draft_json FROM communication_candidates WHERE id = 'legacy-candidate'").fetchone()
    assert json.loads(candidate[0])["content_redacted"] is True
    assert conn.execute("SELECT count(*) FROM communication_quarantines").fetchone()[0] == 1
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    assert conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'index' AND name = 'idx_communication_events_contact'").fetchone() is not None
    conn.close()


def test_previous_c5_security_schema_upgrades_additive_tables_and_columns_without_stranding_rows(tmp_path):
    conn = sqlite3.connect(str(tmp_path / "previous-c5.db"))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    create_schema(conn)
    seed = seed_pilot(conn)
    conn.executescript("""
        CREATE TABLE communication_endpoints (
            id TEXT PRIMARY KEY, person_id TEXT NOT NULL REFERENCES people(id), provider TEXT NOT NULL,
            address TEXT NOT NULL, locale TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL,
            UNIQUE(provider, address)
        );
        CREATE TABLE communication_consents (
            id TEXT PRIMARY KEY, endpoint_id TEXT NOT NULL REFERENCES communication_endpoints(id),
            purpose TEXT NOT NULL, status TEXT NOT NULL, granted_at TEXT NOT NULL, revoked_at TEXT,
            evidence TEXT NOT NULL, UNIQUE(endpoint_id, purpose)
        );
        CREATE TABLE communication_templates (
            id TEXT PRIMARY KEY, template_key TEXT NOT NULL, version INTEGER NOT NULL, locale TEXT NOT NULL,
            purpose TEXT NOT NULL, body TEXT NOT NULL, status TEXT NOT NULL,
            owner_id TEXT NOT NULL REFERENCES people(id), created_at TEXT NOT NULL,
            UNIQUE(template_key, version, locale)
        );
        CREATE TABLE communication_prompts (
            id TEXT PRIMARY KEY, work_item_id TEXT NOT NULL REFERENCES work_items(id),
            allocation_id TEXT NOT NULL REFERENCES crop_allocations(id),
            endpoint_id TEXT NOT NULL REFERENCES communication_endpoints(id),
            template_id TEXT NOT NULL REFERENCES communication_templates(id),
            initiated_by_person_id TEXT NOT NULL REFERENCES people(id), idempotency_key TEXT NOT NULL UNIQUE,
            provider_message_id TEXT UNIQUE, status TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );
        CREATE TABLE communication_events (
            id TEXT PRIMARY KEY, provider TEXT NOT NULL, provider_event_id TEXT NOT NULL,
            provider_message_id TEXT, event_type TEXT NOT NULL, contact_fingerprint TEXT NOT NULL,
            endpoint_id TEXT REFERENCES communication_endpoints(id), envelope_json TEXT NOT NULL,
            status TEXT NOT NULL, received_at TEXT NOT NULL, UNIQUE(provider, provider_event_id)
        );
        CREATE TABLE communication_attachments (
            id TEXT PRIMARY KEY, event_id TEXT NOT NULL REFERENCES communication_events(id),
            source_reference TEXT NOT NULL, media_type TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL
        );
        CREATE TABLE communication_candidates (
            id TEXT PRIMARY KEY, event_id TEXT NOT NULL UNIQUE REFERENCES communication_events(id),
            prompt_id TEXT REFERENCES communication_prompts(id), allocation_id TEXT REFERENCES crop_allocations(id),
            work_item_id TEXT REFERENCES work_items(id), endpoint_id TEXT REFERENCES communication_endpoints(id),
            kind TEXT NOT NULL, status TEXT NOT NULL, draft_json TEXT NOT NULL, accepted_record_type TEXT,
            accepted_record_id TEXT, reviewed_by_person_id TEXT REFERENCES people(id), reviewed_at TEXT,
            created_at TEXT NOT NULL
        );
    """)
    now = "2026-07-10T00:00:00+00:00"
    conn.execute("INSERT INTO communication_endpoints VALUES (?, ?, ?, ?, ?, ?, ?)", ("c5-endpoint", seed["operator_id"], "loopmessage", "+15550000001", "hi-IN", "active", now))
    conn.execute("INSERT INTO communication_templates VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", ("c5-template", "check", 1, "hi-IN", "work_prompt", "check", "published", seed["manager_id"], now))
    work = create_work_item(conn, seed["allocation_id"], "c5 work", seed["operator_id"], now, initial_status="planned")
    conn.execute("INSERT INTO communication_prompts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", ("c5-prompt", work.id, seed["allocation_id"], "c5-endpoint", "c5-template", seed["manager_id"], "c5-idempotency", "c5-message", "accepted", now, now))
    conn.execute("INSERT INTO communication_events VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", ("c5-event", "loopmessage", "c5-webhook", "c5-message", "message_delivered", "redacted", "c5-endpoint", '{"message_type":"text"}', "processed", now))
    conn.commit()

    persistence.create_communications_schema(conn)

    assert conn.execute("SELECT id FROM communication_prompts WHERE id = 'c5-prompt'").fetchone()[0] == "c5-prompt"
    assert conn.execute("SELECT id FROM communication_events WHERE id = 'c5-event'").fetchone()[0] == "c5-event"
    assert {row["name"] for row in conn.execute("PRAGMA table_info(communication_prompts)")} >= {"idempotency_key", "logical_action_key"}
    assert {row["name"] for row in conn.execute("PRAGMA table_info(communication_templates)")} >= {"provider_template_id", "provider_approval_state"}
    assert conn.execute("SELECT 1 FROM communication_deliveries LIMIT 1").fetchone() is None
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    conn.close()


def test_private_worker_processes_receipts_and_retains_media_with_count_only_alerts(tmp_path):
    for client, conn, provider, _seed, work, _endpoint, _consent, _template in _setup(tmp_path):
        source_url = "https://evidence.example.invalid/worker-photo.jpg"
        provider.attachments[source_url] = AttachmentContent(b"worker-retained-photo", "image/jpeg")
        accepted = client.post(
            "/api/v1/communications/loopmessage/webhook",
            json={"event": "message_inbound", "contact": "+15550000001", "text": "field photo",
                  "message_type": "attachments", "attachments": [source_url], "message_id": "worker-inbound",
                  "webhook_id": "worker-receipt", "api_version": "1.0", "sender": "fake-whatsapp-sender"},
            headers={"Authorization": provider.webhook_authorization},
        )
        assert accepted.status_code == 200
        alerts = []
        result = run_once(conn, provider, "test-receipt-key", alerts.append)
        assert result["receipts_processed"] == 1
        assert result["media_retained"] == 1
        assert alerts == []
        attachment = conn.execute("SELECT status FROM communication_attachments").fetchone()
        assert attachment["status"] == "retained"
        assert conn.execute("SELECT count(*) FROM communication_evidence_links").fetchone()[0] == 1
        assert repository.get_work_item(conn, work.id).status == "planned"


def test_private_worker_requires_context_token_key_before_scheduling(ffl_db, monkeypatch):
    persistence.create_communications_schema(ffl_db)
    monkeypatch.delenv("FFL_COMMUNICATION_CONTEXT_TOKEN_KEY")

    with pytest.raises(ValueError, match="CONTEXT_TOKEN_KEY"):
        run_once(ffl_db, FakeLoopMessageProvider(), "test-receipt-key")

    assert ffl_db.execute(
        "SELECT COUNT(*) AS count FROM communication_workflow_runs",
    ).fetchone()["count"] == 0


def test_private_worker_alerts_without_provider_content_when_media_is_terminal(tmp_path):
    for client, conn, provider, _seed, _work, _endpoint, _consent, _template in _setup(tmp_path):
        source_url = "https://evidence.example.invalid/not-allowed.bin"
        provider.attachments[source_url] = AttachmentContent(b"not evidence", "application/octet-stream")
        client.post(
            "/api/v1/communications/loopmessage/webhook",
            json={"event": "message_inbound", "contact": "+15550000001", "text": "private report",
                  "message_type": "attachments", "attachments": [source_url], "message_id": "terminal-inbound",
                  "webhook_id": "terminal-receipt", "sender": "fake-whatsapp-sender"},
            headers={"Authorization": provider.webhook_authorization},
        )
        alerts = []
        result = run_once(conn, provider, "test-receipt-key", alerts.append)
        assert result["media_failed"] == 1
        assert len(alerts) == 1
        rendered = json.dumps(alerts[0])
        assert "private report" not in rendered
        assert "evidence.example" not in rendered
        assert "contact" not in rendered


def test_outbound_crash_reconciles_without_resending_and_passthrough_recovers_message_id(tmp_path):
    for client, conn, provider, seed, work, endpoint, _consent, template in _setup(tmp_path):
        provider.crash_after_accept = True
        with pytest.raises(KeyboardInterrupt):
            send_work_prompt(conn, provider, work.id, endpoint["id"], template["id"], seed["manager_id"], "crash:" + work.id)
        prompt = conn.execute("SELECT * FROM communication_prompts").fetchone()
        assert prompt["status"] == "pending"
        assert len(provider.sent) == 1
        assert provider.sent[0]["passthrough"] != prompt["id"]

        provider.crash_after_accept = False
        assert reconcile_outbound_messages(conn, provider) == 1
        assert conn.execute("SELECT status FROM communication_prompts WHERE id = ?", (prompt["id"],)).fetchone()[0] == "unknown"
        assert conn.execute("SELECT count(*) FROM communication_deliveries WHERE status = 'unknown'").fetchone()[0] == 1
        assert len(provider.sent) == 1

        delivered = client.post(
            "/api/v1/communications/loopmessage/webhook",
            json={"event": "message_delivered", "contact": "+15550000001", "text": "",
                  "message_id": "fake-message-1", "passthrough": provider.sent[0]["passthrough"],
                  "webhook_id": "crash-delivered", "sender": "fake-whatsapp-sender"},
            headers={"Authorization": provider.webhook_authorization},
        )
        assert delivered.status_code == 200
        assert process_pending_communications(conn, provider, "test-receipt-key") == 1
        repaired = conn.execute("SELECT * FROM communication_prompts WHERE id = ?", (prompt["id"],)).fetchone()
        assert repaired["status"] == "delivered"
        assert repaired["provider_message_id"] == "fake-message-1"
        assert len(provider.sent) == 1


def test_outbound_unknown_with_message_id_uses_status_lookup_without_a_resend(tmp_path):
    for client, conn, provider, seed, work, endpoint, _consent, template in _setup(tmp_path):
        prompt = _send_prompt(client, work, endpoint, template, seed)
        persistence.update_prompt(conn, prompt["id"], "unknown")
        provider.statuses[prompt["provider_message_id"]] = MessageStatus(prompt["provider_message_id"], "delivered")
        assert reconcile_outbound_messages(conn, provider) == 1
        assert conn.execute("SELECT status FROM communication_prompts WHERE id = ?", (prompt["id"],)).fetchone()[0] == "delivered"
        assert len(provider.sent) == 1
        assert conn.execute("SELECT count(*) FROM communication_reconciliations WHERE outcome = 'reconciled'").fetchone()[0] == 1


def test_legacy_prompt_reconciliation_treats_a_different_status_message_as_unavailable(tmp_path):
    for client, conn, provider, seed, work, endpoint, _consent, template in _setup(tmp_path):
        prompt = _send_prompt(client, work, endpoint, template, seed)
        persistence.update_prompt(conn, prompt["id"], "unknown")
        provider.get_message_status = lambda _requested_id: MessageStatus(
            "different-message", "delivered",
        )

        assert reconcile_outbound_messages(conn, provider) == 0
        stored = conn.execute(
            "SELECT status, provider_message_id FROM communication_prompts WHERE id = ?",
            (prompt["id"],),
        ).fetchone()
        assert stored["status"] == "unknown"
        assert stored["provider_message_id"] == prompt["provider_message_id"]
        reconciliation = conn.execute(
            "SELECT outcome, provider_message_id FROM communication_reconciliations WHERE prompt_id = ?",
            (prompt["id"],),
        ).fetchone()
        assert reconciliation["outcome"] == "lookup_unavailable"
        assert reconciliation["provider_message_id"] == prompt["provider_message_id"]
        assert len(provider.sent) == 1


def test_ambiguous_send_after_provider_acceptance_never_resends_the_logical_prompt(tmp_path):
    for client, conn, provider, seed, work, endpoint, _consent, template in _setup(tmp_path):
        provider.ambiguous_after_accept = True
        prompt = _send_prompt(client, work, endpoint, template, seed)
        assert prompt["status"] == "unknown"
        assert len(provider.sent) == 1

        replayed = _send_prompt(client, work, endpoint, template, seed)
        assert replayed["id"] == prompt["id"]
        assert replayed["status"] == "unknown"
        assert len(provider.sent) == 1

        provider.ambiguous_after_accept = False
        assert reconcile_outbound_messages(conn, provider) == 1
        assert len(provider.sent) == 1
        assert conn.execute("SELECT count(*) FROM communication_deliveries WHERE status = 'unknown'").fetchone()[0] >= 1


def test_work_prompt_requires_ordinary_proof_but_not_a_provider_template(tmp_path):
    for client, conn, provider, seed, work, endpoint, _consent, template in _setup(tmp_path):
        # An operator cannot make the enabled flag sufficient by itself.
        provider.whatsapp_capability_proof = None
        unproven = client.post(
            "/api/v1/work-items/{}/communication-prompts".format(work.id),
            json={"endpoint_id": endpoint["id"], "template_id": template["id"],
                  "idempotency_key": "unproven:" + work.id},
        )
        assert unproven.status_code == 422
        assert "capability" in unproven.json()["detail"]
        assert len(provider.sent) == 0

        provider.whatsapp_capability_proof = "sandbox-verified"
        provider.ordinary_proactive_proof = "conversation-window-proven"
        provider.ordinary_proactive_proof_ref = "reviewed-proof-1"
        missing_provider_template = persistence.create_template(
            conn, "missing_provider_template", 1, "hi-IN", "work_prompt", "Check field.", seed["manager_id"],
        )
        missing_provider_template = persistence.publish_template(conn, missing_provider_template["id"], seed["manager_id"])
        ordinary = client.post(
            "/api/v1/work-items/{}/communication-prompts".format(work.id),
            json={"endpoint_id": endpoint["id"], "template_id": missing_provider_template["id"],
                  "idempotency_key": "unapproved:" + work.id},
        )
        assert ordinary.status_code == 201
        assert ordinary.json()["status"] == "accepted"
        assert provider.sent[0]["text"] == "Check field."


def test_inbound_requires_proven_whatsapp_capability_and_exact_configured_sender(tmp_path):
    for client, conn, provider, _seed, _work, _endpoint, _consent, _template in _setup(tmp_path):
        exact_sender = client.post(
            "/api/v1/communications/loopmessage/webhook",
            json={"event": "message_inbound", "contact": "+15550000001", "text": "report",
                  "message_id": "exact-sender", "webhook_id": "exact-sender-event", "sender": provider.sender_id},
            headers={"Authorization": provider.webhook_authorization},
        )
        assert exact_sender.status_code == 200
        assert exact_sender.json()["status"] == "accepted"
        provider.whatsapp_capability_proof = None
        assert process_pending_communications(conn, provider, "test-receipt-key") == 0
        assert conn.execute("SELECT count(*) FROM communication_candidates").fetchone()[0] == 0
        provider.whatsapp_capability_proof = "sandbox-verified"
        assert process_pending_communications(conn, provider, "test-receipt-key") == 1
        envelope = conn.execute("SELECT envelope_json FROM communication_events").fetchone()["envelope_json"]
        assert json.loads(envelope)["sender_fingerprint"]
        assert provider.sender_id not in envelope
        assert provider.sender_id not in json.dumps(client.get("/api/v1/communications/inbox").json())

        missing_sender = client.post(
            "/api/v1/communications/loopmessage/webhook",
            json={"event": "message_inbound", "contact": "+15550000001", "text": "report",
                  "message_id": "missing-sender", "webhook_id": "missing-sender-event"},
            headers={"Authorization": provider.webhook_authorization},
        )
        assert missing_sender.status_code == 200
        assert missing_sender.json()["status"] == "quarantined"
        assert conn.execute("SELECT count(*) FROM communication_events").fetchone()[0] == 1

        mismatched_sender = client.post(
            "/api/v1/communications/loopmessage/webhook",
            json={"event": "message_inbound", "contact": "+15550000001", "text": "report",
                  "message_id": "mismatched-sender", "webhook_id": "mismatched-sender-event", "sender": "other-sender"},
            headers={"Authorization": provider.webhook_authorization},
        )
        assert mismatched_sender.status_code == 200
        assert mismatched_sender.json()["status"] == "quarantined"
        assert conn.execute("SELECT count(*) FROM communication_events").fetchone()[0] == 1

        non_whatsapp = client.post(
            "/api/v1/communications/loopmessage/webhook",
            json={"event": "message_inbound", "contact": "+15550000001", "text": "report",
                  "message_id": "other-channel", "webhook_id": "other-channel-event", "channel": "imessage",
                  "sender": provider.sender_id},
            headers={"Authorization": provider.webhook_authorization},
        )
        assert non_whatsapp.status_code == 200
        assert non_whatsapp.json()["status"] == "quarantined"
        assert conn.execute("SELECT count(*) FROM communication_events").fetchone()[0] == 1

        provider.whatsapp_capability_proof = None
        unproven = client.post(
            "/api/v1/communications/loopmessage/webhook",
            json={"event": "message_inbound", "contact": "+15550000001", "text": "report",
                  "message_id": "unproven", "webhook_id": "unproven-event", "sender": provider.sender_id},
            headers={"Authorization": provider.webhook_authorization},
        )
        assert unproven.status_code == 200
        assert unproven.json()["status"] == "quarantined"
        assert conn.execute("SELECT count(*) FROM communication_events").fetchone()[0] == 1


def test_healthy_receipt_claim_cannot_be_stolen_by_replay_or_competing_worker(tmp_path):
    for client, conn, provider, _seed, _work, _endpoint, _consent, _template in _setup(tmp_path):
        payload = {"event": "message_inbound", "contact": "+15550000001", "text": "claimed",
                   "message_type": "text", "message_id": "claimed-inbound", "webhook_id": "claimed-receipt",
                   "sender": "fake-whatsapp-sender"}
        accepted = client.post("/api/v1/communications/loopmessage/webhook", json=payload, headers={"Authorization": provider.webhook_authorization})
        event_id = accepted.json()["event_id"]
        claim = persistence.claim_receipt(conn, event_id, "2100-01-01T00:00:00+00:00")
        assert claim is not None
        assert persistence.claim_receipt(conn, event_id, "2100-01-01T00:01:00+00:00") is None
        replay = client.post("/api/v1/communications/loopmessage/webhook", json=payload, headers={"Authorization": provider.webhook_authorization})
        assert replay.json()["status"] == "duplicate"
        receipt = conn.execute("SELECT status, claim_token FROM communication_receipts WHERE event_id = ?", (event_id,)).fetchone()
        assert tuple(receipt) == ("processing", claim)
        assert process_pending_communications(conn, provider, "test-receipt-key") == 0

        conn.execute("UPDATE communication_receipts SET lease_expires_at = ? WHERE event_id = ?", ("2000-01-01T00:00:00+00:00", event_id))
        conn.commit()
        expired_replay = client.post("/api/v1/communications/loopmessage/webhook", json=payload, headers={"Authorization": provider.webhook_authorization})
        assert expired_replay.json()["status"] == "duplicate"
        assert conn.execute("SELECT status FROM communication_receipts WHERE event_id = ?", (event_id,)).fetchone()[0] == "queued"
        assert process_pending_communications(conn, provider, "test-receipt-key") == 1


def test_synchronous_loopmessage_opt_out_revokes_consent_and_adapter_parses_error_before_raise(tmp_path):
    class RejectedResponse:
        status_code = 400
        is_success = False

        def json(self):
            return {"success": False, "error_code": 500}

    with pytest.raises(ProviderRejectedError) as rejected:
        LoopMessageProvider(
            "organization-key", "webhook-token", "sender-1", whatsapp_channel_enabled=True,
            whatsapp_capability_proof="sandbox-verified", whatsapp_capability_proof_ref="test-sandbox-proof",
            api_client=LoopMessageApiClient(
                "organization-key", request=lambda *args, **kwargs: RejectedResponse(),
            ),
        ).send_message("+15550000001", "prompt", None, "passthrough")
    assert rejected.value.error_code == 500

    for client, conn, provider, seed, work, endpoint, _consent, template in _setup(tmp_path):
        provider.synchronous_error_code = 500
        rejected_prompt = _send_prompt(client, work, endpoint, template, seed)
        assert rejected_prompt["status"] == "failed"
        assert persistence.has_active_consent(conn, endpoint["id"], "work_prompt") is False
        assert len(provider.sent) == 0


def test_loopmessage_http_5xx_is_ambiguous_and_not_a_rejection():
    class AmbiguousResponse:
        status_code = 503
        is_success = False

        def json(self):
            return {"success": False, "error_code": 500}

    provider = LoopMessageProvider(
        "organization-key", "webhook-token", "sender-1", whatsapp_channel_enabled=True,
        whatsapp_capability_proof="sandbox-verified", whatsapp_capability_proof_ref="test-sandbox-proof",
        api_client=LoopMessageApiClient(
            "organization-key", request=lambda *args, **kwargs: AmbiguousResponse(),
        ),
    )
    with pytest.raises(ProviderAmbiguousError):
        provider.send_message("+15550000001", "prompt", None, "passthrough")


def test_loopmessage_rejects_group_messages_and_unattributed_reactions():
    provider = LoopMessageProvider(
        "organization-key", "webhook-token", "sender-1", whatsapp_channel_enabled=True,
        whatsapp_capability_proof="sandbox-verified", whatsapp_capability_proof_ref="test-sandbox-proof",
    )
    base = {
        "channel": "whatsapp", "contact": "+15550000001", "webhook_id": "reaction-webhook",
        "message_id": "reaction-message", "event": "message_reaction",
    }
    with pytest.raises(ValueError, match="requires sender"):
        provider.normalize_webhook(base)
    with pytest.raises(ValueError, match="group messages"):
        provider.normalize_webhook({**base, "sender": "sender-1", "group": {"id": "group-1"}})


def test_manager_candidate_detail_is_narrow_redacted_and_not_an_archive(tmp_path):
    for client, conn, provider, seed, work, _endpoint, _consent, _template in _setup(tmp_path):
        prompt = _send_prompt(client, work, _endpoint, _template, seed)
        _inbound(
            client, provider, "detail-event", text="REPORT_DEVIATION",
            reply_to_message_id=prompt["provider_message_id"],
        )
        candidate_id = client.get("/api/v1/communications/inbox").json()["candidates"][0]["id"]
        denied = client.get("/api/v1/communications/candidates/{}".format(candidate_id), headers={"X-FFL-Manager-Token": "wrong"})
        assert denied.status_code == 403
        detail = client.get("/api/v1/communications/candidates/{}".format(candidate_id))
        assert detail.status_code == 200
        body = detail.json()
        assert body["context"]["reported_intent"] == "report_deviation"
        assert body["context"]["reported_summary"] == "field_deviation_reported"
        assert "REPORT_DEVIATION" not in json.dumps(body)
        assert body["endpoint"]["address_last4"] == "0001"
        assert "address" not in body["endpoint"]
        assert "draft_json" not in json.dumps(body)
        assert "source_reference" not in json.dumps(body)
        assert "ciphertext" not in json.dumps(body)
        rejected = client.post("/api/v1/communications/candidates/{}/reject".format(candidate_id))
        assert rejected.status_code == 200
        assert client.get("/api/v1/communications/candidates/{}".format(candidate_id)).status_code == 404


def test_portal_manager_cannot_read_or_mutate_another_portals_communications(tmp_path, monkeypatch):
    for client, conn, provider, seed, work, endpoint, _consent, template in _setup(tmp_path):
        prompt = _send_prompt(client, work, endpoint, template, seed)
        _inbound(
            client, provider, "tenant-isolation-event", text="REPORT_DEVIATION",
            reply_to_message_id=prompt["provider_message_id"],
        )
        candidate_id = client.get("/api/v1/communications/inbox").json()["candidates"][0]["id"]
        conn.execute(
            "INSERT INTO customer_portals VALUES (?, ?, ?, ?, 'active', ?)",
            ("other-portal", "other-portal", "Other Portal", "other.example.test", "2026-08-11T12:00:00+00:00"),
        )
        conn.commit()

        monkeypatch.setattr(
            routes_module, "active_portal_principal",
            lambda request: SimpleNamespace(portal_id="other-portal"),
        )
        assert client.get("/api/v1/communications/inbox").json()["candidates"] == []
        assert client.get("/api/v1/communications/health").json()["review_required_count"] == 0
        assert client.get("/api/v1/communications/candidates/{}".format(candidate_id)).status_code == 404
        assert client.post("/api/v1/communications/candidates/{}/reject".format(candidate_id)).status_code == 404
        assert client.post("/api/v1/communications/prompts/{}/no-response".format(prompt["id"])).status_code == 404
        assert client.post(
            "/api/v1/communication-endpoints",
            json={
                "person_id": seed["operator_id"], "provider": "loopmessage",
                "address": "+15550109999", "locale": "hi-IN",
            },
        ).status_code == 404
        assert conn.execute(
            "SELECT status FROM communication_candidates WHERE id = ?", (candidate_id,),
        ).fetchone()["status"] == "review"

        monkeypatch.setattr(
            routes_module, "active_portal_principal",
            lambda request: SimpleNamespace(portal_id="legacy-prompt-portal"),
        )
        visible = client.get("/api/v1/communications/inbox").json()["candidates"]
        assert [item["id"] for item in visible] == [candidate_id]
        assert client.get("/api/v1/communications/health").json()["review_required_count"] == 1
        assert client.get("/api/v1/communications/candidates/{}".format(candidate_id)).status_code == 200
        assert client.post("/api/v1/communications/candidates/{}/reject".format(candidate_id)).status_code == 200
