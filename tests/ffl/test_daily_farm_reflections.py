from datetime import datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from ffl.app import create_app
from ffl.communications import persistence
from ffl.communications.communication_interpreter import (
    InterpretationRequest, InterpretationResult, validate_interpretation,
)
from ffl.communications.fake import FakeLoopMessageProvider
from ffl.communications.inbound import process_inbound_event
from ffl.communications.interactions import record_interaction_dispatch
from ffl.communications.loopmessage import LoopMessageProvider
from ffl.communications.ports import SenderDetails, SendResult
from ffl.communications.reflections import (
    farm_reflection_timeline,
    publish_daily_reflection_workflow,
    schedule_due_daily_reflections,
)
from ffl.communications.worker import run_once
from ffl.persistence import repository
from ffl.portal_auth import VerifiedPhone


class _JourneyPhoneProvider:
    """Minimal OTP boundary for the authenticated portal-route assertion."""

    configured = True
    delivery_channel = "whatsapp"

    def request_code(self, phone_e164):
        self.requested_phone = phone_e164

    def verify_code(self, phone_e164, code):
        assert code == "123456"
        subject = {
            "+15550100001": "daily-admin",
            "+15550100003": "daily-field-worker",
        }[phone_e164]
        return VerifiedPhone(auth_subject=subject, phone_e164=phone_e164)


class _JourneyLoopMessageClient:
    """In-process HTTP boundary for the production provider, never a provider substitute."""

    def __init__(self):
        self.sent = []

    def send_message(self, request):
        self.sent.append(request)
        return SendResult("journey-confirmation-message", "accepted")

    def get_sender_details(self, sender_id):
        return SenderDetails(sender_id, "active", "active")

    def get_message_status(self, provider_message_id):
        del provider_message_id
        return None


class _JourneyAttachmentResponse:
    def __init__(self, content, media_type):
        self._content = content
        self.headers = {"content-type": media_type}

    def __enter__(self):
        return self

    def __exit__(self, *unused):
        return False

    def raise_for_status(self):
        return None

    def iter_bytes(self):
        yield self._content


class _MediaOnlyJourneyInterpreter:
    """A deterministic adapter that can see only retained image/audio evidence."""

    enabled = True
    model = "journey-test-model"
    adapter_version = "journey-v1"

    def __init__(self):
        self.requests = []

    def interpret(self, request: InterpretationRequest):
        self.requests.append(request)
        assert request.source_text == ""
        assert request.transcript is None
        assert {item.media_type for item in request.evidence} == {"image/jpeg", "audio/wav"}
        evidence_id = request.evidence[0].evidence_id
        payload = {
            "condition": "watch",
            "support_requested": True,
            "citations": {"condition": [evidence_id], "support_requested": [evidence_id]},
            "uncertainties": [{"code": "diagnosis_not_made", "citations": [evidence_id]}],
        }
        return InterpretationResult(
            validate_interpretation(payload, request), self.model, self.adapter_version,
        )


def _context(conn, crop_allocation):
    persistence.create_communications_schema(conn)
    now = "2026-08-11T00:00:00+00:00"
    admin = repository.create_person(conn, "Daily Reflection Admin", "farm_manager")
    farmer = repository.create_person(conn, "Daily Reflection Farmer", "grower")
    conn.execute(
        "INSERT INTO customer_portals VALUES (?, ?, ?, ?, 'active', ?)",
        ("daily-portal", "daily-portal", "Daily Portal", "daily.example.test", now),
    )
    for person, role, suffix in ((admin, "admin", "1"), (farmer, "farmer", "2")):
        identity_id = "daily-" + role + "-identity"
        conn.execute(
            """INSERT INTO portal_identities
               (id, person_id, phone_e164, auth_subject, identity_status, invited_at,
                verified_at, last_authenticated_at, created_at)
               VALUES (?, ?, ?, ?, 'active', ?, ?, NULL, ?)""",
            (identity_id, person.id, "+1555010000" + suffix, "daily-" + role, now, now, now),
        )
        conn.execute(
            """INSERT INTO portal_memberships
               (id, portal_id, person_id, identity_id, portal_role, membership_status,
                invited_at, activated_at, created_at)
               VALUES (?, 'daily-portal', ?, ?, ?, 'active', ?, ?, ?)""",
            ("daily-" + role + "-membership", person.id, identity_id, role, now, now, now),
        )
    farm = repository.create_farm(
        conn, crop_allocation.operating_unit_id, "Daily Reflection Farm", admin.id,
    )
    repository.assign_field_to_farm(
        conn, farm.id, crop_allocation.operational_block_id, "2026-08-01", admin.id,
    )
    repository.create_person_operating_relationship(
        conn, farmer.id, "crop_allocation", crop_allocation.id, "grower", "2026-08-01",
        reviewed_by_person_id=admin.id,
    )
    conn.commit()
    profile = persistence.create_communication_profile(
        conn, "daily-portal", farmer.id, "en-US", "America/New_York",
    )
    endpoint = persistence.verify_endpoint(
        conn, profile["id"], "loopmessage", "+15550100002", "reviewed pilot roster", admin.id,
    )
    persistence.set_scoped_consent(
        conn, profile["id"], endpoint["id"], "operational_campaign",
        "crop_allocation", crop_allocation.id, True, "signed daily reflection consent", admin.id,
    )
    template = persistence.create_template(
        conn, "daily-reflection", 1, "en-US", "operational_campaign",
        "Daily crop reflection: photo, voice memo, and three questions.", admin.id,
        provider_template_id="daily-reflection-v1", provider_approval_state="approved",
    )
    persistence.publish_template(conn, template["id"], admin.id)
    workflow = publish_daily_reflection_workflow(
        conn, owner_id=admin.id, portal_id="daily-portal", template_id=template["id"],
        local_time="09:00",
    )
    return admin, farmer, farm, profile, endpoint, workflow


def test_daily_reflection_schedules_once_per_local_day(ffl_db, crop_allocation):
    _admin, _farmer, _farm, _profile, _endpoint, workflow = _context(ffl_db, crop_allocation)

    before = schedule_due_daily_reflections(
        ffl_db, datetime(2026, 8, 11, 12, 59, tzinfo=timezone.utc),
    )
    first = schedule_due_daily_reflections(
        ffl_db, datetime(2026, 8, 11, 13, 0, tzinfo=timezone.utc),
    )
    duplicate = schedule_due_daily_reflections(
        ffl_db, datetime(2026, 8, 11, 18, 0, tzinfo=timezone.utc),
    )

    assert before == ()
    assert len(first) == 1
    assert duplicate == ()
    assert first[0].workflow_version_id == workflow.id
    assert first[0].weekly_window == "2026-08-11"
    reflection = ffl_db.execute(
        "SELECT * FROM communication_farm_reflections WHERE workflow_run_id = ?",
        (first[0].id,),
    ).fetchone()
    assert reflection["status"] == "collecting"
    assert reflection["farm_id"]


def test_worker_never_uses_legacy_portal_wide_daily_scheduler(ffl_db, crop_allocation):
    _context(ffl_db, crop_allocation)
    provider = FakeLoopMessageProvider()

    result = run_once(
        ffl_db, provider, "test-receipt-key",
        now=datetime(2026, 8, 11, 13, 0, tzinfo=timezone.utc),
    )

    assert result["daily_reflections_scheduled"] == 0
    assert result["workflows_scheduled"] == 0
    assert ffl_db.execute(
        "SELECT COUNT(*) AS count FROM communication_workflow_runs",
    ).fetchone()["count"] == 0
    assert provider.sent == []


def test_production_webhook_media_stays_unresolved_without_sandbox_reply_correlation(
    tmp_path: Path, monkeypatch,
):
    """Direct media can be retained, but cannot become a linked reflection by guesswork."""
    receipt_key = "journey-receipt-key"
    context_key = "journey-context-key-is-at-least-thirty-two-bytes"
    evidence_dir = tmp_path / "journey-evidence"
    monkeypatch.setenv("FFL_EVIDENCE_DIR", str(evidence_dir))
    monkeypatch.setenv("FFL_COMMUNICATION_CONTEXT_TOKEN_KEY", context_key)
    client = _JourneyLoopMessageClient()
    provider = LoopMessageProvider(
        organization_api_key="journey-organization-key", webhook_authorization="journey-webhook-secret",
        sender_id="journey-whatsapp-sender", whatsapp_channel_enabled=True,
        whatsapp_capability_proof="sandbox-verified", whatsapp_capability_proof_ref="journey-sandbox-proof",
        api_client=client,
    )
    attachments = {
        "https://media.example.invalid/journey-photo": (b"\xff\xd8journey-photo", "image/jpeg"),
        "https://media.example.invalid/journey-audio": (b"RIFFjourney-audio", "audio/wav"),
    }

    def attachment_stream(method, url, **kwargs):
        assert method == "GET"
        assert kwargs["follow_redirects"] is False
        return _JourneyAttachmentResponse(*attachments[url])

    monkeypatch.setattr("ffl.communications.loopmessage._require_public_host", lambda hostname: None)
    monkeypatch.setattr("ffl.communications.loopmessage.httpx.stream", attachment_stream)
    phone_provider = _JourneyPhoneProvider()
    interpreter = _MediaOnlyJourneyInterpreter()
    app = create_app(
        str(tmp_path / "journey.db"), communication_provider=provider,
        communication_receipt_key=receipt_key, communication_context_token_key=context_key,
        manager_api_token="journey-manager-token", portal_auth_provider=phone_provider,
        portal_session_secret="journey-portal-signing-secret",
    )

    with TestClient(app, base_url="https://fortune.agroceo.com") as portal_client:
        unit = repository.create_operating_unit(app.state.conn, "Journey Unit")
        block = repository.create_operational_block(app.state.conn, unit.id, "Journey Block", 5.0)
        season = repository.create_season(
            app.state.conn, unit.id, "Journey Season", "2026-08-01", "2026-12-31",
        )
        allocation = repository.create_crop_allocation(
            app.state.conn, unit.id, block.id, season.id, "Rice", "Journey", 5.0,
        )
        admin, _farmer, farm, _profile, _endpoint, _workflow = _context(
            app.state.conn, allocation,
        )
        field_worker = repository.create_person(app.state.conn, "Daily Reflection Field Worker", "field_operator")
        app.state.conn.execute(
            """INSERT INTO portal_identities
               (id, person_id, phone_e164, auth_subject, identity_status, invited_at,
                verified_at, last_authenticated_at, created_at)
               VALUES ('daily-field-worker-identity', ?, '+15550100003', 'daily-field-worker',
                       'active', '2026-08-11T00:00:00+00:00', '2026-08-11T00:00:00+00:00',
                       NULL, '2026-08-11T00:00:00+00:00')""",
            (field_worker.id,),
        )
        app.state.conn.execute(
            """INSERT INTO portal_memberships
               (id, portal_id, person_id, identity_id, portal_role, membership_status,
                invited_at, activated_at, created_at)
               VALUES ('daily-field-worker-membership', 'daily-portal', ?,
                       'daily-field-worker-identity', 'field_worker', 'active',
                       '2026-08-11T00:00:00+00:00', '2026-08-11T00:00:00+00:00',
                       '2026-08-11T00:00:00+00:00')""",
            (field_worker.id,),
        )
        app.state.conn.execute(
            "UPDATE customer_portals SET hostname = 'fortune.agroceo.com' WHERE id = 'daily-portal'",
        )
        app.state.conn.commit()
        run = schedule_due_daily_reflections(
            app.state.conn, "2098-08-11T13:00:00+00:00",
        )[0]
        reflection_id = app.state.conn.execute(
            "SELECT id FROM communication_farm_reflections WHERE workflow_run_id = ?", (run.id,),
        ).fetchone()["id"]

        unproven_reply = provider.normalize_webhook({
            "event": "message_inbound", "channel": "whatsapp", "contact": "+15550100002",
            "sender": "journey-whatsapp-sender", "text": "", "message_type": "attachments",
            "attachments": list(attachments), "message_id": "unproven-reply-message",
            "webhook_id": "unproven-reply-webhook", "reply_to_message_id": "not-proven",
        })
        assert unproven_reply["reply_to_message_id"] is None

        accepted = portal_client.post(
            "/api/v1/communications/loopmessage/webhook",
            json={
                "event": "message_inbound", "channel": "whatsapp", "contact": "+15550100002",
                "sender": "journey-whatsapp-sender", "text": "sealed test text", "message_type": "attachments",
                "attachments": list(attachments), "message_id": "journey-media-message",
                "webhook_id": "journey-media-webhook", "api_version": "1.0",
            }, headers={"Authorization": "journey-webhook-secret", "Host": "private.test"},
        )
        assert accepted.status_code == 200
        assert accepted.json()["status"] == "accepted"
        assert farm_reflection_timeline(app.state.conn, farm.id)["latest"] is None
        assert app.state.conn.execute("SELECT COUNT(*) FROM field_signals").fetchone()[0] == 0

        first_worker = run_once(
            app.state.conn, provider, receipt_key,
            now=datetime(2098, 8, 11, 14, 0, tzinfo=timezone.utc), interpreter=interpreter,
        )
        assert {key: first_worker[key] for key in (
            "receipts_processed", "media_retained", "interpretations_drafted",
            "interpretation_confirmations_sent", "daily_reflections_scheduled", "workflows_scheduled",
            "workflows_dispatched", "workflow_reminders_dispatched",
        )} == {
            "receipts_processed": 1, "media_retained": 2, "interpretations_drafted": 1,
            "interpretation_confirmations_sent": 1, "daily_reflections_scheduled": 0,
            "workflows_scheduled": 0, "workflows_dispatched": 0,
            "workflow_reminders_dispatched": 0,
        }
        assert len(interpreter.requests) == 1
        assert {item.media_type for item in interpreter.requests[0].evidence} == {"image/jpeg", "audio/wav"}
        assert app.state.conn.execute("SELECT COUNT(*) FROM communication_receipts").fetchone()[0] == 1
        assert app.state.conn.execute(
            "SELECT COUNT(*) FROM communication_attachments WHERE status = 'retained'",
        ).fetchone()[0] == 2
        assert app.state.conn.execute(
            """SELECT COUNT(*) FROM communication_interpretations
               WHERE status = 'awaiting_confirmation' AND input_digest IS NOT NULL
                 AND output_digest IS NOT NULL""",
        ).fetchone()[0] == 1
        unresolved = app.state.conn.execute(
            """SELECT interaction_run_id, reflection_id FROM communication_interpretations
               WHERE status = 'awaiting_confirmation'""",
        ).fetchone()
        assert tuple(unresolved) == (None, None)
        review = app.state.conn.execute(
            "SELECT state, reason FROM communication_inbound_reviews",
        ).fetchone()
        assert tuple(review) == ("context_review", "interpretation_pending")
        assert farm_reflection_timeline(app.state.conn, farm.id)["latest"] is None
        assert app.state.conn.execute("SELECT COUNT(*) FROM field_signals").fetchone()[0] == 0
        assert len(client.sent) == 1
        assert app.state.conn.execute(
            "SELECT COUNT(*) FROM communication_farm_reflection_events WHERE reflection_id = ?",
            (reflection_id,),
        ).fetchone()[0] == 0

        lifecycle = portal_client.post(
            "/api/v1/communications/loopmessage/webhook",
            json={
                "event": "message_delivered", "channel": "whatsapp", "contact": "+15550100002",
                "sender": "journey-whatsapp-sender", "text": "", "message_type": "text",
                "message_id": "journey-confirmation-message", "webhook_id": "journey-delivery-webhook",
                "api_version": "1.0",
            }, headers={"Authorization": "journey-webhook-secret", "Host": "private.test"},
        )
        assert lifecycle.status_code == 200
        lifecycle_worker = run_once(
            app.state.conn, provider, receipt_key,
            now=datetime(2098, 8, 11, 14, 2, tzinfo=timezone.utc), interpreter=interpreter,
        )
        assert lifecycle_worker["receipts_processed"] == 1
        assert lifecycle_worker["daily_reflections_scheduled"] == 0
        assert lifecycle_worker["workflows_scheduled"] == 0
        assert len(client.sent) == 1

        field_worker_requested = portal_client.post(
            "/api/v1/portal/auth/request-code", json={"phone": "+15550100003"},
        )
        field_worker_signed_in = portal_client.post(
            "/api/v1/portal/auth/verify-code", json={"phone": "+15550100003", "code": "123456"},
        )
        denied = portal_client.post(
            "/api/v1/communications/reflections/" + reflection_id + "/review",
            json={
                "crop_stage": "Tillering", "condition": "watch",
                "support_needed": "Check water", "summary": "Reviewed farmer report.",
            },
        )
        assert field_worker_requested.status_code == 200
        assert field_worker_signed_in.status_code == 200
        assert denied.status_code == 401

        # The configured private operational manager crosses the same
        # publication route, but this deliberately invalid review must not
        # publish before the portal-host authority proof below.
        app.state.manager_person_id = admin.id
        private_authorized = portal_client.post(
            "/api/v1/communications/reflections/" + reflection_id + "/review",
            json={
                "crop_stage": "Tillering", "condition": "not-a-condition",
                "support_needed": "Check water", "summary": "Reviewed farmer report.",
            }, headers={"X-FFL-Manager-Token": "journey-manager-token", "Host": "private.test"},
        )
        assert private_authorized.status_code == 422
        assert farm_reflection_timeline(app.state.conn, farm.id)["latest"] is None

        requested = portal_client.post(
            "/api/v1/portal/auth/request-code", json={"phone": "+15550100001"},
        )
        signed_in = portal_client.post(
            "/api/v1/portal/auth/verify-code", json={"phone": "+15550100001", "code": "123456"},
        )
        published = portal_client.post(
            "/api/v1/communications/reflections/" + reflection_id + "/review",
            json={
                "crop_stage": "Tillering", "condition": "watch",
                "support_needed": "Check water", "summary": "Reviewed farmer report.",
            },
        )
        assert requested.status_code == 200
        assert phone_provider.requested_phone == "+15550100001"
        assert signed_in.status_code == 200
        assert published.status_code == 200
        assert published.json()["reported_health_score"] == 55
        assert published.json()["evidence_completeness_score"] == 60
        timeline = farm_reflection_timeline(app.state.conn, farm.id)
        assert timeline["latest"] == {
            "reported_health_score": 55, "condition": "watch", "evidence_completeness_score": 60,
            "reflection_on": "2098-08-11", "photo_count": 0, "voice_count": 0,
        }


def test_daily_reflection_queues_an_exact_unstructured_photo_for_sender_confirmation(ffl_db, crop_allocation):
    _admin, _farmer, _farm, _profile, endpoint, _workflow = _context(ffl_db, crop_allocation)
    run = schedule_due_daily_reflections(ffl_db, "2098-08-11T13:00:00+00:00")[0]
    record_interaction_dispatch(
        ffl_db, run.interaction_run_id, "daily-provider-message", status="accepted",
    )
    stored, _created = persistence.record_event_with_receipt(
        ffl_db, "loopmessage", "daily-photo-webhook", "daily-photo-message",
        "message.received", "+15550100002", endpoint["id"],
        {"message_type": "image"}, "sealed-receipt",
    )

    outcome = process_inbound_event(
        ffl_db,
        FakeLoopMessageProvider(),
        {
            "event_id": "daily-photo-webhook", "message_id": "daily-photo-message",
            "event_type": "message.received", "contact": "+15550100002",
            "text": "Here is today's north field", "message_type": "image",
            "attachments": ["https://provider.invalid/private-photo"],
            "reply_to_message_id": "daily-provider-message", "passthrough": None,
            "raw": {"observed_at": "2098-08-11T13:58:00+00:00"},
        },
        stored,
    )

    assert outcome.kind == "context_review"
    assert outcome.interaction_run_id == run.interaction_run_id
    assert ffl_db.execute(
        "SELECT COUNT(*) AS count FROM communication_farm_reflection_events",
    ).fetchone()["count"] == 0
    assert ffl_db.execute("SELECT COUNT(*) FROM communication_candidates").fetchone()[0] == 0
    job = ffl_db.execute(
        "SELECT interaction_run_id, status FROM communication_interpretations WHERE event_id = ?",
        (stored["id"],),
    ).fetchone()
    assert job["interaction_run_id"] == run.interaction_run_id
    assert job["status"] == "pending"


def test_unprompted_direct_media_queues_only_unique_farmer_scope(ffl_db, crop_allocation):
    admin, farmer, _farm, profile, endpoint, _workflow = _context(ffl_db, crop_allocation)
    provider = FakeLoopMessageProvider()

    def route(event_id, inbound_endpoint, contact):
        stored, _created = persistence.record_event_with_receipt(
            ffl_db, "loopmessage", event_id, event_id + "-message", "message_inbound",
            contact, inbound_endpoint["id"], {"message_type": "attachments"}, "sealed-receipt",
        )
        return process_inbound_event(
            ffl_db, provider,
            {
                "event_id": event_id, "message_id": event_id + "-message",
                "event_type": "message_inbound", "contact": contact, "text": "",
                "message_type": "attachments", "attachments": ["https://provider.invalid/opaque"],
                "reply_to_message_id": None, "passthrough": None, "raw": {},
            }, stored,
        ), stored

    unique, unique_stored = route("unprompted-unique", endpoint, "+15550100002")
    assert unique.kind == "context_review"
    unique_job = ffl_db.execute(
        "SELECT interaction_run_id, reflection_id, profile_id, allocation_id FROM communication_interpretations WHERE event_id = ?",
        (unique_stored["id"],),
    ).fetchone()
    assert tuple(unique_job) == (None, None, profile["id"], crop_allocation.id)

    block = repository.create_operational_block(
        ffl_db, crop_allocation.operating_unit_id, "Second Direct Block", 2.0,
    )
    season = repository.create_season(
        ffl_db, crop_allocation.operating_unit_id, "Direct Scope Season", "2026-06-01", "2026-11-30",
    )
    repository.create_crop_allocation(
        ffl_db, crop_allocation.operating_unit_id, block.id, season.id, "Maize", None, 2.0,
    )
    repository.create_person_operating_relationship(
        ffl_db, farmer.id, "operating_unit", crop_allocation.operating_unit_id, "grower", "2026-08-01",
        reviewed_by_person_id=admin.id,
    )
    ambiguous, ambiguous_stored = route("unprompted-ambiguous", endpoint, "+15550100002")
    assert ambiguous.kind == "context_review"
    assert ffl_db.execute(
        "SELECT COUNT(*) FROM communication_interpretations WHERE event_id = ?", (ambiguous_stored["id"],),
    ).fetchone()[0] == 0

    admin_profile = persistence.create_communication_profile(
        ffl_db, "daily-portal", admin.id, "en-US", "America/New_York",
    )
    admin_endpoint = persistence.verify_endpoint(
        ffl_db, admin_profile["id"], "loopmessage", "+15550100001", "reviewed roster", admin.id,
    )
    admin_outcome, admin_stored = route("unprompted-admin", admin_endpoint, "+15550100001")
    assert admin_outcome.kind == "context_review"
    assert ffl_db.execute(
        "SELECT COUNT(*) FROM communication_interpretations WHERE event_id = ?", (admin_stored["id"],),
    ).fetchone()[0] == 0
    assert ffl_db.execute("SELECT COUNT(*) FROM communication_candidates").fetchone()[0] == 0
