"""Small, reviewed operating groups for code-defined agents.

Groups select canonical people inside one portal. They never grant a portal
role, establish identity from a phone, or represent a provider group chat.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
import re
import uuid
from typing import Mapping, Optional, Sequence, Union


_GROUP_KEY = re.compile(r"[a-z][a-z0-9-]{1,79}")
_GROUP_TYPES = frozenset({"district", "team", "farmer_cohort"})
_GROUP_STATUSES = frozenset({"active", "paused", "archived"})
_MEMBER_KINDS = frozenset({"admin", "field_worker", "farmer"})
_MEMBERSHIP_SOURCES = frozenset({"manual", "district", "reviewed_rule"})


@dataclass(frozen=True)
class OperatingGroup:
    id: str
    portal_id: str
    group_key: str
    name: str
    group_type: str
    district_context_key: Optional[str]
    status: str
    created_by_person_id: str
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class GroupMembership:
    id: str
    group_id: str
    person_id: str
    member_kind: str
    membership_source: str
    starts_on: str
    ends_on: Optional[str]
    status: str
    reviewed_by_person_id: str
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class ResolvedAudience:
    groups: tuple[Mapping[str, object], ...]
    person_ids: tuple[str, ...]
    membership_reasons: Mapping[str, tuple[str, ...]]


def create_group(
    conn,
    *,
    portal_id: str,
    group_key: str,
    name: str,
    group_type: str,
    created_by_person_id: str,
    district_context_key: Optional[str] = None,
    status: str = "active",
    now: Optional[str] = None,
) -> OperatingGroup:
    portal_id = _text(portal_id, "portal_id", 128)
    group_key = _text(group_key, "group_key", 80).lower()
    if _GROUP_KEY.fullmatch(group_key) is None:
        raise ValueError("group_key must be lowercase letters, numbers, and hyphens")
    name = _text(name, "name", 120)
    created_by_person_id = _text(created_by_person_id, "created_by_person_id", 128)
    if group_type not in _GROUP_TYPES:
        raise ValueError("group_type is invalid")
    if status not in _GROUP_STATUSES:
        raise ValueError("group status is invalid")
    district_context_key = (
        _text(district_context_key, "district_context_key", 120).lower()
        if district_context_key is not None else None
    )
    if (group_type == "district") != (district_context_key is not None):
        raise ValueError("only district groups require district_context_key")
    _require_active_portal(conn, portal_id)
    _require_group_manager(conn, portal_id, created_by_person_id)
    existing = conn.execute(
        "SELECT * FROM operating_groups WHERE portal_id = ? AND group_key = ?",
        (portal_id, group_key),
    ).fetchone()
    if existing is not None:
        return _group(existing)
    timestamp = _instant(now)
    identifier = str(uuid.uuid4())
    conn.execute(
        """INSERT INTO operating_groups
           (id, portal_id, group_key, name, group_type, district_context_key,
            status, created_by_person_id, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            identifier, portal_id, group_key, name, group_type,
            district_context_key, status, created_by_person_id, timestamp, timestamp,
        ),
    )
    conn.commit()
    return get_group(conn, identifier)  # type: ignore[return-value]


def get_group(conn, group_id: str) -> Optional[OperatingGroup]:
    row = conn.execute(
        "SELECT * FROM operating_groups WHERE id = ?", (_text(group_id, "group_id", 128),),
    ).fetchone()
    return _group(row) if row is not None else None


def list_groups(
    conn, *, portal_id: str, status: Optional[str] = None,
) -> tuple[OperatingGroup, ...]:
    portal_id = _text(portal_id, "portal_id", 128)
    if status is not None and status not in _GROUP_STATUSES:
        raise ValueError("group status is invalid")
    rows = conn.execute(
        """SELECT * FROM operating_groups
           WHERE portal_id = ? AND (? IS NULL OR status = ?)
           ORDER BY group_key, id""",
        (portal_id, status, status),
    ).fetchall()
    return tuple(_group(row) for row in rows)


def add_member(
    conn,
    group_id: str,
    person_id: str,
    member_kind: str,
    membership_source: str,
    reviewed_by_person_id: str,
    *,
    starts_on: str,
    now: Optional[str] = None,
) -> GroupMembership:
    group = get_group(conn, group_id)
    if group is None or group.status == "archived":
        raise ValueError("active or paused group is required")
    person_id = _text(person_id, "person_id", 128)
    reviewed_by_person_id = _text(reviewed_by_person_id, "reviewed_by_person_id", 128)
    if member_kind not in _MEMBER_KINDS:
        raise ValueError("member_kind is invalid")
    if membership_source not in _MEMBERSHIP_SOURCES:
        raise ValueError("membership_source is invalid")
    starts_on = _day(starts_on, "starts_on")
    _require_group_manager(conn, group.portal_id, reviewed_by_person_id)
    portal_role = _portal_role(conn, group.portal_id, person_id)
    expected_kind = _member_kind_for_portal_role(portal_role)
    if expected_kind != member_kind:
        raise ValueError("group member kind must match the reviewed portal role")
    existing = conn.execute(
        """SELECT * FROM operating_group_memberships
           WHERE group_id = ? AND person_id = ? AND status = 'active'""",
        (group.id, person_id),
    ).fetchone()
    if existing is not None:
        return _membership(existing)
    timestamp = _instant(now)
    identifier = str(uuid.uuid4())
    conn.execute(
        """INSERT INTO operating_group_memberships
           (id, group_id, person_id, member_kind, membership_source, starts_on,
            ends_on, status, reviewed_by_person_id, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, NULL, 'active', ?, ?, ?)""",
        (
            identifier, group.id, person_id, member_kind, membership_source,
            starts_on, reviewed_by_person_id, timestamp, timestamp,
        ),
    )
    conn.commit()
    return _membership(conn.execute(
        "SELECT * FROM operating_group_memberships WHERE id = ?", (identifier,),
    ).fetchone())


def end_member(
    conn,
    membership_id: str,
    reviewed_by_person_id: str,
    *,
    ends_on: str,
    now: Optional[str] = None,
) -> GroupMembership:
    membership_id = _text(membership_id, "membership_id", 128)
    row = conn.execute(
        """SELECT membership.*, group_record.portal_id
           FROM operating_group_memberships membership
           JOIN operating_groups group_record ON group_record.id = membership.group_id
           WHERE membership.id = ?""",
        (membership_id,),
    ).fetchone()
    if row is None:
        raise ValueError("group membership does not exist")
    _require_group_manager(conn, row["portal_id"], reviewed_by_person_id)
    if row["status"] != "active":
        return _membership(row)
    ends_on = _day(ends_on, "ends_on")
    if ends_on < row["starts_on"]:
        raise ValueError("ends_on cannot precede starts_on")
    timestamp = _instant(now)
    conn.execute(
        """UPDATE operating_group_memberships
           SET status = 'ended', ends_on = ?, reviewed_by_person_id = ?, updated_at = ?
           WHERE id = ? AND status = 'active'""",
        (ends_on, reviewed_by_person_id, timestamp, membership_id),
    )
    conn.commit()
    return _membership(conn.execute(
        "SELECT * FROM operating_group_memberships WHERE id = ?", (membership_id,),
    ).fetchone())


def groups_for_person(
    conn,
    person_id: str,
    *,
    as_of: Optional[Union[date, datetime, str]] = None,
) -> tuple[OperatingGroup, ...]:
    """Return only memberships that are authoritative on ``as_of``.

    A row may be reviewed now for a future operating window.  That row must
    remain visible to the review ledger, but cannot select a person until its
    start date.  The default is the real current day rather than a planning
    timestamp so read-only callers also fail closed.
    """
    authority_day = _as_of_day(as_of)
    rows = conn.execute(
        """SELECT group_record.*
           FROM operating_group_memberships membership
           JOIN operating_groups group_record ON group_record.id = membership.group_id
           WHERE membership.person_id = ? AND membership.status = 'active'
             AND group_record.status = 'active'
             AND membership.starts_on <= ?
             AND (membership.ends_on IS NULL OR membership.ends_on >= ?)
           ORDER BY group_record.group_key, group_record.id""",
        (_text(person_id, "person_id", 128), authority_day, authority_day),
    ).fetchall()
    return tuple(_group(row) for row in rows)


def resolve_audience(
    conn,
    *,
    portal_id: str,
    group_keys: Sequence[str],
    recipient_roles: Sequence[str],
    as_of: Optional[Union[date, datetime, str]] = None,
) -> ResolvedAudience:
    """Resolve only group authority live on ``as_of`` (default: today)."""
    portal_id = _text(portal_id, "portal_id", 128)
    authority_day = _as_of_day(as_of)
    roles = tuple(sorted(set(recipient_roles)))
    if not roles or any(role not in _MEMBER_KINDS for role in roles):
        raise ValueError("recipient_roles are invalid")
    keys = tuple(sorted(set(group_keys)))
    if not keys:
        return ResolvedAudience((), (), {})
    if "*" in keys:
        group_rows = conn.execute(
            """SELECT * FROM operating_groups
               WHERE portal_id = ? AND status = 'active'
               ORDER BY group_key, id""",
            (portal_id,),
        ).fetchall()
    else:
        placeholders = ",".join("?" for _ in keys)
        group_rows = conn.execute(
            """SELECT * FROM operating_groups
               WHERE portal_id = ? AND status = 'active'
                 AND group_key IN ({0})
               ORDER BY group_key, id""".format(placeholders),
            (portal_id, *keys),
        ).fetchall()
    groups = tuple(_group_summary(conn, row, authority_day) for row in group_rows)
    if not groups:
        return ResolvedAudience((), (), {})
    group_ids = tuple(str(group["id"]) for group in groups)
    group_placeholders = ",".join("?" for _ in group_ids)
    role_placeholders = ",".join("?" for _ in roles)
    rows = conn.execute(
        """SELECT membership.person_id, membership.member_kind,
                  group_record.group_key, portal_membership.portal_role
           FROM operating_group_memberships membership
           JOIN operating_groups group_record ON group_record.id = membership.group_id
           JOIN portal_memberships portal_membership
             ON portal_membership.portal_id = group_record.portal_id
            AND portal_membership.person_id = membership.person_id
            AND portal_membership.membership_status = 'active'
           WHERE membership.group_id IN ({0})
             AND membership.status = 'active'
             AND membership.member_kind IN ({1})
             AND membership.starts_on <= ?
             AND (membership.ends_on IS NULL OR membership.ends_on >= ?)
           ORDER BY membership.person_id, group_record.group_key""".format(
            group_placeholders, role_placeholders,
        ),
        (*group_ids, *roles, authority_day, authority_day),
    ).fetchall()
    reasons: dict[str, list[str]] = {}
    for row in rows:
        expected_kind = _member_kind_for_portal_role(row["portal_role"])
        if expected_kind != row["member_kind"]:
            continue
        reasons.setdefault(str(row["person_id"]), []).append(str(row["group_key"]))
    normalized_reasons = {
        person_id: tuple(sorted(set(person_reasons)))
        for person_id, person_reasons in sorted(reasons.items())
    }
    return ResolvedAudience(
        groups, tuple(normalized_reasons), normalized_reasons,
    )


def reconcile_district_group(
    conn,
    group_id: str,
    *,
    reviewed_by_person_id: str,
    as_of: str,
    now: Optional[str] = None,
) -> Mapping[str, int]:
    group = get_group(conn, group_id)
    if group is None or group.group_type != "district" or group.status == "archived":
        raise ValueError("district group is required")
    _require_group_manager(conn, group.portal_id, reviewed_by_person_id)
    as_of = _day(as_of, "as_of")
    timestamp = _instant(now)
    rows = conn.execute(
        """SELECT DISTINCT relationship.person_id, portal_membership.portal_role
           FROM person_operating_relationships relationship
           LEFT JOIN land_parcels parcel ON parcel.id = relationship.land_parcel_id
           LEFT JOIN operational_blocks block_record
             ON block_record.id = relationship.operational_block_id
           LEFT JOIN crop_allocations allocation
             ON allocation.id = relationship.crop_allocation_id
           JOIN operating_unit_locations location
             ON location.operating_unit_id = CASE relationship.scope_type
                  WHEN 'operating_unit' THEN relationship.operating_unit_id
                  WHEN 'land_parcel' THEN parcel.operating_unit_id
                  WHEN 'operational_block' THEN block_record.operating_unit_id
                  WHEN 'crop_allocation' THEN allocation.operating_unit_id
                END
            AND location.status = 'active'
            AND location.district_context_key = ?
           JOIN portal_memberships portal_membership
             ON portal_membership.portal_id = ?
            AND portal_membership.person_id = relationship.person_id
            AND portal_membership.membership_status = 'active'
           WHERE relationship.status = 'active'
             AND relationship.starts_on <= ?
             AND (relationship.ends_on IS NULL OR relationship.ends_on >= ?)
           ORDER BY relationship.person_id""",
        (group.district_context_key, group.portal_id, as_of, as_of),
    ).fetchall()
    desired = {
        str(row["person_id"]): _member_kind_for_portal_role(str(row["portal_role"]))
        for row in rows
        if _member_kind_for_portal_role(str(row["portal_role"])) is not None
    }
    active_rows = conn.execute(
        """SELECT * FROM operating_group_memberships
           WHERE group_id = ? AND status = 'active'""",
        (group.id,),
    ).fetchall()
    active = {str(row["person_id"]): row for row in active_rows}
    district = {
        person_id: row for person_id, row in active.items()
        if row["membership_source"] == "district"
    }
    added = 0
    ended = 0
    for person_id in sorted(set(district) - set(desired)):
        conn.execute(
            """UPDATE operating_group_memberships
               SET status = 'ended', ends_on = ?, reviewed_by_person_id = ?, updated_at = ?
               WHERE id = ? AND status = 'active'""",
            (as_of, reviewed_by_person_id, timestamp, district[person_id]["id"]),
        )
        ended += 1
    for person_id in sorted(set(desired) & set(district)):
        if district[person_id]["member_kind"] != desired[person_id]:
            conn.execute(
                """UPDATE operating_group_memberships
                   SET member_kind = ?, reviewed_by_person_id = ?, updated_at = ?
                   WHERE id = ? AND status = 'active'""",
                (
                    desired[person_id], reviewed_by_person_id, timestamp,
                    district[person_id]["id"],
                ),
            )
    for person_id in sorted(set(desired) - set(active)):
        identifier = str(uuid.uuid4())
        conn.execute(
            """INSERT INTO operating_group_memberships
               (id, group_id, person_id, member_kind, membership_source, starts_on,
                ends_on, status, reviewed_by_person_id, created_at, updated_at)
               VALUES (?, ?, ?, ?, 'district', ?, NULL, 'active', ?, ?, ?)""",
            (
                identifier, group.id, person_id, desired[person_id], as_of,
                reviewed_by_person_id, timestamp, timestamp,
            ),
        )
        added += 1
    conn.commit()
    return {"added": added, "ended": ended, "active": len(desired)}


def _group_summary(conn, row, authority_day: str) -> Mapping[str, object]:
    counts = conn.execute(
        """SELECT member_kind, COUNT(DISTINCT person_id) AS total
           FROM operating_group_memberships
           WHERE group_id = ? AND status = 'active'
             AND starts_on <= ?
             AND (ends_on IS NULL OR ends_on >= ?)
           GROUP BY member_kind""",
        (row["id"], authority_day, authority_day),
    ).fetchall()
    by_role = {str(count["member_kind"]): int(count["total"]) for count in counts}
    return {
        "id": row["id"], "group_key": row["group_key"], "name": row["name"],
        "group_type": row["group_type"], "status": row["status"],
        "member_count": sum(by_role.values()), "members_by_role": by_role,
    }


def _require_active_portal(conn, portal_id: str) -> None:
    row = conn.execute(
        "SELECT status FROM customer_portals WHERE id = ?", (portal_id,),
    ).fetchone()
    if row is None or row["status"] != "active":
        raise ValueError("active portal is required")


def _require_group_manager(conn, portal_id: str, person_id: str) -> None:
    row = conn.execute(
        """SELECT portal_role, membership_status FROM portal_memberships
           WHERE portal_id = ? AND person_id = ?""",
        (portal_id, person_id),
    ).fetchone()
    if (
        row is None
        or row["membership_status"] != "active"
        or row["portal_role"] not in {"owner", "admin"}
    ):
        raise PermissionError("active portal owner or admin is required")


def _portal_role(conn, portal_id: str, person_id: str) -> str:
    row = conn.execute(
        """SELECT portal_role FROM portal_memberships
           WHERE portal_id = ? AND person_id = ? AND membership_status = 'active'""",
        (portal_id, person_id),
    ).fetchone()
    if row is None:
        raise ValueError("active portal membership is required")
    return str(row["portal_role"])


def _member_kind_for_portal_role(portal_role: Optional[str]) -> Optional[str]:
    if portal_role in {"owner", "admin"}:
        return "admin"
    return portal_role if portal_role in {"field_worker", "farmer"} else None


def _group(row) -> OperatingGroup:
    return OperatingGroup(
        id=str(row["id"]), portal_id=str(row["portal_id"]),
        group_key=str(row["group_key"]), name=str(row["name"]),
        group_type=str(row["group_type"]),
        district_context_key=row["district_context_key"], status=str(row["status"]),
        created_by_person_id=str(row["created_by_person_id"]),
        created_at=str(row["created_at"]), updated_at=str(row["updated_at"]),
    )


def _membership(row) -> GroupMembership:
    return GroupMembership(
        id=str(row["id"]), group_id=str(row["group_id"]), person_id=str(row["person_id"]),
        member_kind=str(row["member_kind"]), membership_source=str(row["membership_source"]),
        starts_on=str(row["starts_on"]), ends_on=row["ends_on"], status=str(row["status"]),
        reviewed_by_person_id=str(row["reviewed_by_person_id"]),
        created_at=str(row["created_at"]), updated_at=str(row["updated_at"]),
    )


def _text(value: object, name: str, maximum: int) -> str:
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > maximum:
        raise ValueError(f"{name} must be non-empty text up to {maximum} characters")
    return value.strip()


def _day(value: object, name: str) -> str:
    text = _text(value, name, 32)
    try:
        date.fromisoformat(text)
    except ValueError as error:
        raise ValueError(f"{name} must be an ISO date") from error
    return text


def _as_of_day(value: Optional[Union[date, datetime, str]]) -> str:
    if value is None:
        return date.today().isoformat()
    if isinstance(value, datetime):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("as_of must include a timezone")
        return value.astimezone(timezone.utc).date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return _day(value, "as_of")


def _instant(value: Optional[str]) -> str:
    if value is None:
        return datetime.now(timezone.utc).isoformat()
    text = _text(value, "now", 64)
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as error:
        raise ValueError("now must be an ISO timestamp") from error
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("now must include a timezone")
    return parsed.astimezone(timezone.utc).isoformat()
