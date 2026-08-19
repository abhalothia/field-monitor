"""Sender-confirmation boundary for governed interpretation drafts."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import sqlite3

import pytest

from ffl.communications import persistence, private
from ffl.communications.fake import FakeLoopMessageProvider
from ffl.communications.inbound import process_inbound_event
from ffl.communications.service import (
    dispatch_interpretation_confirmations,
    process_pending_interpretations,
)
import ffl.communications.service as communication_service
from ffl.communications.communication_interpreter import (
    InterpretationResult,
    validate_interpretation,
)
from ffl.communications.interactions import (
    context_token_digest, context_token_for_run, create_interaction_run,
    record_interaction_dispatch,
)
from ffl.communications.reflections import farm_reflection_timeline, review_reflection
from ffl.communications.ports import SendResult
from ffl.persistence import repository
from ffl.persistence.database import translate_sqlite_sql
from ffl.persistence.schema import create_schema
from ffl.services.evidence import retain_evidence


class _Interpreter:
    enabled = True
    model = "test-model"
    adapter_version = "v1"

    def __init__(self, confidence: float = 1.0) -> None:
        self.confidence = confidence

    def interpret(self, request):
        evidence_id = request.evidence[0].evidence_id
        payload = {
            "condition": "watch", "support_requested": True,
            "confidence": self.confidence,
            "citations": {"condition": [evidence_id], "support_requested": [evidence_id]},
            "uncertainties": [{"code": "diagnosis_not_made", "citations": [evidence_id]}],
        }
        return InterpretationResult(validate_interpretation(payload, request), self.model, self.adapter_version)


@pytest.fixture
def confirmation_context(ffl_db, crop_allocation, tmp_path, monkeypatch):
    """One verified farmer/media job awaiting a deliberately exact reply."""
    persistence.create_communications_schema(ffl_db)
    now = "2026-08-18T14:00:00+00:00"
    admin = repository.create_person(ffl_db, "Confirmation Admin", "farm_manager")
    farmer = repository.create_person(ffl_db, "Confirmation Farmer", "grower")
    ffl_db.execute(
        "INSERT INTO customer_portals VALUES ('confirmation-portal', 'confirmation-portal', 'Confirmation Portal', 'confirmation.test', 'active', ?)",
        (now,),
    )
    for person, role, suffix in ((admin, "admin", "1"), (farmer, "farmer", "2")):
        identity = "confirmation-" + role + "-identity"
        ffl_db.execute(
            """INSERT INTO portal_identities
               (id, person_id, phone_e164, auth_subject, identity_status, invited_at, verified_at, last_authenticated_at, created_at)
               VALUES (?, ?, ?, ?, 'active', ?, ?, NULL, ?)""",
            (identity, person.id, "+1555010300" + suffix, identity, now, now, now),
        )
        ffl_db.execute(
            """INSERT INTO portal_memberships
               (id, portal_id, person_id, identity_id, portal_role, membership_status, invited_at, activated_at, created_at)
               VALUES (?, 'confirmation-portal', ?, ?, ?, 'active', ?, ?, ?)""",
            ("confirmation-" + role + "-membership", person.id, identity, role, now, now, now),
        )
    repository.create_person_operating_relationship(
        ffl_db, farmer.id, "crop_allocation", crop_allocation.id, "grower", "2026-08-01", reviewed_by_person_id=admin.id,
    )
    ffl_db.commit()
    profile = persistence.create_communication_profile(ffl_db, "confirmation-portal", farmer.id, "en-US", "America/New_York")
    endpoint = persistence.verify_endpoint(ffl_db, profile["id"], "loopmessage", "+15550103002", "reviewed roster", admin.id)
    event_id = "confirmation-source-event"
    ffl_db.execute(
        """INSERT INTO communication_events
           VALUES (?, 'loopmessage', 'confirmation-source-webhook', 'confirmation-source-message',
                   'message_inbound', ?, ?, '{}', 'processed', ?)""",
        (event_id, hashlib.sha256(b"confirmation-contact").hexdigest(), endpoint["id"], now),
    )
    ffl_db.execute(
        """INSERT INTO communication_receipts
           (event_id, ciphertext, status, attempts, last_error, claim_token, lease_expires_at, updated_at)
           VALUES (?, ?, 'processed', 1, NULL, NULL, NULL, ?)""",
        (event_id, private.seal("test-receipt-key", {"sealed": True}), now),
    )
    artifact = retain_evidence(ffl_db, b"private photo", "image/jpeg", directory=str(tmp_path / "evidence"), created_by_person_id=farmer.id)
    ffl_db.execute(
        "INSERT INTO communication_attachments VALUES ('confirmation-attachment', ?, ?, 'image/jpeg', 'retained', 0, NULL, NULL, ?)",
        (event_id, hashlib.sha256(b"confirmation-reference").hexdigest(), now),
    )
    persistence.link_retained_evidence(ffl_db, "confirmation-attachment", artifact.id)
    job = persistence.create_interpretation_job(ffl_db, event_id, None, None, profile["id"], endpoint["id"], crop_allocation.id, farmer.id)
    monkeypatch.setenv("FFL_EVIDENCE_DIR", str(tmp_path / "evidence"))
    return type("Context", (), {
        "conn": ffl_db, "job": job, "endpoint": endpoint, "profile": profile,
        "farmer": farmer, "admin": admin, "provider": FakeLoopMessageProvider(),
    })()


def _draft_and_send(context, *, confidence: float = 1.0):
    assert process_pending_interpretations(context.conn, None, "test-receipt-key", _Interpreter(confidence)) == {
        "drafted": 1, "review_required": 0, "waiting_for_evidence": 0,
    }
    assert dispatch_interpretation_confirmations(context.conn, context.provider) == {
        "accepted": 1, "failed": 0, "unknown": 0,
    }
    return context.provider.sent[-1]["passthrough"]


def _reply(context, text: str, *, passthrough: str | None = None, endpoint_id: str | None = None, reaction: bool = False):
    event_id = "confirmation-reply-" + str(context.conn.execute("SELECT count(*) FROM communication_events").fetchone()[0])
    stored = {
        "id": event_id,
        "endpoint_id": endpoint_id if endpoint_id is not None else context.endpoint["id"],
        "status": "received",
    }
    context.conn.execute(
        """INSERT INTO communication_events
           VALUES (?, 'loopmessage', ?, ?, ?, ?, ?, '{}', 'received', ?)""",
        (event_id, event_id + "-webhook", event_id + "-message", "message_reaction" if reaction else "message_inbound",
         hashlib.sha256(b"reply-contact").hexdigest(), stored["endpoint_id"], "2026-08-18T14:01:00+00:00"),
    )
    context.conn.commit()
    event = {
        "event_type": "message_reaction" if reaction else "message_inbound", "message_type": "reaction" if reaction else "text",
        "text": text, "attachments": [], "raw": {}, "passthrough": passthrough,
        "_ffl_context_token_hash": None if passthrough is None else hashlib.sha256(passthrough.encode()).hexdigest(),
    }
    return process_inbound_event(context.conn, context.provider, event, stored)


def _linked_draft(context, *, include_audio: bool = False):
    """Create one genuine reflection-bound draft for live-state gates."""
    conn = context.conn
    now = "2026-08-18T14:00:00+00:00"
    # Keep the fixture's unrelated unprompted job out of this focused worker
    # claim so this helper proves only the linked context boundary below.
    conn.execute(
        "UPDATE communication_interpretations SET status = 'review_required' WHERE id = ?",
        (context.job["id"],),
    )
    conn.commit()
    allocation = conn.execute(
        "SELECT operating_unit_id FROM crop_allocations WHERE id = ?", (context.job["allocation_id"],),
    ).fetchone()
    farm = repository.create_farm(conn, allocation["operating_unit_id"], "Linked Confirmation Farm", context.admin.id)
    template = persistence.create_template(
        conn, "linked-confirmation", 1, "en-US", "operational_campaign",
        "linked confirmation fixture", context.admin.id,
    )
    conn.execute(
        "INSERT INTO communication_workflows (id, workflow_key, owner_id, created_at) VALUES ('linked-confirmation-workflow', 'linked-confirmation-workflow', ?, ?)",
        (context.admin.id, now),
    )
    conn.execute(
        """INSERT INTO communication_workflow_versions
           (id, workflow_id, version, purpose, owner_id, status, trigger_json, audience_json,
            template_id, expected_intents_json, response_deadline_hours, quiet_hours_json,
            frequency_cap, escalation_owner_id, created_at, published_at)
           VALUES ('linked-confirmation-version', 'linked-confirmation-workflow', 1, 'operational_campaign', ?, 'published',
                   '{"kind":"daily_farm_reflection"}', '{}', ?, '[]', 24, '[]', NULL, ?, ?, ?)""",
        (context.admin.id, template["id"], context.admin.id, now, now),
    )
    interaction = create_interaction_run(
        conn, context.profile["id"], context.endpoint["id"], allocation_id=context.job["allocation_id"],
        workflow_version_id="linked-confirmation-version", expected_intents=("submit_evidence",),
        created_at=now, expires_at="2099-08-19T14:00:00+00:00",
    )
    record_interaction_dispatch(conn, interaction.id, "linked-confirmation-dispatch", status="accepted")
    conn.execute(
        """INSERT INTO communication_workflow_runs
           (id, profile_id, endpoint_id, allocation_id, workflow_version_id, interaction_run_id, weekly_window, created_at)
           VALUES ('linked-confirmation-run', ?, ?, ?, 'linked-confirmation-version', ?, '2099-08-18', ?)""",
        (context.profile["id"], context.endpoint["id"], context.job["allocation_id"], interaction.id, now),
    )
    conn.execute(
        """INSERT INTO communication_farm_reflections
           (id, workflow_run_id, farm_id, allocation_id, profile_id, reflection_on, status,
            evidence_completeness_score, created_at, updated_at)
           VALUES ('linked-confirmation-reflection', 'linked-confirmation-run', ?, ?, ?, '2099-08-18', 'collecting', 0, ?, ?)""",
        (farm.id, context.job["allocation_id"], context.profile["id"], now, now),
    )
    event_id = "linked-confirmation-event"
    conn.execute(
        """INSERT INTO communication_events
           VALUES (?, 'loopmessage', 'linked-confirmation-webhook', 'linked-confirmation-message',
                   'message_inbound', ?, ?, '{}', 'processed', ?)""",
        (event_id, hashlib.sha256(b"linked-confirmation-contact").hexdigest(), context.endpoint["id"], now),
    )
    conn.execute(
        """INSERT INTO communication_receipts
           (event_id, ciphertext, status, attempts, last_error, claim_token, lease_expires_at, updated_at)
           VALUES (?, ?, 'processed', 1, NULL, NULL, NULL, ?)""",
        (event_id, private.seal("test-receipt-key", {"sealed": True}), now),
    )
    artifact_id = conn.execute(
        "SELECT evidence_artifact_id FROM communication_evidence_links LIMIT 1",
    ).fetchone()[0]
    conn.execute(
        "INSERT INTO communication_attachments VALUES ('linked-confirmation-attachment', ?, ?, 'image/jpeg', 'retained', 0, NULL, NULL, ?)",
        (event_id, hashlib.sha256(b"linked-confirmation-reference").hexdigest(), now),
    )
    persistence.link_retained_evidence(conn, "linked-confirmation-attachment", artifact_id)
    if include_audio:
        audio = retain_evidence(
            conn, b"private linked voice", "audio/wav",
            directory=os.environ["FFL_EVIDENCE_DIR"], created_by_person_id=context.farmer.id,
        )
        conn.execute(
            "INSERT INTO communication_attachments VALUES ('linked-confirmation-audio', ?, ?, 'audio/wav', 'retained', 0, NULL, NULL, ?)",
            (event_id, hashlib.sha256(b"linked-confirmation-audio-reference").hexdigest(), now),
        )
        persistence.link_retained_evidence(conn, "linked-confirmation-audio", audio.id)
    job = persistence.create_interpretation_job(
        conn, event_id, interaction.id, "linked-confirmation-reflection", context.profile["id"],
        context.endpoint["id"], context.job["allocation_id"], context.farmer.id,
    )
    assert process_pending_interpretations(conn, None, "test-receipt-key", _Interpreter())["drafted"] == 1
    return job, interaction


def test_exact_yes_submits_review_candidate_but_not_farm_truth(confirmation_context):
    token = _draft_and_send(confirmation_context)
    outcome = _reply(confirmation_context, " yes ", passthrough=token)
    assert outcome.kind == "review_candidate"
    assert confirmation_context.conn.execute("SELECT status FROM communication_interpretations WHERE id = ?", (confirmation_context.job["id"],)).fetchone()[0] == "submitted"
    candidate = persistence.get_candidate_for_event(confirmation_context.conn, confirmation_context.job["event_id"])
    assert candidate is not None and candidate["status"] == "review"
    assert confirmation_context.conn.execute("SELECT count(*) FROM field_signals").fetchone()[0] == 0
    assert "private" not in candidate["draft_json"]


def test_verified_farmer_multimodal_draft_needs_confirmation_then_reviewed_publication(
    confirmation_context,
):
    job, _interaction = _linked_draft(confirmation_context, include_audio=True)
    assert confirmation_context.conn.execute(
        "SELECT COUNT(*) FROM field_signals",
    ).fetchone()[0] == 0
    assert dispatch_interpretation_confirmations(
        confirmation_context.conn, confirmation_context.provider,
    ) == {"accepted": 1, "failed": 0, "unknown": 0}

    outcome = _reply(
        confirmation_context, "yes",
        passthrough=confirmation_context.provider.sent[-1]["passthrough"],
    )
    assert outcome.kind == "review_candidate"
    assert confirmation_context.conn.execute(
        "SELECT COUNT(*) FROM field_signals",
    ).fetchone()[0] == 0
    candidate = persistence.get_candidate_for_event(confirmation_context.conn, job["event_id"])
    assert candidate is not None and candidate["status"] == "review"
    metrics = persistence.health(confirmation_context.conn)
    assert metrics["review_required_count"] == 1
    assert all(type(value) is int for value in metrics.values())
    assert "private linked" not in json.dumps(metrics, sort_keys=True)
    reflection_id = confirmation_context.conn.execute(
        "SELECT reflection_id FROM communication_farm_reflection_events WHERE candidate_id = ?",
        (candidate["id"],),
    ).fetchone()[0]

    reviewed = review_reflection(
        confirmation_context.conn, reflection_id, reviewer_id=confirmation_context.admin.id,
        crop_stage="Tillering", condition="watch", support_needed="Review water level",
        summary="Reported review of retained evidence.",
    )
    assert reviewed["reported_health_score"] == 55
    assert reviewed["evidence_completeness_score"] == 100
    assert {item["kind"] for item in reviewed["media"]} == {"photo", "voice"}
    timeline = farm_reflection_timeline(
        confirmation_context.conn, reviewed["farm_id"],
    )
    assert timeline["latest"]["reported_health_score"] == 55
    assert confirmation_context.conn.execute(
        "SELECT status FROM communication_candidates WHERE id = ?", (candidate["id"],),
    ).fetchone()[0] == "accepted"


def test_exact_no_closes_without_candidate_or_reflection_link(confirmation_context):
    token = _draft_and_send(confirmation_context)
    outcome = _reply(confirmation_context, "no", passthrough=token)
    assert outcome.kind == "declined"
    assert confirmation_context.conn.execute("SELECT status FROM communication_interpretations WHERE id = ?", (confirmation_context.job["id"],)).fetchone()[0] == "declined"
    assert persistence.get_candidate_for_event(confirmation_context.conn, confirmation_context.job["event_id"]) is None
    assert confirmation_context.conn.execute("SELECT count(*) FROM communication_farm_reflection_events").fetchone()[0] == 0
    assert persistence.get_inbound_review_for_event(confirmation_context.conn, outcome.event_id) is None
    assert persistence.get_inbound_outcome_for_event(confirmation_context.conn, outcome.event_id)["kind"] == "declined"
    assert confirmation_context.conn.execute(
        "SELECT status FROM communication_events WHERE id = ?", (outcome.event_id,),
    ).fetchone()[0] == "processed"


def test_reaction_nonexact_wrong_or_ambiguous_reply_cannot_confirm(confirmation_context):
    token = _draft_and_send(confirmation_context)
    assert _reply(confirmation_context, "yes", passthrough=token, reaction=True).kind == "context_review"
    assert _reply(confirmation_context, "yes please", passthrough=token).kind == "context_review"
    assert _reply(confirmation_context, "yes", passthrough="other-token").kind == "context_review"
    assert confirmation_context.conn.execute("SELECT status FROM communication_interpretations WHERE id = ?", (confirmation_context.job["id"],)).fetchone()[0] == "awaiting_confirmation"


def test_high_confidence_still_requires_confirmation_and_ambiguous_send_never_retries(confirmation_context):
    assert process_pending_interpretations(confirmation_context.conn, None, "test-receipt-key", _Interpreter(1.0))["drafted"] == 1
    confirmation_context.provider.ambiguous_after_accept = True
    assert dispatch_interpretation_confirmations(confirmation_context.conn, confirmation_context.provider) == {
        "accepted": 0, "failed": 0, "unknown": 1,
    }
    assert dispatch_interpretation_confirmations(confirmation_context.conn, confirmation_context.provider) == {
        "accepted": 0, "failed": 0, "unknown": 0,
    }
    assert len(confirmation_context.provider.sent) == 1
    assert persistence.get_candidate_for_event(confirmation_context.conn, confirmation_context.job["event_id"]) is None


@pytest.mark.parametrize("malformed", [None, object(), SendResult("", "accepted"), SendResult("message", "ACCEPTED")])
def test_malformed_provider_confirmation_result_is_terminal_unknown_without_retry(
    confirmation_context, malformed, monkeypatch,
):
    assert process_pending_interpretations(
        confirmation_context.conn, None, "test-receipt-key", _Interpreter(),
    )["drafted"] == 1
    sends = 0

    def malformed_result(*_args, **_kwargs):
        nonlocal sends
        sends += 1
        return malformed

    monkeypatch.setattr(confirmation_context.provider, "send_message", malformed_result)
    assert dispatch_interpretation_confirmations(confirmation_context.conn, confirmation_context.provider) == {
        "accepted": 0, "failed": 0, "unknown": 1,
    }
    assert dispatch_interpretation_confirmations(confirmation_context.conn, confirmation_context.provider) == {
        "accepted": 0, "failed": 0, "unknown": 0,
    }
    assert sends == 1


def test_confirmation_resolution_atomically_commits_reply_outcome_and_status(confirmation_context):
    token = _draft_and_send(confirmation_context)
    event_id = "atomic-confirmation-reply"
    stored = {"id": event_id, "endpoint_id": confirmation_context.endpoint["id"], "status": "received"}
    confirmation_context.conn.execute(
        """INSERT INTO communication_events
           VALUES (?, 'loopmessage', ?, ?, 'message_inbound', ?, ?, '{}', 'received', ?)""",
        (
            event_id, event_id + "-webhook", event_id + "-message",
            hashlib.sha256(b"atomic-reply-contact").hexdigest(), confirmation_context.endpoint["id"],
            "2026-08-18T14:01:00+00:00",
        ),
    )
    confirmation_context.conn.execute(
        """CREATE TRIGGER abort_atomic_reply_event_status
           BEFORE UPDATE OF status ON communication_events
           WHEN NEW.id = 'atomic-confirmation-reply'
           BEGIN SELECT RAISE(ABORT, 'test atomic rollback'); END""",
    )
    confirmation_context.conn.commit()
    event = {
        "event_type": "message_inbound", "message_type": "text", "text": "yes", "attachments": [],
        "raw": {}, "passthrough": token, "_ffl_context_token_hash": hashlib.sha256(token.encode()).hexdigest(),
    }
    with pytest.raises(sqlite3.IntegrityError, match="test atomic rollback"):
        process_inbound_event(confirmation_context.conn, confirmation_context.provider, event, stored)
    assert persistence.interpretation_confirmation(
        confirmation_context.conn, confirmation_context.job["id"],
    )["status"] == "accepted"
    assert confirmation_context.conn.execute(
        "SELECT status FROM communication_interpretations WHERE id = ?", (confirmation_context.job["id"],),
    ).fetchone()[0] == "awaiting_confirmation"
    assert persistence.get_candidate_for_event(confirmation_context.conn, confirmation_context.job["event_id"]) is None
    assert persistence.get_inbound_outcome_for_event(confirmation_context.conn, event_id) is None
    assert confirmation_context.conn.execute(
        "SELECT status FROM communication_events WHERE id = ?", (event_id,),
    ).fetchone()[0] == "received"
    confirmation_context.conn.execute("DROP TRIGGER abort_atomic_reply_event_status")
    confirmation_context.conn.commit()
    recovered = process_inbound_event(confirmation_context.conn, confirmation_context.provider, event, stored)
    assert recovered.kind == "review_candidate"
    assert persistence.get_inbound_outcome_for_event(confirmation_context.conn, event_id)["candidate_id"] == recovered.candidate_id
    assert confirmation_context.conn.execute(
        "SELECT status FROM communication_events WHERE id = ?", (event_id,),
    ).fetchone()[0] == "review_required"


def test_only_one_open_draft_allows_endpoint_only_fallback(confirmation_context):
    _draft_and_send(confirmation_context)
    # No echoed passthrough is admissible only because the verified endpoint
    # has exactly one accepted confirmation.
    assert _reply(confirmation_context, "yes").kind == "review_candidate"


def test_multiple_open_drafts_and_wrong_endpoint_cannot_use_fallback(confirmation_context):
    _draft_and_send(confirmation_context)
    now = "2026-08-18T14:02:00+00:00"
    second_event = "confirmation-second-source-event"
    confirmation_context.conn.execute(
        """INSERT INTO communication_events
           VALUES (?, 'loopmessage', 'confirmation-second-webhook', 'confirmation-second-message',
                   'message_inbound', ?, ?, '{}', 'processed', ?)""",
        (second_event, hashlib.sha256(b"second-contact").hexdigest(), confirmation_context.endpoint["id"], now),
    )
    second = persistence.create_interpretation_job(
        confirmation_context.conn, second_event, None, None, confirmation_context.profile["id"],
        confirmation_context.endpoint["id"], confirmation_context.job["allocation_id"], confirmation_context.farmer.id,
    )
    first = confirmation_context.conn.execute(
        "SELECT draft_json, evidence_refs_json FROM communication_interpretations WHERE id = ?", (confirmation_context.job["id"],),
    ).fetchone()
    confirmation_context.conn.execute(
        "UPDATE communication_interpretations SET status = 'awaiting_confirmation', draft_json = ?, evidence_refs_json = ? WHERE id = ?",
        (first["draft_json"], first["evidence_refs_json"], second["id"]),
    )
    token = "confirmation:" + context_token_for_run(second["id"])
    persistence.create_interpretation_confirmation(confirmation_context.conn, second["id"], context_token_digest(token))
    assert persistence.claim_interpretation_confirmation(confirmation_context.conn, second["id"]) is not None
    assert persistence.finish_interpretation_confirmation(confirmation_context.conn, second["id"], "accepted")
    assert persistence.resolve_interpretation_confirmation(
        confirmation_context.conn, "wrong-endpoint-reply", "wrong-endpoint", None, "confirm",
    ) is None
    assert _reply(confirmation_context, "yes").kind == "context_review"
    assert confirmation_context.conn.execute("SELECT count(*) FROM communication_candidates").fetchone()[0] == 0


@pytest.mark.parametrize(
    "mutation",
    [
        "UPDATE communication_endpoints SET status = 'disabled' WHERE id = 'REPLACE_ENDPOINT'",
        "UPDATE portal_memberships SET membership_status = 'suspended' WHERE person_id = 'REPLACE_PERSON'",
        "UPDATE portal_memberships SET portal_role = 'admin' WHERE person_id = 'REPLACE_PERSON'",
        """UPDATE person_operating_relationships
           SET status = 'ended', ends_on = '2026-08-18', ended_by_person_id = 'REPLACE_ADMIN', ended_at = '2026-08-18T14:02:00+00:00'
           WHERE person_id = 'REPLACE_PERSON'""",
        "UPDATE crop_allocations SET status = 'inactive' WHERE id = 'REPLACE_ALLOCATION'",
    ],
)
def test_stale_authority_cannot_submit_after_draft(confirmation_context, mutation):
    token = _draft_and_send(confirmation_context)
    statement = mutation.replace("REPLACE_ENDPOINT", confirmation_context.endpoint["id"]).replace(
        "REPLACE_PERSON", confirmation_context.farmer.id,
    ).replace("REPLACE_ALLOCATION", confirmation_context.job["allocation_id"]).replace("REPLACE_ADMIN", confirmation_context.admin.id)
    confirmation_context.conn.execute(statement)
    confirmation_context.conn.commit()
    _reply(confirmation_context, "yes", passthrough=token)
    assert persistence.get_candidate_for_event(confirmation_context.conn, confirmation_context.job["event_id"]) is None


def test_replayed_confirmation_and_tampered_summary_never_leak_or_republish(confirmation_context):
    token = _draft_and_send(confirmation_context)
    row = confirmation_context.conn.execute(
        "SELECT draft_json FROM communication_interpretations WHERE id = ?", (confirmation_context.job["id"],),
    ).fetchone()
    raw = json.loads(row["draft_json"])
    raw["summary"] = "private inbound message must not escape"
    confirmation_context.conn.execute(
        "UPDATE communication_interpretations SET draft_json = ? WHERE id = ?", (json.dumps(raw), confirmation_context.job["id"]),
    )
    confirmation_context.conn.commit()
    assert _reply(confirmation_context, "yes", passthrough=token).kind == "review_candidate"
    candidate = persistence.get_candidate_for_event(confirmation_context.conn, confirmation_context.job["event_id"])
    assert candidate is not None and "private inbound" not in candidate["draft_json"]
    assert _reply(confirmation_context, "yes", passthrough=token).kind == "context_review"
    assert confirmation_context.conn.execute("SELECT count(*) FROM communication_candidates").fetchone()[0] == 1


def test_definite_provider_failure_is_terminal_and_never_retried(confirmation_context):
    assert process_pending_interpretations(confirmation_context.conn, None, "test-receipt-key", _Interpreter())["drafted"] == 1
    confirmation_context.provider.synchronous_error_code = 400
    assert dispatch_interpretation_confirmations(confirmation_context.conn, confirmation_context.provider) == {
        "accepted": 0, "failed": 1, "unknown": 0,
    }
    assert dispatch_interpretation_confirmations(confirmation_context.conn, confirmation_context.provider) == {
        "accepted": 0, "failed": 0, "unknown": 0,
    }
    assert not confirmation_context.provider.sent


@pytest.mark.parametrize(
    "mutation",
    [
        "UPDATE communication_endpoints SET status = 'disabled' WHERE id = 'REPLACE_ENDPOINT'",
        "UPDATE communication_endpoint_verifications SET status = 'revoked', revoked_at = '2026-08-18T14:02:00+00:00' WHERE endpoint_id = 'REPLACE_ENDPOINT'",
        "UPDATE communication_profiles SET status = 'disabled' WHERE id = 'REPLACE_PROFILE'",
        "UPDATE portal_memberships SET membership_status = 'suspended' WHERE person_id = 'REPLACE_PERSON'",
        "UPDATE portal_memberships SET portal_role = 'admin' WHERE person_id = 'REPLACE_PERSON'",
        """UPDATE person_operating_relationships
           SET status = 'ended', ends_on = '2026-08-18', ended_by_person_id = 'REPLACE_ADMIN', ended_at = '2026-08-18T14:02:00+00:00'
           WHERE person_id = 'REPLACE_PERSON'""",
        "UPDATE crop_allocations SET status = 'inactive' WHERE id = 'REPLACE_ALLOCATION'",
    ],
)
def test_pre_send_mutable_authority_revocation_suppresses_reserved_confirmation(
    confirmation_context, mutation, monkeypatch,
):
    assert process_pending_interpretations(
        confirmation_context.conn, None, "test-receipt-key", _Interpreter(),
    )["drafted"] == 1
    original_claim = persistence.claim_interpretation_confirmation

    def claim_then_revoke(conn, interpretation_id):
        claimed = original_claim(conn, interpretation_id)
        if claimed is not None:
            statement = mutation.replace("REPLACE_ENDPOINT", confirmation_context.endpoint["id"]).replace(
                "REPLACE_PROFILE", confirmation_context.profile["id"],
            ).replace("REPLACE_PERSON", confirmation_context.farmer.id).replace(
                "REPLACE_ADMIN", confirmation_context.admin.id,
            ).replace("REPLACE_ALLOCATION", confirmation_context.job["allocation_id"])
            conn.execute(statement)
            conn.commit()
        return claimed

    monkeypatch.setattr(communication_service.persistence, "claim_interpretation_confirmation", claim_then_revoke)
    assert dispatch_interpretation_confirmations(confirmation_context.conn, confirmation_context.provider) == {
        "accepted": 0, "failed": 1, "unknown": 0,
    }
    assert confirmation_context.provider.sent == []
    assert persistence.interpretation_confirmation(
        confirmation_context.conn, confirmation_context.job["id"],
    )["status"] == "failed"


@pytest.mark.parametrize("status", ["scheduled", "delivered", "processing", "anything_else"])
def test_unrecognized_provider_confirmation_status_is_terminal_unknown(
    confirmation_context, status, monkeypatch,
):
    assert process_pending_interpretations(
        confirmation_context.conn, None, "test-receipt-key", _Interpreter(),
    )["drafted"] == 1

    def unrecognized(*_args, **_kwargs):
        return SendResult("unrecognized-status", status)

    monkeypatch.setattr(confirmation_context.provider, "send_message", unrecognized)
    assert dispatch_interpretation_confirmations(confirmation_context.conn, confirmation_context.provider) == {
        "accepted": 0, "failed": 0, "unknown": 1,
    }
    assert persistence.interpretation_confirmation(
        confirmation_context.conn, confirmation_context.job["id"],
    )["status"] == "unknown"


@pytest.mark.parametrize("intent", ["confirm", "decline"])
def test_preconfirmation_candidate_blocks_both_confirmation_decisions(confirmation_context, intent):
    token = _draft_and_send(confirmation_context)
    existing = persistence.create_candidate(
        confirmation_context.conn, confirmation_context.job["event_id"], None,
        confirmation_context.job["allocation_id"], None, confirmation_context.endpoint["id"],
        "signal", {"intent": "manual_review"},
    )
    assert persistence.resolve_interpretation_confirmation(
        confirmation_context.conn, "preconfirmation-reply-" + intent, confirmation_context.endpoint["id"],
        context_token_digest(token), intent,
    ) is None
    assert persistence.get_candidate_for_event(
        confirmation_context.conn, confirmation_context.job["event_id"],
    )["id"] == existing["id"]
    assert persistence.interpretation_confirmation(
        confirmation_context.conn, confirmation_context.job["id"],
    )["status"] == "accepted"


@pytest.mark.parametrize("state", ["expired", "cancelled", "reviewed", "rejected"])
def test_linked_draft_requires_live_interaction_and_collecting_reflection_before_dispatch(
    confirmation_context, state,
):
    job, interaction = _linked_draft(confirmation_context)
    if state in {"expired", "cancelled"}:
        confirmation_context.conn.execute(
            "UPDATE communication_interaction_runs SET status = ? WHERE id = ?", (state, interaction.id),
        )
    elif state == "reviewed":
        confirmation_context.conn.execute(
            """UPDATE communication_farm_reflections
               SET status = 'reviewed', crop_stage_answer = 'reported', condition_answer = 'watch',
                   support_answer = 'reported', reviewed_summary = 'reported', reported_health_score = 55,
                   reviewed_by_person_id = ?, reviewed_at = '2026-08-18T14:03:00+00:00'
               WHERE id = 'linked-confirmation-reflection'""",
            (confirmation_context.admin.id,),
        )
    else:
        confirmation_context.conn.execute(
            "UPDATE communication_farm_reflections SET status = 'rejected' WHERE id = 'linked-confirmation-reflection'",
        )
    confirmation_context.conn.commit()
    assert dispatch_interpretation_confirmations(confirmation_context.conn, confirmation_context.provider) == {
        "accepted": 0, "failed": 1, "unknown": 0,
    }
    assert confirmation_context.provider.sent == []
    assert persistence.interpretation_confirmation(confirmation_context.conn, job["id"])["status"] == "failed"


@pytest.mark.parametrize("state", ["cancelled", "rejected"])
def test_linked_draft_rechecks_live_context_when_sender_confirms(confirmation_context, state):
    job, interaction = _linked_draft(confirmation_context)
    assert dispatch_interpretation_confirmations(confirmation_context.conn, confirmation_context.provider) == {
        "accepted": 1, "failed": 0, "unknown": 0,
    }
    token = confirmation_context.provider.sent[-1]["passthrough"]
    if state == "cancelled":
        confirmation_context.conn.execute(
            "UPDATE communication_interaction_runs SET status = 'cancelled' WHERE id = ?", (interaction.id,),
        )
    else:
        confirmation_context.conn.execute(
            "UPDATE communication_farm_reflections SET status = 'rejected' WHERE id = 'linked-confirmation-reflection'",
        )
    confirmation_context.conn.commit()
    assert _reply(confirmation_context, "yes", passthrough=token).kind == "context_review"
    assert persistence.get_candidate_for_event(confirmation_context.conn, job["event_id"]) is None
    assert persistence.interpretation_confirmation(confirmation_context.conn, job["id"])["status"] == "accepted"


def test_postgres_confirmation_migration_has_executable_private_sqlite_mirror():
    migration = Path("db/postgres/0039_agro_communication_interpretation_confirmations.sql").read_text(encoding="utf-8")
    assert "CREATE TABLE IF NOT EXISTS agro_communication_interpretation_confirmations" in migration
    assert "REVOKE ALL ON TABLE agro_communication_interpretation_confirmations FROM PUBLIC" in migration
    assert translate_sqlite_sql(
        "SELECT * FROM communication_interpretation_confirmations WHERE interpretation_id = ?"
    ) == "SELECT * FROM agro_communication_interpretation_confirmations WHERE interpretation_id = %s"
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        create_schema(conn)
        persistence.create_communications_schema(conn)
        columns = {row[1] for row in conn.execute("PRAGMA table_info(communication_interpretation_confirmations)")}
        foreign_keys = {row[3] for row in conn.execute("PRAGMA foreign_key_list(communication_interpretation_confirmations)")}
        assert {"interpretation_id", "context_token_hash", "status", "final_send_reserved_at"} <= columns
        assert foreign_keys == {"interpretation_id"}
    finally:
        conn.close()


def test_terminal_decline_has_postgres_and_sqlite_private_schema_parity():
    migration = Path("db/postgres/0041_agro_communication_interpretation_declines.sql").read_text(encoding="utf-8")
    assert "DROP CONSTRAINT IF EXISTS agro_communication_inbound_outcomes_kind_check" in migration
    assert "'declined'" in migration
    assert "kind = 'review_candidate' AND candidate_id IS NOT NULL" in migration
    assert "kind = 'opt_out' AND interaction_run_id IS NOT NULL" in migration

    def assert_cross_field_rows_are_rejected(conn, prefix):
        for suffix, kind, interaction_run_id, candidate_id in (
            ("candidate", "review_candidate", None, None),
            ("opt-out", "opt_out", None, None),
        ):
            event_id = prefix + "-" + suffix
            conn.execute(
                """INSERT INTO communication_events
                   VALUES (?, 'loopmessage', ?, ?, 'message_inbound', ?, NULL, '{}', 'received', ?)""",
                (
                    event_id, event_id + "-webhook", event_id + "-message",
                    hashlib.sha256(event_id.encode()).hexdigest(), "2026-08-18T14:00:00+00:00",
                ),
            )
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(
                    """INSERT INTO communication_inbound_outcomes
                       (event_id, kind, interaction_run_id, candidate_id, created_at)
                       VALUES (?, ?, ?, ?, ?)""",
                    (event_id, kind, interaction_run_id, candidate_id, "2026-08-18T14:00:00+00:00"),
                )
            conn.rollback()

    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        create_schema(conn)
        persistence.create_communications_schema(conn)
        fresh_sql = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'communication_inbound_outcomes'",
        ).fetchone()[0]
        assert "declined" in fresh_sql
        assert "kind = 'review_candidate' AND candidate_id IS NOT NULL" in fresh_sql
        assert "kind = 'opt_out' AND interaction_run_id IS NOT NULL" in fresh_sql
        assert_cross_field_rows_are_rejected(conn, "fresh-invalid-outcome-event")
        # Existing local previews need the same forward-only status change;
        # SQLite rebuilds the private CHECK while PostgreSQL runs 0041.
        conn.execute("DROP TABLE communication_inbound_outcomes")
        conn.execute(
            """CREATE TABLE communication_inbound_outcomes (
                event_id TEXT PRIMARY KEY REFERENCES communication_events(id),
                kind TEXT NOT NULL CHECK (kind IN (
                    'review_candidate', 'identity_review', 'context_review', 'opt_out', 'declined'
                )),
                interaction_run_id TEXT REFERENCES communication_interaction_runs(id),
                candidate_id TEXT REFERENCES communication_candidates(id), created_at TEXT NOT NULL
            )""",
        )
        persistence.create_communications_schema(conn)
        upgraded_sql = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'communication_inbound_outcomes'",
        ).fetchone()[0]
        assert "declined" in upgraded_sql
        assert "kind = 'review_candidate' AND candidate_id IS NOT NULL" in upgraded_sql
        assert "kind = 'opt_out' AND interaction_run_id IS NOT NULL" in upgraded_sql
        assert_cross_field_rows_are_rejected(conn, "upgraded-invalid-outcome-event")
    finally:
        conn.close()
