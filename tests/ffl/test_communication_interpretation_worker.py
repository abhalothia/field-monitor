"""Replay-safe, media-only interpretation job tests."""

from __future__ import annotations

import hashlib
from pathlib import Path

from ffl.communications import persistence
from ffl.communications.communication_interpreter import (
    InterpretationEvidence, InterpretationRequest, InterpretationResult, validate_interpretation,
)
from ffl.communications.service import process_pending_interpretations
from ffl.persistence.database import translate_sqlite_sql
from ffl.persistence import repository
from ffl.services.evidence import retain_evidence


class _Interpreter:
    enabled = True
    version = "test:communication-v1"

    def __init__(self) -> None:
        self.calls = 0

    def interpret(self, request: InterpretationRequest):
        self.calls += 1
        payload = {
            "condition": "watch", "support_requested": True,
            "citations": {"condition": [request.event_id], "support_requested": [request.event_id]},
            "uncertainties": [{"code": "diagnosis_not_made", "citations": [request.event_id]}],
        }
        return InterpretationResult(validate_interpretation(payload, request), "test-model", "v1")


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

    assert process_pending_interpretations(ffl_db, None, "unused", interpreter) == {
        "drafted": 1, "review_required": 0, "waiting_for_evidence": 0,
    }
    assert process_pending_interpretations(ffl_db, None, "unused", interpreter) == {
        "drafted": 0, "review_required": 0, "waiting_for_evidence": 0,
    }
    assert interpreter.calls == 1
    assert ffl_db.execute("SELECT status FROM communication_interpretations WHERE id = ?", (job["id"],)).fetchone()[0] == "awaiting_confirmation"
    assert ffl_db.execute("SELECT COUNT(*) FROM communication_candidates").fetchone()[0] == 0


def test_text_only_job_requires_human_review_without_model_call(ffl_db, crop_allocation, tmp_path, monkeypatch):
    job = _job_context(ffl_db, crop_allocation, tmp_path)
    monkeypatch.setenv("FFL_EVIDENCE_DIR", str(tmp_path / "evidence"))
    ffl_db.execute("DELETE FROM communication_evidence_links")
    ffl_db.execute("UPDATE communication_attachments SET status = 'failed'")
    ffl_db.commit()
    interpreter = _Interpreter()

    assert process_pending_interpretations(ffl_db, None, "unused", interpreter) == {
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

    assert process_pending_interpretations(ffl_db, None, "unused", interpreter) == {
        "drafted": 0, "review_required": 0, "waiting_for_evidence": 1,
    }
    assert interpreter.calls == 0
    assert ffl_db.execute("SELECT status FROM communication_interpretations WHERE id = ?", (job["id"],)).fetchone()[0] == "waiting_for_evidence"


def test_postgres_interpretation_migration_is_private_and_runtime_relation_translates():
    migration = Path("db/postgres/0038_agro_communication_interpretations.sql").read_text(encoding="utf-8")
    assert "CREATE TABLE IF NOT EXISTS agro_communication_interpretations" in migration
    assert "REVOKE ALL ON TABLE agro_communication_interpretations FROM PUBLIC" in migration
    assert "agro_idx_communication_interpretations_claimable" in migration
    assert translate_sqlite_sql(
        "SELECT * FROM communication_interpretations WHERE event_id = ?"
    ) == "SELECT * FROM agro_communication_interpretations WHERE event_id = %s"
