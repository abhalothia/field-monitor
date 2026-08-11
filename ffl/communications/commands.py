"""Bounded owner/admin WhatsApp read commands.

This is intentionally not a conversational database agent.  It recognizes a
small set of operational questions, re-checks the verified endpoint and portal
role, and executes only deterministic read projections.  A later natural
language or voice layer may map into these command shapes, but it must never
gain direct database authority.
"""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any, Optional

from ffl.services import farmer_communications, farm_profiles, trackwick_board


_SPACE = re.compile(r"\s+")
_FARM_PREFIX = re.compile(r"^(?:farm|status of)\s+(.+?)\??$", re.IGNORECASE)
_FARM_DISEASE = re.compile(
    r"^does\s+(.+?)\s+have\s+(?:a\s+)?disease(?:\s+still)?\??$", re.IGNORECASE,
)
_SUMMARY = frozenset({"summary", "status", "operating summary", "what needs attention"})
_DISEASE = frozenset({"disease", "diseases", "disease list", "disease status", "which farms have disease"})
_VISITS = frozenset({"visits", "visit list", "who needs visit", "who needs a visit", "no reported visit"})


@dataclass(frozen=True)
class AdminCommand:
    intent: str
    arguments: dict[str, str]


@dataclass(frozen=True)
class AdminQueryResult:
    actor_person_id: str
    endpoint_id: str
    portal_id: str
    intent: str
    arguments: dict[str, str]
    reply_text: str
    result: dict[str, Any]


@dataclass(frozen=True)
class AdminQuestionAnswer:
    actor_person_id: str
    portal_id: str
    intent: str
    arguments: dict[str, str]
    answer: str
    result: dict[str, Any]
    source: str
    as_of: Optional[str]
    limitations: tuple[str, ...]
    links: tuple[dict[str, str], ...]


def parse_admin_command(text: str) -> Optional[AdminCommand]:
    """Understand ordinary operating language without making it executable SQL.

    Owners need not memorize commands.  Every non-empty question gets a
    grounded operating response; recognisable disease, visit, or exact-farm
    language selects a richer prepared projection.  The internal intent stays
    finite so natural language never becomes database authority.
    """
    if not isinstance(text, str):
        return None
    normalized = _SPACE.sub(" ", text.strip()).casefold().rstrip("?!.")
    if normalized in _SUMMARY:
        return AdminCommand("operating.summary.read", {})
    if normalized in _DISEASE:
        return AdminCommand("disease.reported.read", {})
    if normalized in _VISITS:
        return AdminCommand("visit.coverage.read", {})
    disease = _FARM_DISEASE.fullmatch(text.strip())
    if disease:
        return _farm_command("farm.disease.read", disease.group(1))
    farm = _FARM_PREFIX.fullmatch(text.strip())
    if farm:
        return _farm_command("farm.status.read", farm.group(1))
    # Common phrasing need not be an exact command.  We deliberately do not
    # invent a farm name from prose; an exact farm resolution is still needed
    # before returning a farm-specific record.
    if "disease" in normalized or "pest" in normalized:
        return AdminCommand("disease.reported.read", {})
    if any(word in normalized for word in ("visit", "overdue", "due", "coverage", "follow up", "follow-up")):
        return AdminCommand("visit.coverage.read", {})
    return AdminCommand("operating.summary.read", {"question_mode": "open"})


def execute_admin_read_command(
    conn, *, provider: str, endpoint_id: str, text: str,
) -> Optional[AdminQueryResult]:
    """Return a deterministic answer only for one verified admin endpoint.

    A command is denied if its endpoint is not a single active owner/admin
    communications profile, or if FFL has more than one active portal.  The
    latter guard is deliberate: current Fortune operating projections do not
    yet carry a portal key, so an implicit cross-portal projection is unsafe.
    """
    command = parse_admin_command(text)
    if command is None:
        return None
    principal = _eligible_admin_principal(conn, provider, endpoint_id)
    if principal is None or not _single_active_portal(conn, principal["portal_id"]):
        return None
    result, reply = _execute(conn, command)
    return AdminQueryResult(
        actor_person_id=principal["person_id"], endpoint_id=endpoint_id,
        portal_id=principal["portal_id"], intent=command.intent,
        arguments=command.arguments, reply_text=reply, result=result,
    )


def execute_admin_browser_question(
    conn, *, actor_person_id: str, portal_id: str, text: str,
) -> AdminQuestionAnswer:
    """Answer one browser question for an active portal owner/admin.

    Natural language selects a finite prepared projection. It never becomes
    SQL, an arbitrary tool call, or a write instruction. The projections are
    not multi-portal yet, so the same single-active-portal fail-closed guard as
    the WhatsApp path remains mandatory.
    """
    if not isinstance(text, str) or not text.strip() or len(text.strip()) > 500:
        raise ValueError("admin question must be between 1 and 500 characters")
    membership = conn.execute(
        """SELECT membership.portal_role
           FROM portal_memberships membership
           JOIN customer_portals portal ON portal.id = membership.portal_id
           WHERE membership.portal_id = ? AND membership.person_id = ?
             AND portal.status = 'active' AND membership.membership_status = 'active'
             AND membership.portal_role IN ('owner', 'admin')""",
        (portal_id, actor_person_id),
    ).fetchone()
    if membership is None or not _single_active_portal(conn, portal_id):
        raise PermissionError("active portal owner or admin authorization is required")
    command = parse_admin_command(text)
    if command is None:
        raise ValueError("admin question is empty")
    result, answer = _execute(conn, command)
    limitations = tuple(
        str(value) for value in (result.get("limitation"),) if isinstance(value, str) and value
    )
    return AdminQuestionAnswer(
        actor_person_id=actor_person_id,
        portal_id=portal_id,
        intent=command.intent,
        arguments=command.arguments,
        answer=answer,
        result=result,
        source=_answer_source(command.intent),
        as_of=_answer_as_of(result),
        limitations=limitations,
        links=_answer_links(command.intent, result),
    )


def _answer_source(intent: str) -> str:
    if intent in {"disease.reported.read", "visit.coverage.read", "operating.summary.read"}:
        return "Reported field source with reviewed operating limitations"
    return "Reviewed farm operating record"


def _answer_as_of(result: dict[str, Any]) -> Optional[str]:
    for key in ("as_of", "latest_update_at"):
        value = result.get(key)
        if isinstance(value, str) and value:
            return value
    return None


def _answer_links(intent: str, result: dict[str, Any]) -> tuple[dict[str, str], ...]:
    if intent == "disease.reported.read":
        return ({"label": "Open disease field view", "href": "/map?show=disease&lens=disease"},)
    if intent == "visit.coverage.read":
        return ({"label": "Open farmer follow-up", "href": "/actions"},)
    if intent in {"farm.status.read", "farm.disease.read"} and result.get("farm_id"):
        return ({"label": "Open reviewed Farm", "href": "/farms?farm=" + str(result["farm_id"])},)
    return (
        {"label": "Open Today", "href": "/home"},
        {"label": "Open accountable work", "href": "/actions"},
    )


def _farm_command(intent: str, value: str) -> Optional[AdminCommand]:
    farm = _SPACE.sub(" ", value.strip())
    if not farm or len(farm) > 80:
        return None
    return AdminCommand(intent, {"farm": farm})


def _eligible_admin_principal(conn, provider: str, endpoint_id: str) -> Optional[dict[str, str]]:
    rows = conn.execute(
        """SELECT DISTINCT profile.portal_id, profile.person_id, membership.portal_role
           FROM communication_endpoint_verifications verification
           JOIN communication_profiles profile
             ON profile.id = verification.profile_id AND profile.status = 'active'
           JOIN communication_endpoints endpoint
             ON endpoint.id = verification.endpoint_id AND endpoint.status = 'active'
           JOIN customer_portals portal
             ON portal.id = profile.portal_id AND portal.status = 'active'
           JOIN portal_memberships membership
             ON membership.portal_id = profile.portal_id
            AND membership.person_id = profile.person_id
            AND membership.membership_status = 'active'
           WHERE verification.endpoint_id = ? AND verification.status = 'active'
             AND endpoint.provider = ? AND membership.portal_role IN ('owner', 'admin')""",
        (endpoint_id, provider),
    ).fetchall()
    if len(rows) != 1:
        return None
    return dict(rows[0])


def _single_active_portal(conn, portal_id: str) -> bool:
    rows = conn.execute(
        "SELECT id FROM customer_portals WHERE status = 'active' ORDER BY id LIMIT 2",
    ).fetchall()
    return len(rows) == 1 and rows[0]["id"] == portal_id


def _execute(conn, command: AdminCommand) -> tuple[dict[str, Any], str]:
    if command.intent == "operating.summary.read":
        return _operating_summary(conn)
    if command.intent == "disease.reported.read":
        return _reported_disease(conn)
    if command.intent == "visit.coverage.read":
        return _visit_coverage(conn)
    if command.intent in {"farm.status.read", "farm.disease.read"}:
        return _farm_read(conn, command.arguments["farm"], command.intent)
    raise ValueError("unrecognized admin read command")


def _operating_summary(conn) -> tuple[dict[str, Any], str]:
    board = trackwick_board.command_centre_board_for_source(conn)
    daily = board["daily_brief"]
    counts = board["counts"]
    result = {
        "as_of": daily.get("as_of"),
        "reported_visits": daily.get("visits", 0),
        "farmers_updated": daily.get("farmers_updated", 0),
        "reported_disease": daily.get("disease_reports", 0),
        "open_work": daily.get("open_tasks", counts.get("open_work", 0)),
        "source_state": board["source"].get("state"),
    }
    as_of = result["as_of"] or "no recorded field day"
    return result, (
        "Operating summary as of {0}: {1} reported visits, {2} farmers updated, "
        "{3} reported disease signals, and {4} open work items."
    ).format(as_of, result["reported_visits"], result["farmers_updated"], result["reported_disease"], result["open_work"])


def _reported_disease(conn) -> tuple[dict[str, Any], str]:
    audience = farmer_communications.board_for_source(conn, cohort="disease_reported", limit=10)
    records = audience["records"]
    names = [str(row["name"]) for row in records if row.get("name")]
    result = {
        "as_of": audience["source"].get("data_through"),
        "reported_disease_count": audience["page"]["total"],
        "names": names,
        "source_state": audience["source"].get("state"),
        "limitation": "Reported disease is not a current diagnosis or proof that a disease remains unresolved.",
    }
    suffix = "; first records: " + ", ".join(names) if names else ""
    return result, (
        "{0} farmers have a reported disease signal; source data is through {1}. "
        "This is not a current diagnosis or resolution status{2}."
    ).format(result["reported_disease_count"], result["as_of"] or "an unavailable date", suffix)


def _visit_coverage(conn) -> tuple[dict[str, Any], str]:
    audience = farmer_communications.board_for_source(conn, cohort="no_reported_visit", limit=10)
    records = audience["records"]
    names = [str(row["name"]) for row in records if row.get("name")]
    result = {
        "as_of": audience["source"].get("data_through"),
        "no_reported_visit_count": audience["page"]["total"],
        "names": names,
        "source_state": audience["source"].get("state"),
        "limitation": "No reported visit is a coverage signal, not a scheduled visit assignment.",
    }
    suffix = "; first records: " + ", ".join(names) if names else ""
    return result, (
        "{0} reported farmers have no valid reported visit; source data is through {1}. "
        "This is a coverage signal, not a scheduled visit assignment{2}."
    ).format(result["no_reported_visit_count"], result["as_of"] or "an unavailable date", suffix)


def _farm_read(conn, requested: str, intent: str) -> tuple[dict[str, Any], str]:
    rows = farm_profiles.list_entity_directory(conn, "farm", query=requested, limit=20, state="reviewed", order="name")
    exact = [row for row in rows if row["id"] == requested or row["name"].casefold() == requested.casefold()]
    if len(exact) != 1:
        return {
            "farm": requested, "state": "not_resolved",
            "limitation": "Farm names must match one reviewed farm exactly.",
        }, "I could not resolve one reviewed farm named '{0}'. Use its exact farm name or ID.".format(requested)
    record = farm_profiles.farm_record(conn, exact[0]["id"])
    assert record is not None
    now = record["now"]
    result = {
        "farm_id": record["id"], "farm_name": record["name"],
        "field_count": len(now["fields"]), "open_work_count": now["open_work_count"],
        "latest_update_at": now["latest_update_at"],
        "active_crops": sorted({row["crop_name"] for row in now["active_allocations"]}),
    }
    if intent == "farm.disease.read":
        result["limitation"] = (
            "No reviewed farm-level disease-resolution projection exists yet; "
            "reported disease data cannot be matched to a reviewed farm by name."
        )
        return result, (
            "{0} has {1} open work items and its latest reviewed update is {2}. "
            "FFL does not yet have a reviewed farm-level disease-resolution status; "
            "a reported disease signal is not proof that disease is still present."
        ).format(record["name"], now["open_work_count"], now["latest_update_at"] or "not recorded")
    return result, (
        "{0}: {1} fields, crops {2}, {3} open work items; latest reviewed update {4}."
    ).format(
        record["name"], len(now["fields"]), ", ".join(result["active_crops"]) or "not recorded",
        now["open_work_count"], now["latest_update_at"] or "not recorded",
    )
