from datetime import datetime, timezone
from pathlib import Path

from ffl.communications import persistence
from ffl.communications.fake import FakeLoopMessageProvider
from ffl.communications.inbound import process_inbound_event
from ffl.communications.interactions import record_interaction_dispatch
from ffl.communications.reflections import (
    capture_reflection_candidate,
    farm_reflection_timeline,
    publish_daily_reflection_workflow,
    reflection_review_queue,
    review_reflection,
    schedule_due_daily_reflections,
)
from ffl.communications.worker import run_once
from ffl.persistence import repository
from ffl.services.evidence import retain_evidence
from ffl.services.evidence_store import LocalEvidenceStore
from ffl.services.farm_profiles import farm_record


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


def test_reviewed_multimodal_reflection_drives_farm_timeline(
    ffl_db, crop_allocation, tmp_path: Path,
):
    admin, _farmer, farm, _profile, endpoint, _workflow = _context(ffl_db, crop_allocation)
    run = schedule_due_daily_reflections(
        ffl_db, "2026-08-11T13:00:00+00:00",
    )[0]
    reflection_id = ffl_db.execute(
        "SELECT id FROM communication_farm_reflections WHERE workflow_run_id = ?", (run.id,),
    ).fetchone()["id"]
    store = LocalEvidenceStore(tmp_path / "evidence")
    for index, (media_type, content) in enumerate((
        ("image/svg+xml", b"<svg xmlns='http://www.w3.org/2000/svg'></svg>"),
        ("audio/wav", b"RIFFsample-daily-voice-note"),
    )):
        event_id = "daily-event-" + str(index)
        candidate_id = "daily-candidate-" + str(index)
        attachment_id = "daily-attachment-" + str(index)
        ffl_db.execute(
            """INSERT INTO communication_events
               (id, provider, provider_event_id, provider_message_id, event_type,
                contact_fingerprint, endpoint_id, envelope_json, status, received_at)
               VALUES (?, 'loopmessage', ?, ?, 'message.received', ?, ?, '{}', 'processed', ?)""",
            (event_id, event_id, event_id, "0" * 64, endpoint["id"], "2026-08-11T14:00:00+00:00"),
        )
        ffl_db.execute(
            """INSERT INTO communication_candidates
               (id, event_id, prompt_id, allocation_id, work_item_id, endpoint_id, kind,
                status, draft_json, created_at)
               VALUES (?, ?, NULL, ?, NULL, ?, 'signal', 'review', '{}', ?)""",
            (candidate_id, event_id, crop_allocation.id, endpoint["id"], "2026-08-11T14:00:00+00:00"),
        )
        ffl_db.execute(
            """INSERT INTO communication_attachments
               (id, event_id, source_reference, media_type, status, attempts,
                last_attempt_at, last_error, created_at)
               VALUES (?, ?, ?, ?, 'retained', 1, ?, NULL, ?)""",
            (attachment_id, event_id, "f" * 64, media_type, "2026-08-11T14:00:00+00:00", "2026-08-11T14:00:00+00:00"),
        )
        artifact = retain_evidence(
            ffl_db, content, media_type, created_by_person_id=admin.id, store=store,
        )
        ffl_db.execute(
            "INSERT INTO communication_evidence_links VALUES (?, ?, ?)",
            (attachment_id, artifact.id, "2026-08-11T14:00:00+00:00"),
        )
        ffl_db.commit()
        assert capture_reflection_candidate(
            ffl_db, interaction_run_id=run.interaction_run_id,
            event_id=event_id, candidate_id=candidate_id,
        ) == reflection_id

    reviewed = review_reflection(
        ffl_db, reflection_id, reviewer_id=admin.id,
        crop_stage="Tillering; irrigation checked",
        condition="on_track",
        support_needed="No help needed today",
        summary="Rice canopy is even and the farmer reports normal water depth.",
    )

    assert reviewed["reported_health_score"] == 80
    assert reviewed["evidence_completeness_score"] == 100
    assert {item["kind"] for item in reviewed["media"]} == {"photo", "voice"}
    timeline = farm_reflection_timeline(ffl_db, farm.id)
    assert timeline["latest"]["reported_health_score"] == 80
    record = farm_record(ffl_db, farm.id)
    assert record is not None
    assert record["reflections"]["items"][0]["summary"].startswith("Rice canopy")
    assert record["updates"][0]["kind"] == "daily_farm_reflection"
    assert reflection_review_queue(ffl_db, portal_id="daily-portal") == ()
    candidate_states = ffl_db.execute(
        "SELECT status, accepted_record_type, accepted_record_id FROM communication_candidates",
    ).fetchall()
    assert {row["status"] for row in candidate_states} == {"accepted"}
    assert {row["accepted_record_type"] for row in candidate_states} == {"farm_reflection"}
    assert {row["accepted_record_id"] for row in candidate_states} == {reflection_id}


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
