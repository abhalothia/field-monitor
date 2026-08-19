"""Replay-safe, media-only interpretation job tests."""

from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

import pytest

from ffl.communications import persistence
from ffl.communications import private
from ffl.communications.communication_interpreter import (
    InterpretationEvidence, InterpretationRequest, InterpretationResult, validate_interpretation,
)
from ffl.communications.interactions import create_interaction_run
from ffl.communications.service import process_pending_interpretations
from ffl.persistence.database import translate_sqlite_sql
from ffl.persistence import repository
from ffl.persistence.schema import create_schema
from ffl.services.evidence import retain_evidence


class _Interpreter:
    enabled = True
    model = "test-model"
    adapter_version = "v1"
    version = "test:communication-v1"

    def __init__(self) -> None:
        self.calls = 0

    def interpret(self, request: InterpretationRequest):
        self.calls += 1
        evidence_id = request.evidence[0].evidence_id
        payload = {
            "condition": "watch", "support_requested": True,
            "citations": {"condition": [evidence_id], "support_requested": [evidence_id]},
            "uncertainties": [{"code": "diagnosis_not_made", "citations": [evidence_id]}],
        }
        return InterpretationResult(validate_interpretation(payload, request), "test-model", "v1")


class _EventCitationInterpreter(_Interpreter):
    """An adapter whose otherwise-valid output cites only the text event."""

    def interpret(self, request: InterpretationRequest):
        self.calls += 1
        payload = {
            "condition": "watch", "support_requested": True,
            "citations": {"condition": [request.event_id], "support_requested": [request.event_id]},
            "uncertainties": [{"code": "diagnosis_not_made", "citations": [request.event_id]}],
        }
        return InterpretationResult(validate_interpretation(payload, request), "test-model", "v1")


class _MalformedInterpreter(_Interpreter):
    def interpret(self, request: InterpretationRequest):
        self.calls += 1
        return object()


class _MismatchedMetadataInterpreter(_Interpreter):
    def interpret(self, request: InterpretationRequest):
        self.calls += 1
        evidence_id = request.evidence[0].evidence_id
        payload = {
            "condition": "watch", "support_requested": True,
            "citations": {"condition": [evidence_id], "support_requested": [evidence_id]},
            "uncertainties": [{"code": "diagnosis_not_made", "citations": [evidence_id]}],
        }
        return InterpretationResult(validate_interpretation(payload, request), "other-model", "v1")


class _DisabledInterpreter:
    enabled = False
    version = "disabled"

    def interpret(self, request: InterpretationRequest):  # pragma: no cover - must never run
        raise AssertionError("disabled interpreter must not be called")


def _job_context(ffl_db, crop_allocation, tmp_path):
    persistence.create_communications_schema(ffl_db)
    now = "2026-08-11T14:00:00+00:00"
    admin = repository.create_person(ffl_db, "Interpretation Admin", "farm_manager")
    farmer = repository.create_person(ffl_db, "Interpretation Farmer", "grower")
    ffl_db.execute(
        "INSERT INTO customer_portals VALUES ('interpretation-portal', 'interpretation-portal', 'Interpretation Portal', 'interpretation.test', 'active', ?)",
        (now,),
    )
    for person, role, suffix in ((admin, "admin", "1"), (farmer, "farmer", "2")):
        identity = "interpretation-" + role + "-identity"
        ffl_db.execute(
            """INSERT INTO portal_identities
               (id, person_id, phone_e164, auth_subject, identity_status, invited_at, verified_at, last_authenticated_at, created_at)
               VALUES (?, ?, ?, ?, 'active', ?, ?, NULL, ?)""",
            (identity, person.id, "+1555010200" + suffix, identity, now, now, now),
        )
        ffl_db.execute(
            """INSERT INTO portal_memberships
               (id, portal_id, person_id, identity_id, portal_role, membership_status, invited_at, activated_at, created_at)
               VALUES (?, 'interpretation-portal', ?, ?, ?, 'active', ?, ?, ?)""",
            ("interpretation-" + role + "-membership", person.id, identity, role, now, now, now),
        )
    repository.create_person_operating_relationship(
        ffl_db, farmer.id, "crop_allocation", crop_allocation.id, "grower", "2026-08-01",
        reviewed_by_person_id=admin.id,
    )
    ffl_db.commit()
    profile = persistence.create_communication_profile(
        ffl_db, "interpretation-portal", farmer.id, "en-US", "America/New_York",
    )
    endpoint = persistence.verify_endpoint(
        ffl_db, profile["id"], "loopmessage", "+15550102002", "reviewed roster", admin.id,
    )
    event_id = "interpretation-event"
    ffl_db.execute(
        """INSERT INTO communication_events
           VALUES (?, 'loopmessage', 'interpretation-webhook', 'interpretation-message',
                   'message_inbound', ?, ?, '{}', 'processed', ?)""",
        (event_id, hashlib.sha256(b"contact").hexdigest(), endpoint["id"], now),
    )
    ffl_db.execute(
        """INSERT INTO communication_receipts
           (event_id, ciphertext, status, attempts, last_error, claim_token, lease_expires_at, updated_at)
           VALUES (?, ?, 'processed', 1, NULL, NULL, NULL, ?)""",
        (event_id, private.seal("test-receipt-key", {"sealed": True}), now),
    )
    artifact = retain_evidence(
        ffl_db, b"private photo", "image/jpeg", directory=str(tmp_path / "evidence"),
        created_by_person_id=farmer.id,
    )
    attachment_id = "interpretation-attachment"
    ffl_db.execute(
        """INSERT INTO communication_attachments
           VALUES (?, ?, ?, 'image/jpeg', 'retained', 0, NULL, NULL, ?)""",
        (attachment_id, event_id, hashlib.sha256(b"reference").hexdigest(), now),
    )
    persistence.link_retained_evidence(ffl_db, attachment_id, artifact.id)
    job = persistence.create_interpretation_job(
        ffl_db, event_id, None, None, profile["id"], endpoint["id"], crop_allocation.id, farmer.id,
    )
    return job


def test_retained_media_interpretation_runs_once_and_never_creates_candidate(ffl_db, crop_allocation, tmp_path, monkeypatch):
    job = _job_context(ffl_db, crop_allocation, tmp_path)
    monkeypatch.setenv("FFL_EVIDENCE_DIR", str(tmp_path / "evidence"))
    interpreter = _Interpreter()

    assert process_pending_interpretations(ffl_db, None, "test-receipt-key", interpreter) == {
        "drafted": 1, "review_required": 0, "waiting_for_evidence": 0,
    }
    assert process_pending_interpretations(ffl_db, None, "test-receipt-key", interpreter) == {
        "drafted": 0, "review_required": 0, "waiting_for_evidence": 0,
    }
    assert interpreter.calls == 1
    stored = ffl_db.execute(
        """SELECT status, evidence_digest, input_digest, model, interpreter_version,
                  attempt_started_at, output_digest, draft_json
           FROM communication_interpretations WHERE id = ?""",
        (job["id"],),
    ).fetchone()
    assert stored["status"] == "awaiting_confirmation"
    assert all(stored[key] for key in (
        "evidence_digest", "input_digest", "model", "interpreter_version",
        "attempt_started_at", "output_digest", "draft_json",
    ))
    assert (stored["model"], stored["interpreter_version"]) == ("test-model", "v1")
    assert ffl_db.execute("SELECT COUNT(*) FROM communication_candidates").fetchone()[0] == 0


def test_text_only_job_requires_human_review_without_model_call(ffl_db, crop_allocation, tmp_path, monkeypatch):
    job = _job_context(ffl_db, crop_allocation, tmp_path)
    monkeypatch.setenv("FFL_EVIDENCE_DIR", str(tmp_path / "evidence"))
    ffl_db.execute("DELETE FROM communication_evidence_links")
    ffl_db.execute("UPDATE communication_attachments SET status = 'failed'")
    ffl_db.commit()
    interpreter = _Interpreter()

    assert process_pending_interpretations(ffl_db, None, "test-receipt-key", interpreter) == {
        "drafted": 0, "review_required": 1, "waiting_for_evidence": 0,
    }
    assert interpreter.calls == 0
    assert ffl_db.execute("SELECT status FROM communication_interpretations WHERE id = ?", (job["id"],)).fetchone()[0] == "review_required"


def test_job_waits_for_all_media_before_any_model_call(ffl_db, crop_allocation, tmp_path, monkeypatch):
    job = _job_context(ffl_db, crop_allocation, tmp_path)
    monkeypatch.setenv("FFL_EVIDENCE_DIR", str(tmp_path / "evidence"))
    ffl_db.execute("UPDATE communication_attachments SET status = 'unavailable'")
    ffl_db.commit()
    interpreter = _Interpreter()

    assert process_pending_interpretations(ffl_db, None, "test-receipt-key", interpreter) == {
        "drafted": 0, "review_required": 0, "waiting_for_evidence": 1,
    }
    assert interpreter.calls == 0
    assert ffl_db.execute("SELECT status FROM communication_interpretations WHERE id = ?", (job["id"],)).fetchone()[0] == "waiting_for_evidence"


def test_missing_or_bad_receipt_requires_human_review_without_model_call(ffl_db, crop_allocation, tmp_path, monkeypatch):
    job = _job_context(ffl_db, crop_allocation, tmp_path)
    monkeypatch.setenv("FFL_EVIDENCE_DIR", str(tmp_path / "evidence"))
    ffl_db.execute("DELETE FROM communication_receipts WHERE event_id = ?", (job["event_id"],))
    ffl_db.commit()
    interpreter = _Interpreter()

    assert process_pending_interpretations(ffl_db, None, "test-receipt-key", interpreter) == {
        "drafted": 0, "review_required": 1, "waiting_for_evidence": 0,
    }
    assert interpreter.calls == 0


def test_receipt_must_be_exactly_one_processed_record_and_nonempty_key(ffl_db, crop_allocation, tmp_path, monkeypatch):
    job = _job_context(ffl_db, crop_allocation, tmp_path)
    monkeypatch.setenv("FFL_EVIDENCE_DIR", str(tmp_path / "evidence"))
    with pytest.raises(sqlite3.IntegrityError):
        ffl_db.execute(
            """INSERT INTO communication_receipts
               (event_id, ciphertext, status, attempts, last_error, claim_token, lease_expires_at, updated_at)
               VALUES (?, 'second', 'processed', 1, NULL, NULL, NULL, ?)""",
            (job["event_id"], "2026-08-11T14:00:00+00:00"),
        )
    ffl_db.rollback()
    ffl_db.execute(
        "UPDATE communication_receipts SET status = 'queued' WHERE event_id = ?", (job["event_id"],),
    )
    ffl_db.commit()
    interpreter = _Interpreter()
    assert process_pending_interpretations(ffl_db, None, "", interpreter) == {
        "drafted": 0, "review_required": 1, "waiting_for_evidence": 0,
    }
    assert interpreter.calls == 0


def test_media_only_draft_cannot_cite_event_when_no_text_or_transcript(ffl_db, crop_allocation, tmp_path, monkeypatch):
    job = _job_context(ffl_db, crop_allocation, tmp_path)
    monkeypatch.setenv("FFL_EVIDENCE_DIR", str(tmp_path / "evidence"))
    interpreter = _EventCitationInterpreter()

    assert process_pending_interpretations(ffl_db, None, "test-receipt-key", interpreter) == {
        "drafted": 0, "review_required": 1, "waiting_for_evidence": 0,
    }
    assert interpreter.calls == 1
    assert ffl_db.execute("SELECT status FROM communication_interpretations WHERE id = ?", (job["id"],)).fetchone()[0] == "review_required"


def test_failed_evidence_precedes_waiting_evidence(ffl_db, crop_allocation, tmp_path, monkeypatch):
    job = _job_context(ffl_db, crop_allocation, tmp_path)
    monkeypatch.setenv("FFL_EVIDENCE_DIR", str(tmp_path / "evidence"))
    ffl_db.execute(
        """INSERT INTO communication_attachments
           VALUES ('failed-attachment', ?, 'failed-reference', 'image/jpeg', 'failed', 1, NULL, 'failed', ?)""",
        (job["event_id"], "2026-08-11T14:00:00+00:00"),
    )
    ffl_db.execute("UPDATE communication_attachments SET status = 'unavailable' WHERE id = 'interpretation-attachment'")
    ffl_db.commit()
    interpreter = _Interpreter()

    assert process_pending_interpretations(ffl_db, None, "test-receipt-key", interpreter) == {
        "drafted": 0, "review_required": 1, "waiting_for_evidence": 0,
    }
    assert interpreter.calls == 0


def test_expired_inflight_attempt_is_terminal_and_never_calls_model_again(ffl_db, crop_allocation, tmp_path, monkeypatch):
    job = _job_context(ffl_db, crop_allocation, tmp_path)
    monkeypatch.setenv("FFL_EVIDENCE_DIR", str(tmp_path / "evidence"))
    claimed = persistence.claim_interpretation_job(ffl_db, job["id"])
    assert claimed is not None
    ffl_db.execute(
        "UPDATE communication_interpretations SET claim_expires_at = ? WHERE id = ?",
        ("2000-01-01T00:00:00+00:00", job["id"]),
    )
    ffl_db.commit()
    interpreter = _Interpreter()

    assert process_pending_interpretations(ffl_db, None, "test-receipt-key", interpreter) == {
        "drafted": 0, "review_required": 1, "waiting_for_evidence": 0,
    }
    assert interpreter.calls == 0
    assert ffl_db.execute("SELECT status FROM communication_interpretations WHERE id = ?", (job["id"],)).fetchone()[0] == "review_required"


def test_stale_membership_or_allocation_requires_review_without_model_call(ffl_db, crop_allocation, tmp_path, monkeypatch):
    job = _job_context(ffl_db, crop_allocation, tmp_path)
    monkeypatch.setenv("FFL_EVIDENCE_DIR", str(tmp_path / "evidence"))
    ffl_db.execute(
        "UPDATE portal_memberships SET membership_status = 'suspended' WHERE id = 'interpretation-farmer-membership'",
    )
    ffl_db.commit()
    interpreter = _Interpreter()

    assert process_pending_interpretations(ffl_db, None, "test-receipt-key", interpreter) == {
        "drafted": 0, "review_required": 1, "waiting_for_evidence": 0,
    }
    assert interpreter.calls == 0


def test_stale_allocation_relationship_requires_review_without_model_call(ffl_db, crop_allocation, tmp_path, monkeypatch):
    job = _job_context(ffl_db, crop_allocation, tmp_path)
    monkeypatch.setenv("FFL_EVIDENCE_DIR", str(tmp_path / "evidence"))
    admin_id = ffl_db.execute(
        "SELECT person_id FROM portal_memberships WHERE id = 'interpretation-admin-membership'",
    ).fetchone()[0]
    ffl_db.execute(
        """UPDATE person_operating_relationships
           SET status = 'ended', ends_on = '2026-08-17', ended_by_person_id = ?, ended_at = ?
           WHERE person_id = ?""",
        (admin_id, "2026-08-18T00:00:00+00:00", job["actor_person_id"]),
    )
    ffl_db.commit()
    interpreter = _Interpreter()
    assert process_pending_interpretations(ffl_db, None, "test-receipt-key", interpreter) == {
        "drafted": 0, "review_required": 1, "waiting_for_evidence": 0,
    }
    assert interpreter.calls == 0


def test_malformed_result_is_terminal_and_replay_or_version_change_never_calls_again(ffl_db, crop_allocation, tmp_path, monkeypatch):
    job = _job_context(ffl_db, crop_allocation, tmp_path)
    monkeypatch.setenv("FFL_EVIDENCE_DIR", str(tmp_path / "evidence"))
    malformed = _MalformedInterpreter()

    assert process_pending_interpretations(ffl_db, None, "test-receipt-key", malformed) == {
        "drafted": 0, "review_required": 1, "waiting_for_evidence": 0,
    }
    changed = _Interpreter()
    changed.version = "test:communication-v2"
    assert process_pending_interpretations(ffl_db, None, "test-receipt-key", changed) == {
        "drafted": 0, "review_required": 0, "waiting_for_evidence": 0,
    }
    assert malformed.calls == 1
    assert changed.calls == 0
    stored = ffl_db.execute(
        """SELECT status, evidence_digest, input_digest, model, interpreter_version,
                  attempt_started_at, output_digest, draft_json
           FROM communication_interpretations WHERE id = ?""",
        (job["id"],),
    ).fetchone()
    assert stored["status"] == "review_required"
    assert all(stored[key] for key in (
        "evidence_digest", "input_digest", "model", "interpreter_version", "attempt_started_at",
    ))
    assert (stored["model"], stored["interpreter_version"]) == ("test-model", "v1")
    assert stored["output_digest"] is None
    assert stored["draft_json"] is None


def test_result_metadata_mismatch_requires_review_and_preserves_the_pre_io_fence(
    ffl_db, crop_allocation, tmp_path, monkeypatch,
):
    job = _job_context(ffl_db, crop_allocation, tmp_path)
    monkeypatch.setenv("FFL_EVIDENCE_DIR", str(tmp_path / "evidence"))
    interpreter = _MismatchedMetadataInterpreter()

    assert process_pending_interpretations(ffl_db, None, "test-receipt-key", interpreter) == {
        "drafted": 0, "review_required": 1, "waiting_for_evidence": 0,
    }
    stored = ffl_db.execute(
        """SELECT status, evidence_digest, input_digest, model, interpreter_version,
                  attempt_started_at, output_digest, draft_json
           FROM communication_interpretations WHERE id = ?""",
        (job["id"],),
    ).fetchone()
    assert stored["status"] == "review_required"
    assert all(stored[key] for key in (
        "evidence_digest", "input_digest", "model", "interpreter_version", "attempt_started_at",
    ))
    assert (stored["model"], stored["interpreter_version"]) == ("test-model", "v1")
    assert stored["output_digest"] is None
    assert stored["draft_json"] is None


def test_decrypt_failure_and_disabled_interpreter_leave_no_model_side_effect(ffl_db, crop_allocation, tmp_path, monkeypatch):
    job = _job_context(ffl_db, crop_allocation, tmp_path)
    monkeypatch.setenv("FFL_EVIDENCE_DIR", str(tmp_path / "evidence"))
    assert process_pending_interpretations(ffl_db, None, "test-receipt-key", _DisabledInterpreter()) == {
        "drafted": 0, "review_required": 0, "waiting_for_evidence": 0,
    }
    row = ffl_db.execute(
        "SELECT status, claim_token FROM communication_interpretations WHERE id = ?", (job["id"],),
    ).fetchone()
    assert tuple(row) == ("pending", None)

    assert process_pending_interpretations(ffl_db, None, "wrong-receipt-key", _Interpreter()) == {
        "drafted": 0, "review_required": 1, "waiting_for_evidence": 0,
    }
    assert ffl_db.execute("SELECT COUNT(*) FROM communication_candidates").fetchone()[0] == 0
    assert ffl_db.execute("SELECT COUNT(*) FROM communication_farm_reflection_events").fetchone()[0] == 0


def test_job_creation_rejects_cross_wired_profile_endpoint_and_interaction_context(ffl_db, crop_allocation, tmp_path):
    job = _job_context(ffl_db, crop_allocation, tmp_path)
    admin = ffl_db.execute(
        "SELECT person_id FROM portal_memberships WHERE id = 'interpretation-admin-membership'",
    ).fetchone()[0]
    other_profile = persistence.create_communication_profile(
        ffl_db, "interpretation-portal", admin, "en-US", "America/New_York",
    )
    ffl_db.execute(
        """INSERT INTO communication_events
           VALUES ('cross-wired-event', 'loopmessage', 'cross-wired-webhook', 'cross-wired-message',
                   'message_inbound', ?, ?, '{}', 'processed', ?)""",
        (hashlib.sha256(b"other-contact").hexdigest(), job["endpoint_id"], "2026-08-11T14:00:00+00:00"),
    )
    ffl_db.commit()
    try:
        persistence.create_interpretation_job(
            ffl_db, "cross-wired-event", None, None, other_profile["id"], job["endpoint_id"],
            crop_allocation.id, job["actor_person_id"],
        )
    except ValueError:
        pass
    else:
        raise AssertionError("cross-wired endpoint/profile context must be rejected")


def test_job_creation_rejects_mismatched_interaction_reflection_and_workflow_binding(
    ffl_db, crop_allocation, tmp_path,
):
    job = _job_context(ffl_db, crop_allocation, tmp_path)
    farmer_id = job["actor_person_id"]
    now = "2026-08-11T14:00:00+00:00"
    farm = repository.create_farm(
        ffl_db, crop_allocation.operating_unit_id, "Binding Farm", farmer_id,
    )
    # This is deliberately a minimal relational fixture: two distinct daily
    # workflow captures for the same authorized person/allocation.  Crossing
    # their interaction and reflection IDs must never make a valid job.
    ffl_db.execute(
        """INSERT INTO communication_workflows (id, workflow_key, owner_id, created_at)
           VALUES ('binding-workflow', 'binding-workflow', ?, ?)""",
        (farmer_id, now),
    )
    template = persistence.create_template(
        ffl_db, "binding-template", 1, "en-US", "operational_campaign",
        "Binding fixture", farmer_id,
    )
    ffl_db.execute(
        """INSERT INTO communication_workflow_versions
           (id, workflow_id, version, purpose, owner_id, status, trigger_json, audience_json,
            template_id, expected_intents_json, response_deadline_hours, quiet_hours_json,
            frequency_cap, escalation_owner_id, created_at, published_at)
           VALUES ('binding-version', 'binding-workflow', 1, 'operational_campaign', ?, 'published',
                   '{"kind":"daily_farm_reflection"}', '{}', ?, '[]', 24, '[]', NULL, ?, ?, ?)""",
        (farmer_id, template["id"], farmer_id, now, now),
    )
    for suffix in ("one", "two"):
        run_id = "binding-run-" + suffix
        reflection_id = "binding-reflection-" + suffix
        interaction = create_interaction_run(
            ffl_db, job["profile_id"], job["endpoint_id"], allocation_id=job["allocation_id"],
            workflow_version_id="binding-version", expected_intents=("submit_evidence",),
            created_at=now, expires_at="2026-08-12T14:00:00+00:00",
        )
        ffl_db.execute(
            """INSERT INTO communication_workflow_runs
               (id, profile_id, endpoint_id, allocation_id, workflow_version_id,
                interaction_run_id, weekly_window, created_at)
               VALUES (?, ?, ?, ?, 'binding-version', ?, ?, ?)""",
            (run_id, job["profile_id"], job["endpoint_id"], job["allocation_id"], interaction.id, suffix, now),
        )
        ffl_db.execute(
            """INSERT INTO communication_farm_reflections
               (id, workflow_run_id, farm_id, allocation_id, profile_id, reflection_on,
                status, evidence_completeness_score, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, 'collecting', 0, ?, ?)""",
            (reflection_id, run_id, farm.id, job["allocation_id"], job["profile_id"], "2026-08-1" + ("1" if suffix == "one" else "2"), now, now),
        )
    ffl_db.execute(
        """INSERT INTO communication_events
           VALUES ('binding-event', 'loopmessage', 'binding-webhook', 'binding-message',
                   'message_inbound', ?, ?, '{}', 'processed', ?)""",
        (hashlib.sha256(b"binding-contact").hexdigest(), job["endpoint_id"], now),
    )
    ffl_db.commit()

    with pytest.raises(ValueError, match="cross-wired"):
        persistence.create_interpretation_job(
            ffl_db, "binding-event",
            ffl_db.execute("SELECT interaction_run_id FROM communication_workflow_runs WHERE id = 'binding-run-one'").fetchone()[0],
            "binding-reflection-two",
            job["profile_id"], job["endpoint_id"], job["allocation_id"], farmer_id,
        )


def test_sqlite_interpretation_schema_has_foreign_key_indexes(ffl_db):
    persistence.create_communications_schema(ffl_db)
    indexes = {row[1] for row in ffl_db.execute("PRAGMA index_list(communication_interpretations)")}
    assert {
        "idx_communication_interpretations_interaction",
        "idx_communication_interpretations_reflection",
        "idx_communication_interpretations_profile",
        "idx_communication_interpretations_endpoint",
        "idx_communication_interpretations_allocation",
        "idx_communication_interpretations_actor",
        "idx_communication_interpretations_claimable",
    } <= indexes


def test_postgres_interpretation_migration_has_an_executable_sqlite_mirror():
    """The local preview actually executes the reviewed 0038 mirror schema."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        create_schema(conn)
        persistence.create_communications_schema(conn)
        columns = {row[1] for row in conn.execute("PRAGMA table_info(communication_interpretations)")}
        foreign_keys = {row[3] for row in conn.execute("PRAGMA foreign_key_list(communication_interpretations)")}
        assert {"attempt_started_at", "input_digest", "interpreter_version", "model"} <= columns
        assert {"event_id", "interaction_run_id", "reflection_id", "profile_id", "endpoint_id", "allocation_id", "actor_person_id"} <= foreign_keys
    finally:
        conn.close()


def test_interpretation_worker_metrics_are_content_free(ffl_db, crop_allocation, tmp_path, monkeypatch):
    _job_context(ffl_db, crop_allocation, tmp_path)
    monkeypatch.setenv("FFL_EVIDENCE_DIR", str(tmp_path / "evidence"))
    result = process_pending_interpretations(ffl_db, None, "wrong-receipt-key", _Interpreter())
    assert result == {"drafted": 0, "review_required": 1, "waiting_for_evidence": 0}
    assert all(isinstance(value, int) for value in result.values())


def test_postgres_interpretation_migration_is_private_and_runtime_relation_translates():
    migration = Path("db/postgres/0038_agro_communication_interpretations.sql").read_text(encoding="utf-8")
    assert "CREATE TABLE IF NOT EXISTS agro_communication_interpretations" in migration
    assert "REVOKE ALL ON TABLE agro_communication_interpretations FROM PUBLIC" in migration
    assert "agro_idx_communication_interpretations_claimable" in migration
    assert translate_sqlite_sql(
        "SELECT * FROM communication_interpretations WHERE event_id = ?"
    ) == "SELECT * FROM agro_communication_interpretations WHERE event_id = %s"
