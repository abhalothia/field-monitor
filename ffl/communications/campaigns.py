"""Bounded weekly campaign scheduling, reminders, and escalation state.

This module is the orchestration layer around the existing immutable workflow,
interaction, and outbox primitives.  It never sends free-form content, stores a
raw context token, or bypasses the final mutable consent/policy gate.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import sqlite3
from typing import Any, Callable, Dict, Optional, Tuple, Union

from ffl.communications import persistence
from ffl.communications.interactions import create_interaction_run
from ffl.communications.outbox import DispatchResult, dispatch_ready_interaction
from ffl.communications.workflows import WorkflowRun, workflow_version
from ffl.services.agent_execution import execute_weekly_reflection_agent


@dataclass(frozen=True)
class CampaignStepResult:
    step_id: str
    kind: str
    status: str
    interaction_run_id: Optional[str] = None


def schedule_due_weekly_workflows(
    conn,
    now: Union[datetime, str],
) -> Tuple[WorkflowRun, ...]:
    """Capture this week's due runs for every published bounded workflow.

    The workflow-run uniqueness constraint makes this safe on every worker
    tick and across concurrent workers.  Audience, identity, relationship,
    consent, quiet-hours, and weekly-window checks remain in ``workflows``.
    """
    instant = _instant(now)
    versions = conn.execute(
        """SELECT id FROM communication_workflow_versions
           WHERE status = 'published' AND purpose = 'weekly_farmer_checkin'
           ORDER BY published_at, id""",
    ).fetchall()
    captured = []
    for version_row in versions:
        version = workflow_version(conn, version_row["id"])
        portal_id = version.audience.get("portal_id")
        if not isinstance(portal_id, str):
            continue
        execution = execute_weekly_reflection_agent(
            conn, portal_id=portal_id, workflow_version_id=version.id,
            scheduled_for=instant, now=instant,
        )
        captured.extend(execution.created_workflow_runs)
    return tuple(captured)


def process_due_workflow_steps(
    conn,
    provider,
    now: Union[datetime, str],
    *,
    clock: Optional[Callable[[], datetime]] = None,
) -> Tuple[CampaignStepResult, ...]:
    """Advance due reminders and internal escalations once.

    A reminder interaction is captured and bound to its step transactionally,
    then dispatched by the same exactly-once outbox used by initial messages.
    Pending work is cancelled after a correlated response, workflow pause,
    scoped opt-out, or a terminally suppressed initial dispatch.
    """
    instant = _instant(now)
    _cancel_ineligible_steps(conn, instant)
    results = []
    reminders = conn.execute(
        """SELECT id FROM communication_workflow_run_steps
           WHERE kind = 'reminder' AND status IN ('pending', 'ready') AND due_at <= ?
           ORDER BY due_at, workflow_run_id, sequence_number""",
        (instant.isoformat(),),
    ).fetchall()
    for row in reminders:
        prepared = _prepare_reminder(conn, row["id"], instant)
        if prepared is None:
            current = _step(conn, row["id"])
            if current is not None and current["status"] not in {"pending", "ready"}:
                results.append(_result(current))
            continue
        dispatch = dispatch_ready_interaction(
            conn, provider, prepared["interaction_run_id"], instant, clock=clock,
        )
        current = _record_reminder_dispatch(conn, prepared["id"], dispatch, instant)
        results.append(_result(current))

    escalations = conn.execute(
        """SELECT step.id
           FROM communication_workflow_run_steps step
           JOIN communication_workflow_runs run ON run.id = step.workflow_run_id
           JOIN communication_workflow_versions workflow ON workflow.id = run.workflow_version_id
           JOIN communication_outbox initial_outbox ON initial_outbox.interaction_run_id = run.interaction_run_id
           WHERE step.kind = 'escalation' AND step.status = 'pending' AND step.due_at <= ?
             AND workflow.status = 'published' AND initial_outbox.status = 'dispatched'
             AND NOT EXISTS (
                 SELECT 1 FROM communication_interaction_runs response
                 LEFT JOIN communication_workflow_run_steps response_step
                   ON response_step.interaction_run_id = response.id
                 WHERE response.status = 'responded'
                   AND (response.id = run.interaction_run_id OR response_step.workflow_run_id = run.id)
             )
           ORDER BY step.due_at, step.workflow_run_id, step.sequence_number""",
        (instant.isoformat(),),
    ).fetchall()
    for row in escalations:
        cursor = conn.execute(
            """UPDATE communication_workflow_run_steps
               SET status = 'open', updated_at = ?
               WHERE id = ? AND status = 'pending'""",
            (instant.isoformat(), row["id"]),
        )
        conn.commit()
        if cursor.rowcount == 1:
            results.append(_result(_step(conn, row["id"])))
    return tuple(results)


def complete_workflow_response(conn, interaction_run_id: str) -> bool:
    """Close one correlated weekly run and cancel every unsent sibling step.

    The current response and reminder cancellation share one transaction.  A
    reminder whose final provider attempt was already reserved remains
    truthful and is not reported as cancelled.
    """
    workflow = _workflow_for_interaction(conn, interaction_run_id)
    if workflow is None:
        return False
    conn.execute("BEGIN IMMEDIATE")
    try:
        current = conn.execute(
            "SELECT status FROM communication_interaction_runs WHERE id = ?",
            (interaction_run_id,),
        ).fetchone()
        if current is None or current["status"] not in {"dispatched", "responded"}:
            conn.rollback()
            return False
        if current["status"] == "dispatched":
            conn.execute(
                "UPDATE communication_interaction_runs SET status = 'responded' WHERE id = ?",
                (interaction_run_id,),
            )
        timestamp = datetime.now(timezone.utc).isoformat()
        pending = conn.execute(
            """SELECT id, interaction_run_id, status
               FROM communication_workflow_run_steps
               WHERE workflow_run_id = ? AND status IN ('pending', 'ready')
               ORDER BY sequence_number""",
            (workflow["workflow_run_id"],),
        ).fetchall()
        for step in pending:
            sibling_id = step["interaction_run_id"]
            if sibling_id is None:
                conn.execute(
                    """UPDATE communication_workflow_run_steps
                       SET status = 'cancelled', updated_at = ? WHERE id = ? AND status = 'pending'""",
                    (timestamp, step["id"]),
                )
                continue
            if sibling_id == interaction_run_id:
                continue
            entry, _created = persistence.create_outbox_entry(conn, sibling_id, commit=False)
            if entry["status"] in {"pending", "dispatching"} and persistence.suppress_outbox_if_unreserved(
                conn, sibling_id, "workflow_response_received", commit=False,
            ):
                conn.execute(
                    """UPDATE communication_interaction_runs SET status = 'cancelled'
                       WHERE id = ? AND status IN ('ready', 'dispatching')""",
                    (sibling_id,),
                )
                conn.execute(
                    """UPDATE communication_workflow_run_steps
                       SET status = 'cancelled', updated_at = ? WHERE id = ?""",
                    (timestamp, step["id"]),
                )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return True


def workflow_run_overview(
    conn,
    *,
    portal_id: Optional[str] = None,
    limit: int = 200,
) -> Tuple[Dict[str, Any], ...]:
    """Return a contact-free manager view of weekly run and step state."""
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 500:
        raise ValueError("workflow run limit is invalid")
    filters = "WHERE profile.portal_id = ?" if portal_id is not None else ""
    params = (portal_id, limit) if portal_id is not None else (limit,)
    rows = conn.execute(
        """SELECT run.id, run.profile_id, profile.portal_id, profile.person_id,
                  person.name AS person_name, run.allocation_id, allocation.crop_name,
                  run.workflow_version_id, run.weekly_window, interaction.status AS interaction_status,
                  run.created_at
           FROM communication_workflow_runs run
           JOIN communication_profiles profile ON profile.id = run.profile_id
           JOIN people person ON person.id = profile.person_id
           JOIN crop_allocations allocation ON allocation.id = run.allocation_id
           JOIN communication_interaction_runs interaction ON interaction.id = run.interaction_run_id
           """ + filters + " ORDER BY run.created_at DESC, run.id DESC LIMIT ?",
        params,
    ).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        item["steps"] = [dict(step) for step in conn.execute(
            """SELECT id, sequence_number, kind, due_at, status, owner_id,
                      resolved_by_person_id, resolution_note, updated_at
               FROM communication_workflow_run_steps
               WHERE workflow_run_id = ? ORDER BY sequence_number""",
            (row["id"],),
        ).fetchall()]
        result.append(item)
    return tuple(result)


def resolve_workflow_escalation(
    conn,
    step_id: str,
    resolved_by_person_id: str,
    resolution_note: str,
) -> Dict[str, Any]:
    if not isinstance(resolution_note, str) or not resolution_note.strip() or len(resolution_note) > 500:
        raise ValueError("escalation resolution note is invalid")
    person = conn.execute(
        "SELECT role FROM people WHERE id = ?", (resolved_by_person_id,),
    ).fetchone()
    if person is None:
        raise ValueError("escalation resolver does not exist")
    timestamp = datetime.now(timezone.utc).isoformat()
    cursor = conn.execute(
        """UPDATE communication_workflow_run_steps
           SET status = 'resolved', resolved_by_person_id = ?, resolution_note = ?, updated_at = ?
           WHERE id = ? AND kind = 'escalation' AND status = 'open'""",
        (resolved_by_person_id, resolution_note.strip(), timestamp, step_id),
    )
    conn.commit()
    if cursor.rowcount != 1:
        raise ValueError("open workflow escalation does not exist")
    return dict(_step(conn, step_id))


def _prepare_reminder(conn, step_id: str, now: datetime):
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = conn.execute(
            """SELECT step.*, run.profile_id, run.endpoint_id, run.allocation_id,
                      run.workflow_version_id, initial.expires_at,
                      workflow.expected_intents_json, workflow.status AS workflow_status,
                      initial_outbox.status AS initial_outbox_status
               FROM communication_workflow_run_steps step
               JOIN communication_workflow_runs run ON run.id = step.workflow_run_id
               JOIN communication_workflow_versions workflow ON workflow.id = run.workflow_version_id
               JOIN communication_interaction_runs initial ON initial.id = run.interaction_run_id
               LEFT JOIN communication_outbox initial_outbox
                 ON initial_outbox.interaction_run_id = run.interaction_run_id
               WHERE step.id = ? AND step.kind = 'reminder'""",
            (step_id,),
        ).fetchone()
        if row is None or row["status"] not in {"pending", "ready"}:
            conn.rollback()
            return None
        if row["status"] == "ready":
            conn.commit()
            return dict(row)
        if row["workflow_status"] != "published" or row["initial_outbox_status"] in {"failed", "suppressed"}:
            conn.execute(
                "UPDATE communication_workflow_run_steps SET status = 'cancelled', updated_at = ? WHERE id = ?",
                (now.isoformat(), step_id),
            )
            conn.commit()
            return None
        if row["initial_outbox_status"] != "dispatched" or _run_has_response(conn, row["workflow_run_id"]):
            conn.rollback()
            return None
        expiry = _instant(row["expires_at"])
        if now >= expiry:
            conn.execute(
                "UPDATE communication_workflow_run_steps SET status = 'cancelled', updated_at = ? WHERE id = ?",
                (now.isoformat(), step_id),
            )
            conn.commit()
            return None
        expected_intents = _json_array(row["expected_intents_json"])
        interaction = create_interaction_run(
            conn,
            row["profile_id"],
            row["endpoint_id"],
            allocation_id=row["allocation_id"],
            workflow_version_id=row["workflow_version_id"],
            expected_intents=expected_intents,
            created_at=now,
            expires_at=expiry,
            commit=False,
        )
        cursor = conn.execute(
            """UPDATE communication_workflow_run_steps
               SET interaction_run_id = ?, status = 'ready', updated_at = ?
               WHERE id = ? AND status = 'pending' AND interaction_run_id IS NULL""",
            (interaction.id, now.isoformat(), step_id),
        )
        if cursor.rowcount != 1:
            conn.rollback()
            return None
        conn.commit()
        prepared = _step(conn, step_id)
        return prepared
    except sqlite3.IntegrityError:
        conn.rollback()
        prepared = _step(conn, step_id)
        return prepared if prepared is not None and prepared["status"] == "ready" else None
    except Exception:
        conn.rollback()
        raise


def _record_reminder_dispatch(
    conn, step_id: str, dispatch: DispatchResult, now: datetime,
):
    desired = dispatch.status if dispatch.status in {
        "dispatched", "suppressed", "failed", "unknown",
    } else None
    if desired is not None:
        conn.execute(
            """UPDATE communication_workflow_run_steps SET status = ?, updated_at = ?
               WHERE id = ? AND status = 'ready'""",
            (desired, now.isoformat(), step_id),
        )
        conn.commit()
    return _step(conn, step_id)


def _cancel_ineligible_steps(conn, now: datetime) -> None:
    rows = conn.execute(
        """SELECT run.id, workflow.status AS workflow_status,
                  initial_outbox.status AS initial_outbox_status
           FROM communication_workflow_runs run
           JOIN communication_workflow_versions workflow ON workflow.id = run.workflow_version_id
           LEFT JOIN communication_outbox initial_outbox
             ON initial_outbox.interaction_run_id = run.interaction_run_id
           WHERE EXISTS (
               SELECT 1 FROM communication_workflow_run_steps step
               WHERE step.workflow_run_id = run.id AND step.status IN ('pending', 'ready')
           )""",
    ).fetchall()
    for row in rows:
        if (
            row["workflow_status"] != "published"
            or row["initial_outbox_status"] in {"failed", "suppressed"}
            or _run_has_response(conn, row["id"])
        ):
            _cancel_run_steps(conn, row["id"], now)


def _cancel_run_steps(conn, workflow_run_id: str, now: datetime) -> None:
    conn.execute("BEGIN IMMEDIATE")
    try:
        rows = conn.execute(
            """SELECT id, interaction_run_id, status
               FROM communication_workflow_run_steps
               WHERE workflow_run_id = ? AND status IN ('pending', 'ready')""",
            (workflow_run_id,),
        ).fetchall()
        for row in rows:
            if row["interaction_run_id"] is None:
                conn.execute(
                    "UPDATE communication_workflow_run_steps SET status = 'cancelled', updated_at = ? WHERE id = ?",
                    (now.isoformat(), row["id"]),
                )
                continue
            entry, _created = persistence.create_outbox_entry(
                conn, row["interaction_run_id"], commit=False,
            )
            if entry["status"] in {"pending", "dispatching"} and persistence.suppress_outbox_if_unreserved(
                conn, row["interaction_run_id"], "workflow_no_longer_eligible", commit=False,
            ):
                conn.execute(
                    """UPDATE communication_interaction_runs SET status = 'cancelled'
                       WHERE id = ? AND status IN ('ready', 'dispatching')""",
                    (row["interaction_run_id"],),
                )
                conn.execute(
                    "UPDATE communication_workflow_run_steps SET status = 'cancelled', updated_at = ? WHERE id = ?",
                    (now.isoformat(), row["id"]),
                )
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def _workflow_for_interaction(conn, interaction_run_id: str):
    return conn.execute(
        """SELECT direct.id AS direct_run_id, parent.id AS parent_run_id,
                  COALESCE(direct.id, parent.id) AS workflow_run_id
           FROM communication_interaction_runs interaction
           LEFT JOIN communication_workflow_runs direct ON direct.interaction_run_id = interaction.id
           LEFT JOIN communication_workflow_run_steps step ON step.interaction_run_id = interaction.id
           LEFT JOIN communication_workflow_runs parent ON parent.id = step.workflow_run_id
           WHERE interaction.id = ? AND COALESCE(direct.id, parent.id) IS NOT NULL""",
        (interaction_run_id,),
    ).fetchone()


def _run_has_response(conn, workflow_run_id: str) -> bool:
    row = conn.execute(
        """SELECT 1
           FROM communication_workflow_runs run
           LEFT JOIN communication_workflow_run_steps step ON step.workflow_run_id = run.id
           LEFT JOIN communication_interaction_runs reminder ON reminder.id = step.interaction_run_id
           JOIN communication_interaction_runs initial ON initial.id = run.interaction_run_id
           WHERE run.id = ? AND (initial.status = 'responded' OR reminder.status = 'responded')
           LIMIT 1""",
        (workflow_run_id,),
    ).fetchone()
    return row is not None


def _step(conn, step_id: str):
    return conn.execute(
        "SELECT * FROM communication_workflow_run_steps WHERE id = ?", (step_id,),
    ).fetchone()


def _result(row) -> CampaignStepResult:
    return CampaignStepResult(
        step_id=row["id"], kind=row["kind"], status=row["status"],
        interaction_run_id=row["interaction_run_id"],
    )


def _json_array(value: Any):
    import json

    parsed = json.loads(value) if isinstance(value, str) else value
    if not isinstance(parsed, list):
        raise ValueError("workflow expected intents are invalid")
    return parsed


def _instant(value: Union[datetime, str]) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as error:
            raise ValueError("campaign timestamp is invalid") from error
    else:
        raise ValueError("campaign timestamp is invalid")
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("campaign timestamp requires a timezone")
    return parsed.astimezone(timezone.utc)
