"""Manager-safe, farmer-level visit coverage derived from published source facts.

Coverage begins with TrackOlap's opaque eligible-farmer codes.  A person is
shown only when that code exactly matches the private TrackWick party identifier
for the same source.  This is a deterministic source crosswalk, not a name,
phone, location, or fuzzy identity match.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Mapping, Optional, Sequence
from zoneinfo import ZoneInfo

from ffl.persistence import repository
from ffl.services.trackwick_ingest import SOURCE_KEY


DEFAULT_REPORTING_TIMEZONE = "Asia/Kolkata"
RECENT_DAYS = 14
_INVALID_VISIT_STATUSES = {"cancelled", "invalid", "rejected"}
_STATE_ORDER = {"never_visited": 0, "overdue_after_visit": 1, "recently_visited": 2}


def farmer_coverage_for_source(
    conn,
    *,
    source_key: str = SOURCE_KEY,
    as_of: Optional[str | datetime] = None,
    reporting_timezone: str = DEFAULT_REPORTING_TIMEZONE,
    limit: int = 100,
) -> dict[str, Any]:
    """Return only safely linked farmer coverage, with unmatched totals explicit.

    The aggregate denominator includes every published eligible source code.
    The browser-facing list includes only exact private-party joins, so an
    unmatched code can never be quietly presented as the wrong farmer.
    """
    if limit < 1 or limit > 250:
        raise ValueError("limit must be between 1 and 250")
    timezone = ZoneInfo(reporting_timezone)
    now = _as_datetime(as_of, timezone) if as_of is not None else datetime.now(timezone)
    source = repository.get_source_registry_by_key(conn, source_key)
    if source is None:
        return _empty(now, "not_configured")

    records = repository.list_trackolap_records(conn, source.id, statuses=("published",))
    coverage = _coverage_by_code(records, now)
    if not coverage:
        return _empty(now, "no_published_coverage")

    try:
        party_rows = conn.execute(
            """SELECT id, provider_identifier, display_name
               FROM trackwick_parties
               WHERE source_id = ? AND party_kind = 'farmer'
                 AND data_quality_status = 'valid'""",
            (source.id,),
        ).fetchall()
    except Exception:
        # The source denominator remains valid even if private evidence has not
        # been deployed yet.  No individual is exposed in that case.
        party_rows = []
    party_by_identifier = {str(row["provider_identifier"]): row for row in party_rows}
    linked = []
    for code, item in coverage.items():
        party = party_by_identifier.get(code)
        if party is None:
            continue
        linked.append({
            "id": str(party["id"]),
            "name": str(party["display_name"] or "Farmer"),
            "coverage_state": item["coverage_state"],
            "last_valid_visit_at": item["last_valid_visit_at"],
        })
    linked.sort(key=lambda item: (
        _STATE_ORDER[item["coverage_state"]],
        item["last_valid_visit_at"] or "",
        item["name"],
    ))
    counts = {state: sum(item["coverage_state"] == state for item in coverage.values()) for state in _STATE_ORDER}
    return {
        "source": "available",
        "window": {
            "days": RECENT_DAYS,
            "as_of": now.isoformat(),
            "cutoff": (now - timedelta(days=RECENT_DAYS)).isoformat(),
        },
        "summary": {
            "eligible_farmers": len(coverage),
            "recently_visited": counts["recently_visited"],
            "overdue_after_visit": counts["overdue_after_visit"],
            "never_visited": counts["never_visited"],
            "linked_farmer_count": len(linked),
            "unmatched_eligible_count": len(coverage) - len(linked),
        },
        "items": linked[:limit],
        "truncated": len(linked) > limit,
        "limitations": [
            "Eligibility and visit recency come from published TrackOlap records.",
            "A listed farmer is linked only by the exact private provider identifier in the same source.",
            "Unmatched eligible codes are counted but never shown as a guessed farmer.",
        ],
    }


def _empty(now: datetime, source: str) -> dict[str, Any]:
    return {
        "source": source,
        "window": {"days": RECENT_DAYS, "as_of": now.isoformat(), "cutoff": (now - timedelta(days=RECENT_DAYS)).isoformat()},
        "summary": {"eligible_farmers": 0, "recently_visited": 0, "overdue_after_visit": 0, "never_visited": 0, "linked_farmer_count": 0, "unmatched_eligible_count": 0},
        "items": [],
        "truncated": False,
        "limitations": ["Coverage appears after published eligible-farmer and visit records are available."],
    }


def _coverage_by_code(records: Sequence[Any], now: datetime) -> dict[str, dict[str, Optional[str]]]:
    current = _current_records(records)
    task_farmer_codes: dict[str, str] = {}
    for record in current:
        if str(getattr(record, "feed", "")) != "farmer_tasks":
            continue
        values = _values(record)
        task_id = _text(values.get("task_id"))
        farmer_code = _text(values.get("farmer_code"))
        status = _text(values.get("task_status"), "active").lower()
        kit_status = _text(values.get("kit_status")).lower()
        if task_id and farmer_code and status not in {"cancelled", "inactive"} and kit_status in {"taken", "received"}:
            task_farmer_codes[task_id] = farmer_code

    latest_by_code: dict[str, datetime] = {}
    for record in current:
        if str(getattr(record, "feed", "")) != "visits":
            continue
        values = _values(record)
        task_id = _text(values.get("task_id"))
        code = task_farmer_codes.get(task_id or "")
        performed_at = _optional_timestamp(values.get("performed_at"))
        if code is None or performed_at is None or performed_at > now or _text(values.get("visit_status")).lower() in _INVALID_VISIT_STATUSES:
            continue
        previous = latest_by_code.get(code)
        if previous is None or performed_at > previous:
            latest_by_code[code] = performed_at

    cutoff = now - timedelta(days=RECENT_DAYS)
    rows: dict[str, dict[str, Optional[str]]] = {}
    for code in set(task_farmer_codes.values()):
        latest = latest_by_code.get(code)
        state = "never_visited" if latest is None else "recently_visited" if latest >= cutoff else "overdue_after_visit"
        rows[code] = {"coverage_state": state, "last_valid_visit_at": latest.isoformat() if latest else None}
    return rows


def _current_records(records: Sequence[Any]) -> list[Any]:
    latest: dict[tuple[str, str], Any] = {}
    for record in records:
        key = (str(getattr(record, "feed", "")), str(getattr(record, "source_identifier", "")))
        current = latest.get(key)
        candidate_at = _optional_timestamp(getattr(record, "source_updated_at", None))
        current_at = _optional_timestamp(getattr(current, "source_updated_at", None)) if current is not None else None
        if current is None or (candidate_at is not None and (current_at is None or candidate_at >= current_at)):
            latest[key] = record
    return list(latest.values())


def _as_datetime(value: str | datetime, timezone: ZoneInfo) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as error:
            raise ValueError("as_of must be an ISO-8601 date or timestamp") from error
    else:
        raise ValueError("as_of must be an ISO-8601 date or timestamp")
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("as_of timestamps must include a timezone")
    return parsed.astimezone(timezone)


def _optional_timestamp(value: Any) -> Optional[datetime]:
    if not isinstance(value, str) or not value:
        return None
    try:
        return _as_datetime(value, ZoneInfo("UTC"))
    except ValueError:
        return None


def _values(record: Any) -> Mapping[str, Any]:
    values = getattr(record, "values", {})
    return values if isinstance(values, Mapping) else {}


def _text(value: Any, fallback: str = "") -> str:
    return str(value).strip() if isinstance(value, str) else fallback
