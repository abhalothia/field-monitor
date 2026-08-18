"""Small, explainable checks that power the manager-facing Agents page."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from ffl.persistence import repository
from ffl.services.agent_registry import AgentDefinition, definitions
from ffl.services.operating_groups import resolve_audience
from ffl.services.trackwick_ingest import SOURCE_KEY


def _parse_time(value: object) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def default_agents(conn) -> list[dict]:
    """Return the two live, source-backed notifications the team can act on now."""
    source = repository.get_source_registry_by_key(conn, SOURCE_KEY)
    if source is None:
        return [
            {"id": "farmer-no-update-7d", "name": "No update in 7 days", "count": 0,
             "summary": "No farmers are waiting for an update.", "status": "enabled"},
            {"id": "disease-watch", "name": "Urgent reported problems", "count": 0,
             "summary": "No reported disease problems need review.", "status": "enabled"},
        ]

    source_id = source.id
    rows = conn.execute(
        """SELECT farmer.id, MAX(COALESCE(task.provider_completed_at, task.provider_started_at,
                task.provider_created_at, task.last_seen_at)) AS latest_activity
           FROM trackwick_parties AS farmer
           LEFT JOIN trackwick_tasks AS task ON task.farmer_party_id = farmer.id
             AND task.source_id = farmer.source_id AND task.data_quality_status = 'valid'
           WHERE farmer.source_id = ? AND farmer.party_kind = 'farmer'
             AND farmer.data_quality_status = 'valid'
           GROUP BY farmer.id""",
        (source_id,),
    ).fetchall()
    activity_times = [_parse_time(row["latest_activity"]) for row in rows]
    latest = max((item for item in activity_times if item is not None), default=None)
    stale_cutoff = latest - timedelta(days=7) if latest is not None else None
    farmers_without_update = sum(
        activity is None or (stale_cutoff is not None and activity < stale_cutoff)
        for activity in activity_times
    )
    disease_watch = conn.execute(
        """SELECT COUNT(*) AS total FROM trackwick_visit_findings
           WHERE source_id = ? AND finding_kind = 'disease' AND data_quality_status = 'valid'""",
        (source_id,),
    ).fetchone()["total"]
    return [
        {"id": "farmer-no-update-7d", "name": "No update in 7 days", "count": int(farmers_without_update),
         "summary": f"{farmers_without_update:,} farmers have no update in the last 7 days of recorded activity.", "status": "enabled"},
        {"id": "disease-watch", "name": "Urgent reported problems", "count": int(disease_watch),
         "summary": f"{int(disease_watch):,} reported disease problems need review.", "status": "enabled"},
    ]


def board(conn) -> dict:
    metrics = {item["id"]: item for item in default_agents(conn)}
    portal_id, portal_blocker = _single_active_portal(conn)
    return {
        "definition_source": "code",
        "editable": False,
        "agents": [
            _definition_item(conn, definition, metrics.get(definition.key), portal_id, portal_blocker)
            for definition in definitions()
        ],
        "custom_agents": [
            {
                "id": item.id, "name": item.name, "instruction": item.natural_language_rule,
                "enabled": False, "status": "in_review", "updated_at": item.updated_at,
            }
            for item in repository.list_agent_notifications(conn)
        ],
    }


def _definition_item(
    conn,
    definition: AgentDefinition,
    metric: dict | None,
    portal_id: str | None,
    portal_blocker: str | None,
) -> dict:
    groups = ()
    person_ids = ()
    blocker = None
    if portal_id is not None:
        audience = resolve_audience(
            conn, portal_id=portal_id, group_keys=definition.group_keys,
            recipient_roles=definition.recipient_roles,
        )
        groups = audience.groups
        person_ids = audience.person_ids
    if not definition.enabled:
        status = "disabled"
        blocker = "Enable this definition in code after its delivery gates pass."
    elif portal_id is None:
        status = "blocked"
        blocker = portal_blocker
    else:
        if not groups:
            status = "blocked"
            blocker = "No active target groups are configured."
        elif not person_ids:
            status = "blocked"
            blocker = "No active group members match the configured recipient roles."
        else:
            status = "enabled"
    count = int(metric["count"]) if metric is not None else 0
    summary = metric["summary"] if metric is not None else definition.description
    return {
        "id": definition.key,
        "version": definition.version,
        "name": definition.name,
        "description": definition.description,
        "count": count,
        "summary": summary,
        "status": status,
        "enabled": definition.enabled,
        "definition_source": "code",
        "editable": False,
        "trigger": {"kind": definition.trigger_kind, "label": definition.trigger_label},
        "group_keys": list(definition.group_keys),
        "groups": list(groups),
        "recipient_roles": list(definition.recipient_roles),
        "recipient_count": len(person_ids),
        "channel": definition.channel,
        "template_key": definition.template_key,
        "blocker": blocker,
        "latest_run": _latest_run(conn, definition.key, portal_id),
    }


def _single_active_portal(conn) -> tuple[str | None, str | None]:
    rows = conn.execute(
        "SELECT id FROM customer_portals WHERE status = 'active' ORDER BY id LIMIT 2"
    ).fetchall()
    if len(rows) == 1:
        return str(rows[0]["id"]), None
    if not rows:
        return None, "No active portal is configured."
    return None, "Agent audiences require one explicit active portal."


def _latest_run(conn, agent_key: str, portal_id: str | None) -> dict | None:
    if portal_id is None:
        return None
    row = conn.execute(
        """SELECT * FROM operating_agent_runs
           WHERE agent_key = ? AND portal_id = ?
           ORDER BY scheduled_for DESC, id DESC LIMIT 1""",
        (agent_key, portal_id),
    ).fetchone()
    if row is None:
        return None
    counts = conn.execute(
        """SELECT COUNT(*) AS selected_count,
                  SUM(CASE WHEN status = 'handed_off' THEN 1 ELSE 0 END) AS handed_off_count,
                  SUM(CASE WHEN status = 'suppressed' THEN 1 ELSE 0 END) AS suppressed_count,
                  SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END) AS completed_count
           FROM operating_agent_run_recipients WHERE run_id = ?""",
        (row["id"],),
    ).fetchone()
    workflow_count = conn.execute(
        """SELECT COUNT(*) AS total
           FROM operating_agent_workflow_links link
           JOIN operating_agent_run_recipients recipient
             ON recipient.id = link.run_recipient_id
           WHERE recipient.run_id = ?""",
        (row["id"],),
    ).fetchone()["total"]
    return {
        "id": row["id"], "scheduled_for": row["scheduled_for"],
        "status": row["status"],
        "selected_count": int(counts["selected_count"] or 0),
        "handed_off_count": int(counts["handed_off_count"] or 0),
        "suppressed_count": int(counts["suppressed_count"] or 0),
        "completed_count": int(counts["completed_count"] or 0),
        "workflow_run_count": int(workflow_count),
    }
