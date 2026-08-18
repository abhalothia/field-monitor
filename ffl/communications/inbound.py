"""Exact, review-only routing for private WhatsApp inbound events.

Inbound contact data is deliberately not an authority.  A known endpoint is
useful only after it has been bound to the exact dispatched interaction through
the provider reply ID or the one-way context-token digest.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
from typing import Any, Dict, Optional

from ffl.communications import persistence
from ffl.communications.campaigns import complete_workflow_response
from ffl.communications.commands import execute_admin_read_command
from ffl.communications.identity import resolve_communication_endpoint
from ffl.communications.interactions import (
    find_interaction_for_inbound,
    mark_interaction_responded,
)
from ffl.communications.reflections import (
    is_daily_reflection_interaction,
)


_INTENTS = frozenset({
    "confirm", "decline", "report_deviation", "submit_evidence",
    "request_callback", "help", "opt_out",
})
_EXACT_TEXT_INTENTS = {
    "confirm": "confirm",
    "decline": "decline",
    "report_deviation": "report_deviation",
    "submit_evidence": "submit_evidence",
    "request_callback": "request_callback",
    "help": "help",
    "stop": "opt_out",
    "opt_out": "opt_out",
}
_REDACTED_SUMMARIES = {
    "report_deviation": "field_deviation_reported",
    "submit_evidence": "evidence_submitted",
}


@dataclass(frozen=True)
class InboundOutcome:
    event_id: str
    kind: str
    interaction_run_id: Optional[str] = None
    candidate_id: Optional[str] = None
    admin_query_id: Optional[str] = None


def process_inbound_event(conn, provider, event: Dict[str, Any], stored_event: Dict[str, Any]) -> InboundOutcome:
    """Route one normalized inbound event without inferring identity or farm scope.

    This function deliberately recognizes only exact, approved intent tokens;
    ordinary prose is retained only in the protected receipt and gets a
    redacted context-review record.  No branch accepts work, evidence, a
    diagnosis, or a request automatically.
    """
    event_id = stored_event["id"]
    previous = persistence.get_inbound_outcome_for_event(conn, event_id)
    if previous is not None:
        return _outcome(previous)
    previous_admin_query = persistence.get_admin_query_for_event(conn, event_id)
    if previous_admin_query is not None:
        return InboundOutcome(event_id=event_id, kind="admin_query", admin_query_id=previous_admin_query["id"])
    existing_candidate = persistence.get_candidate_for_event(conn, event_id)
    if existing_candidate is not None:
        interaction_run_id = _recover_candidate_lifecycle(conn, existing_candidate)
        return _persist_outcome(
            conn, event_id, "review_candidate",
            interaction_run_id=interaction_run_id,
            candidate_id=existing_candidate["id"],
        )
    existing_review = persistence.get_inbound_review_for_event(conn, event_id)
    if existing_review is not None:
        return _persist_outcome(conn, event_id, existing_review["state"])

    endpoint = _endpoint_for_stored_event(conn, provider, stored_event)
    attachments = [
        persistence.add_attachment(conn, event_id, source, event["message_type"])
        for source in event.get("attachments", [])
    ]
    if endpoint is None:
        return _review(conn, event_id, "identity_review", "endpoint_unresolved")

    # Owner/admin questions are a separate, typed read surface.  They do not
    # need a field-interaction token, but they do need a verified endpoint,
    # exactly one active portal authority, and an allow-listed command shape.
    # A farmer or worker using identical wording continues through the normal
    # review-only field route below.
    admin_query = (
        execute_admin_read_command(
            conn, provider=provider.name, endpoint_id=endpoint["id"], text=event.get("text", ""),
        )
        if (
            event.get("event_type") == "message_inbound"
            and not attachments
            and isinstance(event.get("text"), str)
            and event["text"].strip()
        )
        else None
    )
    if admin_query is not None:
        stored_query = persistence.create_admin_query(
            conn,
            event_id=event_id,
            person_id=admin_query.actor_person_id,
            endpoint_id=admin_query.endpoint_id,
            portal_id=admin_query.portal_id,
            intent=admin_query.intent,
            input_text=event.get("text", ""),
            arguments=admin_query.arguments,
            result=admin_query.result,
            reply_text=admin_query.reply_text,
        )
        persistence.update_event_status(conn, event_id, "processed")
        return InboundOutcome(event_id=event_id, kind="admin_query", admin_query_id=stored_query["id"])

    # A confirmation is intentionally narrower than the ordinary command
    # grammar: only literal yes/no text can act, it must prove the outbound
    # opaque passthrough (or be the sole accepted draft for this verified
    # endpoint), and a reaction can never enter this branch.
    confirmation_intent = _confirmation_intent(event)
    if confirmation_intent is not None:
        resolution = persistence.resolve_interpretation_confirmation(
            conn, endpoint["id"], event.get("_ffl_context_token_hash"), confirmation_intent,
        )
        if resolution is not None:
            if resolution["outcome"] == "submitted":
                return _persist_outcome(
                    conn, event_id, "review_candidate",
                    candidate_id=resolution["candidate_id"],
                )
            return _review(conn, event_id, "context_review", "sender_declined_interpretation")

    interaction = find_interaction_for_inbound(
        conn,
        provider.name,
        endpoint["id"],
        event.get("reply_to_message_id"),
        event.get("passthrough"),
        context_token_hash=event.get("_ffl_context_token_hash"),
    )
    if interaction is None:
        # An ordinary direct media update is eligible only when the endpoint's
        # *current* Fortune authority resolves to exactly one allocation.  No
        # contact, prose, or media itself supplies identity/scope.  Admins,
        # unknown identities, groups, and ambiguous field coverage remain a
        # human context review.
        context = _unprompted_interpretation_context(conn, provider.name, endpoint, event)
        if context is not None:
            profile_id, allocation_id = context
            persistence.create_interpretation_job(
                conn, event_id, None, None, profile_id, endpoint["id"], allocation_id,
                endpoint["person_id"],
            )
            return _review(conn, event_id, "context_review", "interpretation_pending")
        return _review(conn, event_id, "context_review", "interaction_unresolved")

    # A reaction is useful timeline/context evidence, but it is never an
    # instruction, work confirmation, opt-out, or farm-truth write.  The raw
    # reaction stays in the sealed receipt while this redacted fact enters the
    # review trail.  It also does not close the interaction: the participant
    # can still answer the actual question afterward.
    if event.get("event_type") == "message_reaction":
        return _review(
            conn, event_id, "context_review", "reaction_received",
            interaction_run_id=interaction.id,
        )

    intent = _intent(event)
    # A daily reflection is intentionally multimodal.  Its exact interaction
    # establishes scope, but it now queues a private interpretation job rather
    # than manufacturing a review candidate.  The worker waits for retained
    # media and Task 8 will require the sender's exact confirmation before a
    # normal candidate can exist.
    if is_daily_reflection_interaction(conn, interaction.id) and intent != "opt_out":
        if interaction.profile_id is None or interaction.allocation_id is None:
            return _review(conn, event_id, "context_review", "interpretation_context_incomplete")
        reflection = conn.execute(
            """SELECT reflection.id FROM communication_farm_reflections reflection
               JOIN communication_workflow_runs run ON run.id = reflection.workflow_run_id
               WHERE run.interaction_run_id = ?""",
            (interaction.id,),
        ).fetchone()
        if reflection is None:
            return _review(conn, event_id, "context_review", "interpretation_reflection_unresolved")
        persistence.create_interpretation_job(
            conn, event_id, interaction.id, reflection["id"], interaction.profile_id,
            endpoint["id"], interaction.allocation_id, endpoint["person_id"],
        )
        _mark_responded(conn, interaction.id)
        return _review(
            conn, event_id, "context_review", "interpretation_pending",
            interaction_run_id=interaction.id,
        )
    if intent is None:
        return _review(conn, event_id, "context_review", "intent_unrecognized")
    # An opt-out must always be honored once the interaction itself is exact;
    # a workflow cannot remove a recipient's ability to revoke that scope.
    if intent != "opt_out" and intent not in interaction.expected_intents:
        return _review(conn, event_id, "context_review", "intent_not_expected")

    if intent == "opt_out":
        _revoke_interaction_scope(conn, interaction)
        _mark_responded(conn, interaction.id)
        return _persist_outcome(conn, event_id, "opt_out", interaction_run_id=interaction.id)

    prompt_id = interaction.legacy_prompt_id
    if intent not in {"report_deviation", "submit_evidence"}:
        # Confirmation, decline, help, and callback requests are meaningful
        # replies, but not field signals or exceptions.  Keep them out of the
        # canonical acceptance APIs until a separately approved handler exists.
        _mark_responded(conn, interaction.id)
        if prompt_id is not None:
            _mark_prompt_responded(conn, prompt_id)
        return _review(
            conn, event_id, "context_review", "intent_requires_human_handling",
            interaction_run_id=interaction.id,
        )

    kind = "exception" if intent == "report_deviation" else "signal"
    candidate = persistence.create_candidate(
        conn,
        event_id,
        prompt_id,
        interaction.allocation_id,
        interaction.work_item_id,
        endpoint["id"],
        kind,
        {
            # A review candidate is bounded to one report, not an endpoint
            # conversation archive.  Acceptance remains a separate canonical
            # signal/exception operation.
            "intent": intent,
            "redacted_summary": _REDACTED_SUMMARIES[intent],
            "message_type": event["message_type"],
            "attachment_ids": [attachment["id"] for attachment in attachments],
            "context_resolved": True,
            "interaction_run_id": interaction.id,
            "observed_at": event.get("raw", {}).get("observed_at"),
        },
    )
    _mark_responded(conn, interaction.id)
    if prompt_id is not None:
        _mark_prompt_responded(conn, prompt_id)
    return _persist_outcome(
        conn, event_id, "review_candidate", interaction_run_id=interaction.id,
        candidate_id=candidate["id"],
    )


def _endpoint_for_stored_event(conn, provider, stored_event: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    endpoint_id = stored_event.get("endpoint_id")
    if not endpoint_id:
        return None
    row = conn.execute(
        "SELECT * FROM communication_endpoints WHERE id = ? AND provider = ? AND status = 'active'",
        (endpoint_id, provider.name),
    ).fetchone()
    return dict(row) if row is not None else None


def _unprompted_interpretation_context(
    conn, provider_name: str, endpoint: Dict[str, Any], event: Dict[str, Any],
) -> Optional[tuple[str, str]]:
    """Return one verified farmer/worker profile+allocation for direct media.

    This remains intentionally stricter than endpoint lookup: one person can
    have more than one profile or allocation, and neither ambiguity is safe to
    resolve from a WhatsApp message.  The later worker repeats the same
    authority and relational checks immediately before model I/O.
    """
    if (
        event.get("event_type") != "message_inbound"
        or not isinstance(event.get("attachments"), list)
        or not event["attachments"]
    ):
        return None
    profiles = conn.execute(
        """SELECT profile.id, profile.portal_id
           FROM communication_profiles profile
           JOIN communication_endpoint_verifications verification
             ON verification.profile_id = profile.id
            AND verification.endpoint_id = ?
            AND verification.status = 'active'
           WHERE profile.person_id = ? AND profile.status = 'active'""",
        (endpoint["id"], endpoint["person_id"]),
    ).fetchall()
    matches: list[tuple[str, str]] = []
    for profile in profiles:
        resolution = resolve_communication_endpoint(
            conn, provider_name, endpoint["address"], profile["portal_id"],
        )
        if (
            resolution.state in {"eligible_farmer", "eligible_field_worker"}
            and resolution.person_id == endpoint["person_id"]
            and resolution.endpoint_id == endpoint["id"]
            and len(resolution.allocation_ids) == 1
        ):
            matches.append((profile["id"], resolution.allocation_ids[0]))
    return matches[0] if len(matches) == 1 else None


def _intent(event: Dict[str, Any]) -> Optional[str]:
    provided = event.get("intent")
    if isinstance(provided, str) and provided in _INTENTS:
        return provided
    text = event.get("text")
    if not isinstance(text, str):
        return None
    return _EXACT_TEXT_INTENTS.get(text.strip().casefold())


def _confirmation_intent(event: Dict[str, Any]) -> Optional[str]:
    """Return only exact sender confirmation text, never a reaction/intention hint."""
    if event.get("event_type") != "message_inbound" or event.get("message_type") != "text":
        return None
    text = event.get("text")
    if not isinstance(text, str):
        return None
    token = text.strip().casefold()
    return {"yes": "confirm", "no": "decline"}.get(token)


def _review(conn, event_id: str, state: str, reason: str, **references: Optional[str]) -> InboundOutcome:
    persistence.create_inbound_review(conn, event_id, state, reason)
    return _persist_outcome(conn, event_id, state, **references)


def _persist_outcome(conn, event_id: str, kind: str, **references: Optional[str]) -> InboundOutcome:
    stored = persistence.create_inbound_outcome(conn, event_id, kind, **references)
    persistence.update_event_status(conn, event_id, "review_required" if kind != "opt_out" else "processed")
    return _outcome(stored)


def _outcome(row: Dict[str, Any]) -> InboundOutcome:
    return InboundOutcome(
        event_id=row["event_id"], kind=row["kind"],
        interaction_run_id=row.get("interaction_run_id"), candidate_id=row.get("candidate_id"),
    )


def _mark_responded(conn, interaction_run_id: str) -> None:
    if complete_workflow_response(conn, interaction_run_id):
        return
    try:
        mark_interaction_responded(conn, interaction_run_id)
    except ValueError:
        # A duplicate/recovery may observe the run after it has already closed.
        pass


def _mark_prompt_responded(conn, prompt_id: str) -> None:
    prompt = conn.execute("SELECT status FROM communication_prompts WHERE id = ?", (prompt_id,)).fetchone()
    if prompt is not None and prompt["status"] in {"accepted", "scheduled", "delivered"}:
        persistence.update_prompt(conn, prompt_id, "responded")


def _recover_candidate_lifecycle(conn, candidate: Dict[str, Any]) -> Optional[str]:
    """Finish local lifecycle bookkeeping after a crash before receipt completion."""
    if candidate.get("prompt_id"):
        _mark_prompt_responded(conn, candidate["prompt_id"])
    # Drafts were created by the pre-existing review-candidate API.  They may
    # be malformed historical rows, so no recovery path is allowed to infer a
    # run from endpoint history.
    try:
        interaction_run_id = json.loads(candidate["draft_json"]).get("interaction_run_id")
    except (TypeError, ValueError):
        interaction_run_id = None
    if isinstance(interaction_run_id, str):
        _mark_responded(conn, interaction_run_id)
        return interaction_run_id
    return None


def _revoke_interaction_scope(conn, interaction) -> None:
    """Atomically revoke exact scope and arbitrate every matching future send.

    Suppression takes the durable outbox row lock first, then consent/audit are
    mutated in the same transaction.  A final-send gate therefore either wins
    before this transaction (and the opt-out never claims suppression) or is
    blocked until the committed suppression makes its conditional gate fail.
    """
    if interaction.profile_id is None or interaction.allocation_id is None:
        return
    purpose = _interaction_purpose(conn, interaction.id)
    if purpose is None:
        return
    endpoint = conn.execute(
        "SELECT person_id FROM communication_endpoints WHERE id = ?", (interaction.endpoint_id,),
    ).fetchone()
    if endpoint is None:
        return
    conn.execute("BEGIN IMMEDIATE")
    try:
        active = conn.execute(
            """SELECT 1 FROM communication_scoped_consents
               WHERE profile_id = ? AND endpoint_id = ? AND purpose = ?
                 AND scope_type = 'crop_allocation' AND scope_id = ?
                 AND channel = 'whatsapp' AND status = 'active'""",
            (interaction.profile_id, interaction.endpoint_id, purpose, interaction.allocation_id),
        ).fetchone()
        if active is None:
            conn.commit()
            return
        _suppress_future_runs(conn, interaction, commit=False)
        persistence.set_scoped_consent(
            conn, interaction.profile_id, interaction.endpoint_id, purpose,
            "crop_allocation", interaction.allocation_id, False,
            "exact inbound interaction opt-out", endpoint["person_id"], commit=False,
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def _suppress_future_runs(conn, interaction, *, commit: bool = True) -> None:
    if interaction.allocation_id is None:
        return
    purpose = _interaction_purpose(conn, interaction.id)
    if purpose is None:
        return
    rows = conn.execute(
        """SELECT run.id, run.legacy_prompt_id
           FROM communication_interaction_runs run
           LEFT JOIN communication_workflow_versions workflow ON workflow.id = run.workflow_version_id
           LEFT JOIN communication_prompts prompt ON prompt.id = run.legacy_prompt_id
           LEFT JOIN communication_templates legacy_template ON legacy_template.id = prompt.template_id
           WHERE run.endpoint_id = ?
             AND ((? IS NULL AND run.profile_id IS NULL) OR run.profile_id = ?)
             AND run.allocation_id = ? AND run.status IN ('ready', 'dispatching')
             AND COALESCE(workflow.purpose, legacy_template.purpose) = ?""",
        (
            interaction.endpoint_id, interaction.profile_id, interaction.profile_id,
            interaction.allocation_id, purpose,
        ),
    ).fetchall()
    for row in rows:
        entry, _created = persistence.create_outbox_entry(
            conn, row["id"], row["legacy_prompt_id"], commit=commit,
        )
        if entry["status"] in {"pending", "dispatching"} and persistence.suppress_outbox_if_unreserved(
            conn, row["id"], "scoped_opt_out", commit=commit,
        ):
            conn.execute(
                "UPDATE communication_interaction_runs SET status = 'cancelled' "
                "WHERE id = ? AND status IN ('ready', 'dispatching')",
                (row["id"],),
            )
            if commit:
                conn.commit()


def _interaction_purpose(conn, interaction_run_id: str) -> Optional[str]:
    row = conn.execute(
        """SELECT COALESCE(workflow.purpose, legacy_template.purpose) AS purpose
           FROM communication_interaction_runs run
           LEFT JOIN communication_workflow_versions workflow ON workflow.id = run.workflow_version_id
           LEFT JOIN communication_prompts prompt ON prompt.id = run.legacy_prompt_id
           LEFT JOIN communication_templates legacy_template ON legacy_template.id = prompt.template_id
           WHERE run.id = ?""",
        (interaction_run_id,),
    ).fetchone()
    return row["purpose"] if row is not None and isinstance(row["purpose"], str) else None
