"""Phone-free handoff from code-defined group agents to existing workflows.

The agent ledger freezes canonical people and why they were selected. It does
not select an endpoint, grant consent, or send a message. The communications
workflow remains responsible for current identity, scope, consent, template,
quiet-hour, frequency, outbox, and provider gates.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
import sqlite3
import uuid
from typing import Mapping, Optional, Union

from ffl.communications import workflows
from ffl.services.agent_registry import AgentDefinition, definition as get_agent_definition
from ffl.services.operating_groups import resolve_audience


@dataclass(frozen=True)
class AgentRun:
    id: str
    portal_id: str
    agent_key: str
    agent_version: int
    scheduled_for: str
    status: str
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class AgentRunRecipient:
    id: str
    run_id: str
    person_id: str
    recipient_role: str
    group_reasons: tuple[str, ...]
    status: str
    suppression_reason: Optional[str]


@dataclass(frozen=True)
class AgentExecution:
    status: str
    run: Optional[AgentRun]
    recipients: tuple[AgentRunRecipient, ...]
    workflow_run_ids: tuple[str, ...]
    created_workflow_runs: tuple[workflows.WorkflowRun, ...]


def plan_agent_run(
    conn,
    *,
    agent_key: str,
    portal_id: str,
    scheduled_for: Union[datetime, str],
    now: Optional[Union[datetime, str]] = None,
) -> AgentRun:
    """Freeze one idempotent person-level audience for an enabled code agent."""
    agent = get_agent_definition(agent_key)
    if not agent.enabled:
        raise ValueError("agent is disabled in code")
    portal_id = _identifier(portal_id, "portal_id")
    _require_active_portal(conn, portal_id)
    scheduled = _instant(scheduled_for, "scheduled_for")
    created = _instant(now, "now") if now is not None else datetime.now(timezone.utc)
    existing = _run_for_schedule(
        conn, portal_id, agent.key, agent.version, scheduled.isoformat(),
    )
    if existing is not None:
        return existing

    audience = resolve_audience(
        conn, portal_id=portal_id, group_keys=agent.group_keys,
        recipient_roles=agent.recipient_roles, as_of=created,
    )
    people = _recipient_roles(conn, portal_id, audience.person_ids)
    run_id = str(uuid.uuid4())
    status = "planned" if people else "suppressed"
    timestamp = created.isoformat()
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            """INSERT INTO operating_agent_runs
               (id, portal_id, agent_key, agent_version, definition_json,
                scheduled_for, status, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                run_id, portal_id, agent.key, agent.version,
                _json(_definition_snapshot(agent)), scheduled.isoformat(), status,
                timestamp, timestamp,
            ),
        )
        for person_id in sorted(people):
            reasons = audience.membership_reasons.get(person_id, ())
            if not reasons:
                continue
            conn.execute(
                """INSERT INTO operating_agent_run_recipients
                   (id, run_id, person_id, recipient_role, group_reasons_json,
                    status, suppression_reason, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, 'selected', NULL, ?, ?)""",
                (
                    str(uuid.uuid4()), run_id, person_id, people[person_id],
                    _json(list(reasons)), timestamp, timestamp,
                ),
            )
        conn.commit()
    except sqlite3.IntegrityError:
        conn.rollback()
        winner = _run_for_schedule(
            conn, portal_id, agent.key, agent.version, scheduled.isoformat(),
        )
        if winner is None:
            raise
        return winner
    except Exception:
        conn.rollback()
        raise
    return agent_run(conn, run_id)


def execute_weekly_reflection_agent(
    conn,
    *,
    portal_id: str,
    workflow_version_id: str,
    scheduled_for: Union[datetime, str],
    now: Optional[Union[datetime, str]] = None,
) -> AgentExecution:
    """Hand one group-scoped weekly reflection run to existing workflow runs.

    Production remains dark while the code definition is disabled. Tests can
    replace the code registry entry to prove the complete handoff without a
    runtime flag or database-authored rule.
    """
    agent = get_agent_definition("weekly-farm-reflection")
    if not agent.enabled:
        return AgentExecution("disabled", None, (), (), ())
    if (
        agent.channel != "whatsapp_direct"
        or agent.trigger_kind != "weekly"
        or agent.recipient_roles != ("farmer",)
    ):
        raise ValueError("weekly reflection agent definition is incompatible")
    version = workflows.workflow_version(conn, workflow_version_id)
    portal_id = _identifier(portal_id, "portal_id")
    if version.audience.get("portal_id") != portal_id or version.purpose != "weekly_farmer_checkin":
        raise ValueError("weekly workflow does not match the agent portal and purpose")
    due = _instant(scheduled_for, "scheduled_for")
    authority_now = _instant(now, "now") if now is not None else datetime.now(timezone.utc)
    run = plan_agent_run(
        conn, agent_key=agent.key, portal_id=portal_id,
        scheduled_for=_weekly_run_instant(due), now=authority_now,
    )
    recipients = agent_run_recipients(conn, run.id)
    if run.status in {"suppressed", "completed", "cancelled"}:
        return _execution(conn, run.id)

    current = resolve_audience(
        conn, portal_id=portal_id, group_keys=agent.group_keys,
        recipient_roles=agent.recipient_roles, as_of=authority_now,
    )
    current_people = set(current.person_ids)
    timestamp = authority_now.isoformat()
    for recipient in recipients:
        if recipient.person_id not in current_people:
            _suppress_recipient(
                conn, recipient.id, "group_membership_inactive", timestamp,
            )
    conn.commit()
    recipient_ids = {
        recipient.person_id: recipient.id
        for recipient in agent_run_recipients(conn, run.id)
        if recipient.status == "selected"
    }
    created_workflow_runs = workflows.create_workflow_runs(
        conn, version.id, due_at=due, now=now,
        agent_recipient_ids=recipient_ids,
    )

    for recipient in agent_run_recipients(conn, run.id):
        if recipient.status != "selected":
            continue
        linked = conn.execute(
            """SELECT 1 FROM operating_agent_workflow_links
               WHERE run_recipient_id = ? LIMIT 1""",
            (recipient.id,),
        ).fetchone()
        if linked is not None:
            conn.execute(
                """UPDATE operating_agent_run_recipients
                   SET status = 'handed_off', updated_at = ?
                   WHERE id = ? AND status = 'selected'""",
                (timestamp, recipient.id),
            )
    link_count = conn.execute(
        """SELECT COUNT(*) AS total
           FROM operating_agent_workflow_links link
           JOIN operating_agent_run_recipients recipient
             ON recipient.id = link.run_recipient_id
           WHERE recipient.run_id = ?""",
        (run.id,),
    ).fetchone()["total"]
    selected_count = conn.execute(
        """SELECT COUNT(*) AS total FROM operating_agent_run_recipients
           WHERE run_id = ? AND status = 'selected'""",
        (run.id,),
    ).fetchone()["total"]
    run_status = (
        "handed_off" if int(link_count)
        else "planned" if int(selected_count)
        else "suppressed"
    )
    conn.execute(
        """UPDATE operating_agent_runs SET status = ?, updated_at = ?
           WHERE id = ? AND status IN ('planned', 'handed_off')""",
        (run_status, timestamp, run.id),
    )
    conn.commit()
    return _execution(conn, run.id, created_workflow_runs=created_workflow_runs)


def agent_workflow_send_allowed(
    conn,
    workflow_run_id: str,
    *,
    now: Optional[Union[datetime, str]] = None,
) -> bool:
    """Recheck group authority at the actual pre-send instant.

    Legacy workflow runs have no agent link and retain their existing policy
    behavior. A linked run fails closed if its frozen definition or current
    group authority no longer matches.
    """
    workflow_run_id = _identifier(workflow_run_id, "workflow_run_id")
    authority_now = _instant(now, "now") if now is not None else datetime.now(timezone.utc)
    rows = conn.execute(
        """SELECT run.portal_id, run.agent_key, run.agent_version,
                  run.definition_json, run.status AS run_status,
                  recipient.person_id, recipient.recipient_role,
                  recipient.status AS recipient_status
           FROM operating_agent_workflow_links link
           JOIN operating_agent_run_recipients recipient
             ON recipient.id = link.run_recipient_id
           JOIN operating_agent_runs run ON run.id = recipient.run_id
           WHERE link.workflow_run_id = ?
           LIMIT 2""",
        (workflow_run_id,),
    ).fetchall()
    if not rows:
        return True
    if len(rows) != 1:
        return False
    row = rows[0]
    if row["run_status"] != "handed_off" or row["recipient_status"] != "handed_off":
        return False
    try:
        current = get_agent_definition(str(row["agent_key"]))
        frozen = _object(row["definition_json"])
        if (
            not current.enabled
            or current.version != int(row["agent_version"])
            or _definition_snapshot(current) != frozen
        ):
            return False
        audience = resolve_audience(
            conn, portal_id=str(row["portal_id"]), group_keys=current.group_keys,
            recipient_roles=current.recipient_roles, as_of=authority_now,
        )
    except (TypeError, ValueError):
        return False
    return str(row["person_id"]) in audience.person_ids


def agent_run(conn, run_id: str) -> AgentRun:
    row = conn.execute(
        "SELECT * FROM operating_agent_runs WHERE id = ?",
        (_identifier(run_id, "agent_run_id"),),
    ).fetchone()
    if row is None:
        raise ValueError("agent run does not exist")
    return _run(row)


def agent_run_recipients(conn, run_id: str) -> tuple[AgentRunRecipient, ...]:
    rows = conn.execute(
        """SELECT * FROM operating_agent_run_recipients
           WHERE run_id = ? ORDER BY person_id, id""",
        (_identifier(run_id, "agent_run_id"),),
    ).fetchall()
    return tuple(_recipient(row) for row in rows)


def _execution(
    conn,
    run_id: str,
    *,
    created_workflow_runs: tuple[workflows.WorkflowRun, ...] = (),
) -> AgentExecution:
    run = agent_run(conn, run_id)
    recipients = agent_run_recipients(conn, run_id)
    rows = conn.execute(
        """SELECT link.workflow_run_id
           FROM operating_agent_workflow_links link
           JOIN operating_agent_run_recipients recipient
             ON recipient.id = link.run_recipient_id
           WHERE recipient.run_id = ? ORDER BY link.workflow_run_id""",
        (run_id,),
    ).fetchall()
    return AgentExecution(
        run.status, run, recipients,
        tuple(str(row["workflow_run_id"]) for row in rows),
        created_workflow_runs,
    )


def _run_for_schedule(
    conn, portal_id: str, agent_key: str, agent_version: int, scheduled_for: str,
) -> Optional[AgentRun]:
    row = conn.execute(
        """SELECT * FROM operating_agent_runs
           WHERE portal_id = ? AND agent_key = ? AND agent_version = ?
             AND scheduled_for = ?""",
        (portal_id, agent_key, agent_version, scheduled_for),
    ).fetchone()
    return _run(row) if row is not None else None


def _recipient_roles(
    conn, portal_id: str, person_ids: tuple[str, ...],
) -> Mapping[str, str]:
    if not person_ids:
        return {}
    placeholders = ",".join("?" for _ in person_ids)
    rows = conn.execute(
        """SELECT person_id, portal_role FROM portal_memberships
           WHERE portal_id = ? AND membership_status = 'active'
             AND person_id IN ({0})""".format(placeholders),
        (portal_id, *person_ids),
    ).fetchall()
    result = {}
    for row in rows:
        role = "admin" if row["portal_role"] in {"owner", "admin"} else row["portal_role"]
        if role in {"admin", "field_worker", "farmer"}:
            result[str(row["person_id"])] = str(role)
    return result


def _suppress_recipient(conn, recipient_id: str, reason: str, timestamp: str) -> None:
    conn.execute(
        """UPDATE operating_agent_run_recipients
           SET status = 'suppressed', suppression_reason = ?, updated_at = ?
           WHERE id = ? AND status = 'selected'""",
        (reason, timestamp, recipient_id),
    )


def _definition_snapshot(agent: AgentDefinition) -> dict[str, object]:
    return {
        "key": agent.key,
        "version": agent.version,
        "name": agent.name,
        "description": agent.description,
        "trigger_kind": agent.trigger_kind,
        "trigger_label": agent.trigger_label,
        "group_keys": list(agent.group_keys),
        "recipient_roles": list(agent.recipient_roles),
        "channel": agent.channel,
        "template_key": agent.template_key,
        "enabled": agent.enabled,
    }


def _run(row) -> AgentRun:
    return AgentRun(
        id=str(row["id"]), portal_id=str(row["portal_id"]),
        agent_key=str(row["agent_key"]), agent_version=int(row["agent_version"]),
        scheduled_for=str(row["scheduled_for"]), status=str(row["status"]),
        created_at=str(row["created_at"]), updated_at=str(row["updated_at"]),
    )


def _recipient(row) -> AgentRunRecipient:
    reasons = _array(row["group_reasons_json"])
    return AgentRunRecipient(
        id=str(row["id"]), run_id=str(row["run_id"]),
        person_id=str(row["person_id"]), recipient_role=str(row["recipient_role"]),
        group_reasons=tuple(str(reason) for reason in reasons),
        status=str(row["status"]), suppression_reason=row["suppression_reason"],
    )


def _require_active_portal(conn, portal_id: str) -> None:
    row = conn.execute(
        "SELECT status FROM customer_portals WHERE id = ?", (portal_id,),
    ).fetchone()
    if row is None or row["status"] != "active":
        raise ValueError("agent run requires an active portal")


def _identifier(value: object, name: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > 128:
        raise ValueError(f"{name} must be non-empty text up to 128 characters")
    return value.strip()


def _instant(value: Union[datetime, str], name: str) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as error:
            raise ValueError(f"{name} must be an ISO timestamp") from error
    else:
        raise ValueError(f"{name} must be an ISO timestamp")
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{name} must include a timezone")
    return parsed.astimezone(timezone.utc)


def _weekly_run_instant(due: datetime) -> datetime:
    """Canonicalize every worker tick in one ISO week to one agent run."""
    midnight = due.replace(hour=0, minute=0, second=0, microsecond=0)
    return midnight - timedelta(days=midnight.weekday())


def _json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _object(value: object) -> dict[str, object]:
    if isinstance(value, dict):
        return value
    parsed = json.loads(str(value))
    if not isinstance(parsed, dict):
        raise ValueError("agent definition snapshot must be an object")
    return parsed


def _array(value: object) -> list[object]:
    if isinstance(value, list):
        return value
    parsed = json.loads(str(value))
    if not isinstance(parsed, list) or not parsed:
        raise ValueError("agent group reasons must be a non-empty array")
    return parsed
