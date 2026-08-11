"""Daily, review-first WhatsApp farm reflections.

Hermes/LoopMessage is only the transport.  This module owns the typed daily
schedule, exact farm/allocation correlation, multimodal evidence trail, and
human review.  Reported condition scores are deterministic labels, never a
diagnosis or an automatic mutation of canonical farm truth.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
import hashlib
import json
import sqlite3
import uuid
from typing import Any, Mapping, Optional, Tuple, Union
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ffl.communications.identity import resolve_communication_endpoint
from ffl.communications.interactions import create_interaction_run
from ffl.communications.policy import may_dispatch
from ffl.communications.workflows import WorkflowRun


PURPOSE = "operational_campaign"
TRIGGER_KIND = "daily_farm_reflection"
QUESTIONS = (
    {"key": "crop_stage", "prompt": "What crop stage or field work changed today?"},
    {"key": "condition", "prompt": "Does the crop look on track, watch, or urgent?"},
    {"key": "support", "prompt": "What help or next action is needed?"},
)
_CONDITION_SCORES = {"on_track": 80, "watch": 55, "urgent": 25}


@dataclass(frozen=True)
class DailyReflectionWorkflow:
    id: str
    workflow_key: str
    portal_id: str
    template_id: str
    local_time: str
    status: str


def publish_daily_reflection_workflow(
    conn,
    *,
    owner_id: str,
    portal_id: str,
    template_id: str,
    local_time: str = "09:00",
) -> DailyReflectionWorkflow:
    """Publish one typed daily reflection workflow for an exact portal."""
    owner_id = _identifier(owner_id, "workflow owner")
    portal_id = _identifier(portal_id, "workflow portal")
    template_id = _identifier(template_id, "workflow template")
    dispatch_time = _local_time(local_time)
    if conn.execute("SELECT 1 FROM people WHERE id = ?", (owner_id,)).fetchone() is None:
        raise ValueError("workflow owner does not exist")
    portal = conn.execute(
        "SELECT status FROM customer_portals WHERE id = ?", (portal_id,),
    ).fetchone()
    if portal is None or portal["status"] != "active":
        raise ValueError("daily reflection workflow requires an active portal")
    template = conn.execute(
        "SELECT * FROM communication_templates WHERE id = ?", (template_id,),
    ).fetchone()
    if (
        template is None
        or template["purpose"] != PURPOSE
        or template["status"] != "published"
        or not template["provider_template_id"]
        or template["provider_approval_state"] != "approved"
    ):
        raise ValueError("daily reflection requires a published provider-approved operational template")

    workflow_key = "daily-farm-reflection:" + hashlib.sha256(
        portal_id.encode("utf-8"),
    ).hexdigest()[:24]
    existing = _daily_workflow(conn, workflow_key)
    if existing is not None and existing["status"] == "published":
        raise ValueError("a daily reflection workflow is already published for this portal")

    now = datetime.now(timezone.utc).isoformat()
    if existing is None:
        workflow_id = str(uuid.uuid4())
        version_number = 1
        conn.execute(
            "INSERT INTO communication_workflows (id, workflow_key, owner_id, created_at) VALUES (?, ?, ?, ?)",
            (workflow_id, workflow_key, owner_id, now),
        )
    else:
        workflow_id = existing["workflow_id"]
        version_number = int(conn.execute(
            "SELECT COALESCE(MAX(version), 0) AS maximum FROM communication_workflow_versions WHERE workflow_id = ?",
            (workflow_id,),
        ).fetchone()["maximum"]) + 1
    version_id = str(uuid.uuid4())
    trigger = {
        "kind": TRIGGER_KIND,
        "local_time": dispatch_time.strftime("%H:%M"),
        "questions": list(QUESTIONS),
        "requires": ["photo", "voice_memo"],
    }
    audience = {"portal_id": portal_id, "portal_role": "farmer", "active_allocation": True}
    conn.execute(
        """INSERT INTO communication_workflow_versions
           (id, workflow_id, version, purpose, owner_id, status, trigger_json, audience_json,
            template_id, expected_intents_json, response_deadline_hours, quiet_hours_json,
            frequency_cap, escalation_owner_id, created_at, published_at)
           VALUES (?, ?, ?, ?, ?, 'draft', ?, ?, ?, ?, 30, ?, 1, ?, ?, NULL)""",
        (
            version_id, workflow_id, version_number, PURPOSE, owner_id,
            _json(trigger), _json(audience), template_id,
            _json(["submit_evidence", "request_callback", "help", "opt_out"]),
            _json(["22:00", "06:00"]), owner_id, now,
        ),
    )
    conn.execute(
        "UPDATE communication_workflow_versions SET status = 'published', published_at = ? WHERE id = ?",
        (now, version_id),
    )
    conn.commit()
    return DailyReflectionWorkflow(
        version_id, workflow_key, portal_id, template_id,
        dispatch_time.strftime("%H:%M"), "published",
    )


def schedule_due_daily_reflections(
    conn, now: Union[datetime, str],
) -> Tuple[WorkflowRun, ...]:
    """Create at most one exact farm reflection per farmer/allocation/local day."""
    instant = _instant(now)
    versions = conn.execute(
        """SELECT version.*, workflow.workflow_key
           FROM communication_workflow_versions version
           JOIN communication_workflows workflow ON workflow.id = version.workflow_id
           WHERE version.status = 'published' AND version.purpose = ?
           ORDER BY version.created_at, version.id""",
        (PURPOSE,),
    ).fetchall()
    created: list[WorkflowRun] = []
    for version in versions:
        trigger = _object(version["trigger_json"])
        audience = _object(version["audience_json"])
        if trigger.get("kind") != TRIGGER_KIND:
            continue
        local_dispatch = _local_time(str(trigger.get("local_time", "")))
        portal_id = audience.get("portal_id")
        if audience != {"portal_id": portal_id, "portal_role": "farmer", "active_allocation": True}:
            continue
        for target in _eligible_targets(conn, version, str(portal_id), instant, local_dispatch):
            run = _create_daily_run(conn, version, target, instant)
            if run is not None:
                created.append(run)
    return tuple(created)


def is_daily_reflection_interaction(conn, interaction_run_id: str) -> bool:
    row = conn.execute(
        """SELECT version.trigger_json
           FROM communication_interaction_runs interaction
           JOIN communication_workflow_versions version ON version.id = interaction.workflow_version_id
           WHERE interaction.id = ? AND version.purpose = ?""",
        (interaction_run_id, PURPOSE),
    ).fetchone()
    return row is not None and _object(row["trigger_json"]).get("kind") == TRIGGER_KIND


def capture_reflection_candidate(
    conn, *, interaction_run_id: str, event_id: str, candidate_id: str,
) -> Optional[str]:
    """Append one exactly correlated inbound message to its daily reflection."""
    reflection = conn.execute(
        """SELECT reflection.id
           FROM communication_farm_reflections reflection
           JOIN communication_workflow_runs run ON run.id = reflection.workflow_run_id
           WHERE run.interaction_run_id = ?""",
        (interaction_run_id,),
    ).fetchone()
    if reflection is None:
        return None
    existing = conn.execute(
        "SELECT reflection_id FROM communication_farm_reflection_events WHERE event_id = ?",
        (event_id,),
    ).fetchone()
    if existing is not None:
        return str(existing["reflection_id"])
    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        """INSERT INTO communication_farm_reflection_events
           (id, reflection_id, event_id, candidate_id, captured_at)
           VALUES (?, ?, ?, ?, ?)""",
        (str(uuid.uuid4()), reflection["id"], event_id, candidate_id, now),
    )
    conn.execute(
        "UPDATE communication_farm_reflections SET updated_at = ? WHERE id = ? AND status = 'collecting'",
        (now, reflection["id"]),
    )
    conn.commit()
    return str(reflection["id"])


def review_reflection(
    conn,
    reflection_id: str,
    *,
    reviewer_id: str,
    crop_stage: str,
    condition: str,
    support_needed: str,
    summary: str,
) -> dict[str, Any]:
    """Publish reviewed answers and deterministic reported-health/completeness scores."""
    reflection_id = _identifier(reflection_id, "reflection_id")
    reviewer_id = _identifier(reviewer_id, "reviewer_id")
    crop_stage = _answer(crop_stage, "crop_stage")
    support_needed = _answer(support_needed, "support_needed")
    summary = _answer(summary, "summary", maximum=600)
    if condition not in _CONDITION_SCORES:
        raise ValueError("condition must be on_track, watch, or urgent")
    if conn.execute("SELECT 1 FROM people WHERE id = ?", (reviewer_id,)).fetchone() is None:
        raise ValueError("reflection reviewer does not exist")
    row = conn.execute(
        "SELECT * FROM communication_farm_reflections WHERE id = ?", (reflection_id,),
    ).fetchone()
    if row is None:
        raise ValueError("farm reflection does not exist")
    if row["status"] != "collecting":
        raise ValueError("only a collecting farm reflection can be reviewed")
    media = _reflection_media_counts(conn, reflection_id)
    completeness = 60 + (20 if media["photo_count"] else 0) + (20 if media["voice_count"] else 0)
    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        """UPDATE communication_farm_reflections
           SET status = 'reviewed', crop_stage_answer = ?, condition_answer = ?,
               support_answer = ?, reviewed_summary = ?, reported_health_score = ?,
               evidence_completeness_score = ?, reviewed_by_person_id = ?,
               reviewed_at = ?, updated_at = ?
           WHERE id = ? AND status = 'collecting'""",
        (
            crop_stage, condition, support_needed, summary, _CONDITION_SCORES[condition],
            completeness, reviewer_id, now, now, reflection_id,
        ),
    )
    # The correlated communication candidates are review inputs for this
    # reflection, not a second manager queue.  Close them atomically when the
    # reviewed reflection is published so the inbox cannot keep showing work
    # that has already been resolved.
    conn.execute(
        """UPDATE communication_candidates
           SET status = 'accepted', accepted_record_type = 'farm_reflection',
               accepted_record_id = ?, reviewed_by_person_id = ?, reviewed_at = ?
           WHERE status = 'review' AND id IN (
               SELECT candidate_id FROM communication_farm_reflection_events
               WHERE reflection_id = ?
           )""",
        (reflection_id, reviewer_id, now, reflection_id),
    )
    conn.commit()
    return reflection_detail(conn, reflection_id)


def reflection_detail(conn, reflection_id: str) -> dict[str, Any]:
    row = conn.execute(
        """SELECT reflection.*, person.name AS farmer_name, allocation.crop_name,
                  block.id AS field_id, block.name AS field_name, reviewer.name AS reviewer_name
           FROM communication_farm_reflections reflection
           JOIN communication_profiles profile ON profile.id = reflection.profile_id
           JOIN people person ON person.id = profile.person_id
           JOIN crop_allocations allocation ON allocation.id = reflection.allocation_id
           JOIN operational_blocks block ON block.id = allocation.operational_block_id
           LEFT JOIN people reviewer ON reviewer.id = reflection.reviewed_by_person_id
           WHERE reflection.id = ?""",
        (reflection_id,),
    ).fetchone()
    if row is None:
        raise ValueError("farm reflection does not exist")
    media = _reflection_media(conn, reflection_id)
    return {
        "id": row["id"], "farm_id": row["farm_id"], "allocation_id": row["allocation_id"],
        "reflection_on": _date_text(row["reflection_on"]), "status": row["status"],
        "farmer_name": row["farmer_name"], "crop_name": row["crop_name"],
        "field_id": row["field_id"], "field_name": row["field_name"],
        "summary": row["reviewed_summary"], "crop_stage": row["crop_stage_answer"],
        "condition": row["condition_answer"], "support_needed": row["support_answer"],
        "reported_health_score": row["reported_health_score"],
        "evidence_completeness_score": int(row["evidence_completeness_score"]),
        "reviewer_name": row["reviewer_name"], "reviewed_at": row["reviewed_at"],
        "updated_at": row["updated_at"], "media": media,
    }


def farm_reflection_timeline(conn, farm_id: str, limit: int = 14) -> dict[str, Any]:
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 30:
        raise ValueError("reflection timeline limit must be between 1 and 30")
    rows = conn.execute(
        """SELECT id FROM communication_farm_reflections
           WHERE farm_id = ? AND status = 'reviewed'
           ORDER BY reflection_on DESC, reviewed_at DESC, id DESC LIMIT ?""",
        (farm_id, limit),
    ).fetchall()
    items = [reflection_detail(conn, row["id"]) for row in rows]
    latest = items[0] if items else None
    return {
        "latest": None if latest is None else {
            "reported_health_score": latest["reported_health_score"],
            "condition": latest["condition"],
            "evidence_completeness_score": latest["evidence_completeness_score"],
            "reflection_on": latest["reflection_on"],
            "photo_count": sum(1 for item in latest["media"] if item["kind"] == "photo"),
            "voice_count": sum(1 for item in latest["media"] if item["kind"] == "voice"),
        },
        "items": items,
        "label": "Reported crop health",
        "limitation": "A reviewed farmer report, not an agronomic diagnosis.",
    }


def reflection_review_queue(
    conn,
    *,
    portal_id: str,
    limit: int = 50,
) -> tuple[dict[str, Any], ...]:
    """Return collecting reflections for one portal, newest evidence first.

    The queue exposes the already-redacted operating context and authorized
    evidence URLs.  It never returns a phone, provider attachment URL, raw
    message envelope, receipt, or storage reference.
    """
    portal_id = _identifier(portal_id, "portal_id")
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 100:
        raise ValueError("reflection review queue limit must be between 1 and 100")
    rows = conn.execute(
        """SELECT reflection.id
           FROM communication_farm_reflections reflection
           JOIN communication_profiles profile ON profile.id = reflection.profile_id
           WHERE profile.portal_id = ? AND reflection.status = 'collecting'
           ORDER BY reflection.updated_at DESC, reflection.id DESC
           LIMIT ?""",
        (portal_id, limit),
    ).fetchall()
    return tuple(reflection_detail(conn, str(row["id"])) for row in rows)


def _eligible_targets(conn, version, portal_id: str, instant: datetime, local_dispatch: time):
    rows = conn.execute(
        """SELECT DISTINCT profile.id AS profile_id, profile.portal_id, profile.locale,
                          profile.time_zone, endpoint.id AS endpoint_id, endpoint.address,
                          allocation.id AS allocation_id, farm.id AS farm_id
           FROM communication_profiles profile
           JOIN customer_portals portal ON portal.id = profile.portal_id AND portal.status = 'active'
           JOIN portal_memberships membership
             ON membership.portal_id = profile.portal_id AND membership.person_id = profile.person_id
            AND membership.portal_role = 'farmer' AND membership.membership_status = 'active'
           JOIN communication_endpoint_verifications verification
             ON verification.profile_id = profile.id AND verification.status = 'active'
           JOIN communication_endpoints endpoint
             ON endpoint.id = verification.endpoint_id AND endpoint.person_id = profile.person_id
            AND endpoint.status = 'active'
           JOIN person_operating_relationships relationship
             ON relationship.person_id = profile.person_id AND relationship.status = 'active'
            AND relationship.role = 'grower' AND relationship.crop_allocation_id IS NOT NULL
           JOIN crop_allocations allocation
             ON allocation.id = relationship.crop_allocation_id AND allocation.status = 'active'
           JOIN farm_fields farm_field
             ON farm_field.operational_block_id = allocation.operational_block_id
            AND farm_field.status = 'active'
           JOIN farms farm ON farm.id = farm_field.farm_id AND farm.status = 'active'
           WHERE profile.status = 'active' AND profile.portal_id = ?
           ORDER BY profile.id, allocation.id, endpoint.id""",
        (portal_id,),
    ).fetchall()
    for row in rows:
        try:
            local_now = instant.astimezone(ZoneInfo(row["time_zone"]))
        except (ZoneInfoNotFoundError, ValueError, TypeError):
            continue
        if local_now.timetz().replace(tzinfo=None) < local_dispatch:
            continue
        resolution = resolve_communication_endpoint(
            conn, "loopmessage", row["address"], row["portal_id"],
            allocation_id=row["allocation_id"], received_at=instant,
        )
        consents = conn.execute(
            """SELECT scope_type, scope_id FROM communication_scoped_consents
               WHERE profile_id = ? AND endpoint_id = ? AND purpose = ?
                 AND channel = 'whatsapp' AND status = 'active'""",
            (row["profile_id"], row["endpoint_id"], PURPOSE),
        ).fetchall()
        window = local_now.date().isoformat()
        sent = conn.execute(
            """SELECT COUNT(*) AS count FROM communication_workflow_runs
               WHERE profile_id = ? AND workflow_version_id = ? AND weekly_window = ?""",
            (row["profile_id"], version["id"], window),
        ).fetchone()["count"]
        allowed = any(may_dispatch(
            conn, resolution, PURPOSE, consent["scope_type"], consent["scope_id"],
            allocation_id=row["allocation_id"], dispatch_at=instant,
            quiet_hours=("22:00", "06:00"), messages_sent=int(sent), frequency_cap=1,
        ).allowed for consent in consents)
        if allowed:
            yield dict(row, daily_window=window)


def _create_daily_run(conn, version, target: Mapping[str, Any], instant: datetime) -> Optional[WorkflowRun]:
    existing = conn.execute(
        """SELECT 1 FROM communication_workflow_runs
           WHERE profile_id = ? AND allocation_id = ? AND workflow_version_id = ? AND weekly_window = ?""",
        (target["profile_id"], target["allocation_id"], version["id"], target["daily_window"]),
    ).fetchone()
    if existing is not None:
        return None
    try:
        conn.execute("BEGIN IMMEDIATE")
        interaction = create_interaction_run(
            conn, target["profile_id"], target["endpoint_id"],
            allocation_id=target["allocation_id"], workflow_version_id=version["id"],
            expected_intents=("submit_evidence", "request_callback", "help", "opt_out"),
            created_at=instant, expires_at=instant + timedelta(hours=30), commit=False,
        )
        run_id = str(uuid.uuid4())
        reflection_id = str(uuid.uuid4())
        timestamp = instant.isoformat()
        conn.execute(
            """INSERT INTO communication_workflow_runs
               (id, profile_id, endpoint_id, allocation_id, workflow_version_id,
                interaction_run_id, weekly_window, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                run_id, target["profile_id"], target["endpoint_id"], target["allocation_id"],
                version["id"], interaction.id, target["daily_window"], timestamp,
            ),
        )
        conn.execute(
            """INSERT INTO communication_farm_reflections
               (id, workflow_run_id, farm_id, allocation_id, profile_id, reflection_on,
                status, evidence_completeness_score, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, 'collecting', 0, ?, ?)""",
            (
                reflection_id, run_id, target["farm_id"], target["allocation_id"],
                target["profile_id"], target["daily_window"], timestamp, timestamp,
            ),
        )
        conn.commit()
    except sqlite3.IntegrityError:
        conn.rollback()
        winner = conn.execute(
            """SELECT 1 FROM communication_workflow_runs
               WHERE profile_id = ? AND allocation_id = ? AND workflow_version_id = ? AND weekly_window = ?""",
            (target["profile_id"], target["allocation_id"], version["id"], target["daily_window"]),
        ).fetchone()
        if winner is not None:
            return None
        raise
    except Exception:
        conn.rollback()
        raise
    return WorkflowRun(
        id=run_id, profile_id=target["profile_id"], endpoint_id=target["endpoint_id"],
        allocation_id=target["allocation_id"], workflow_version_id=version["id"],
        interaction_run_id=interaction.id, weekly_window=target["daily_window"],
        context_token=interaction.context_token or "",
    )


def _reflection_media(conn, reflection_id: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        """SELECT artifact.id, artifact.media_type, artifact.size_bytes,
                  event.received_at, attachment.id AS attachment_id
           FROM communication_farm_reflection_events reflection_event
           JOIN communication_events event ON event.id = reflection_event.event_id
           JOIN communication_attachments attachment ON attachment.event_id = event.id
           JOIN communication_evidence_links link ON link.attachment_id = attachment.id
           JOIN evidence_artifacts artifact ON artifact.id = link.evidence_artifact_id
           WHERE reflection_event.reflection_id = ? AND attachment.status = 'retained'
           ORDER BY event.received_at, attachment.created_at, attachment.id""",
        (reflection_id,),
    ).fetchall()
    items = []
    for row in rows:
        media_type = str(row["media_type"])
        if media_type.startswith("image/"):
            kind = "photo"
        elif media_type.startswith("audio/") or media_type == "application/ogg":
            kind = "voice"
        else:
            kind = "file"
        items.append({
            "id": row["id"], "kind": kind, "media_type": media_type,
            "size_bytes": row["size_bytes"], "captured_at": row["received_at"],
            "url": "/api/v1/communications/reflections/media/" + row["id"],
        })
    return items


def _reflection_media_counts(conn, reflection_id: str) -> dict[str, int]:
    media = _reflection_media(conn, reflection_id)
    return {
        "photo_count": sum(1 for item in media if item["kind"] == "photo"),
        "voice_count": sum(1 for item in media if item["kind"] == "voice"),
    }


def _daily_workflow(conn, workflow_key: str):
    return conn.execute(
        """SELECT workflow.id AS workflow_id, version.status
           FROM communication_workflows workflow
           LEFT JOIN communication_workflow_versions version ON version.workflow_id = workflow.id
           WHERE workflow.workflow_key = ? ORDER BY version.version DESC LIMIT 1""",
        (workflow_key,),
    ).fetchone()


def _instant(value: Union[datetime, str]) -> datetime:
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as error:
            raise ValueError("daily reflection time must be an ISO instant") from error
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("daily reflection time must include a time zone")
    return value.astimezone(timezone.utc)


def _local_time(value: str) -> time:
    try:
        parsed = time.fromisoformat(value)
    except (TypeError, ValueError) as error:
        raise ValueError("daily reflection local_time must be HH:MM") from error
    if parsed.second or parsed.microsecond or parsed.tzinfo is not None:
        raise ValueError("daily reflection local_time must be HH:MM")
    return parsed


def _identifier(value: object, label: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 200:
        raise ValueError(label + " is invalid")
    return value.strip()


def _answer(value: object, label: str, maximum: int = 240) -> str:
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > maximum:
        raise ValueError(label + " is required and must be at most " + str(maximum) + " characters")
    return value.strip()


def _object(value: Any) -> Mapping[str, Any]:
    try:
        parsed = json.loads(value) if isinstance(value, str) else value
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _date_text(value: object) -> str:
    return value.isoformat() if isinstance(value, date) else str(value)
