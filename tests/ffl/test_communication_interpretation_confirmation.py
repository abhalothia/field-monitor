"""Sender-confirmation boundary for governed interpretation drafts."""

from __future__ import annotations

import hashlib
import json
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
from ffl.communications.communication_interpreter import (
    InterpretationResult,
    validate_interpretation,
)
from ffl.communications.interactions import context_token_digest, context_token_for_run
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


def test_exact_yes_submits_review_candidate_but_not_farm_truth(confirmation_context):
    token = _draft_and_send(confirmation_context)
    outcome = _reply(confirmation_context, " yes ", passthrough=token)
    assert outcome.kind == "review_candidate"
    assert confirmation_context.conn.execute("SELECT status FROM communication_interpretations WHERE id = ?", (confirmation_context.job["id"],)).fetchone()[0] == "submitted"
    candidate = persistence.get_candidate_for_event(confirmation_context.conn, confirmation_context.job["event_id"])
    assert candidate is not None and candidate["status"] == "review"
    assert confirmation_context.conn.execute("SELECT count(*) FROM field_signals").fetchone()[0] == 0
    assert "private" not in candidate["draft_json"]


def test_exact_no_closes_without_candidate_or_reflection_link(confirmation_context):
    token = _draft_and_send(confirmation_context)
    assert _reply(confirmation_context, "no", passthrough=token).kind == "context_review"
    assert confirmation_context.conn.execute("SELECT status FROM communication_interpretations WHERE id = ?", (confirmation_context.job["id"],)).fetchone()[0] == "declined"
    assert persistence.get_candidate_for_event(confirmation_context.conn, confirmation_context.job["event_id"]) is None
    assert confirmation_context.conn.execute("SELECT count(*) FROM communication_farm_reflection_events").fetchone()[0] == 0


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
    assert persistence.resolve_interpretation_confirmation(confirmation_context.conn, "wrong-endpoint", None, "confirm") is None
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
