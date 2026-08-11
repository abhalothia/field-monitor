"""Explicit, phone-private customer admin provisioning.

An approved roster entry and an authenticated login are intentionally distinct.
This service can invite an owner/admin phone, but only the OTP callback may bind
an Auth subject and activate the membership.
"""

from __future__ import annotations

from datetime import datetime, timezone
import uuid
from typing import Any

from ffl.persistence import repository
from ffl.portal import invite_phone_identity, normalise_phone_e164


MANAGER_ROLES = frozenset({"owner", "admin"})


def provision_portal_manager(
    conn,
    *,
    portal_slug: str,
    person_name: str,
    portal_role: str,
    phone_e164: str,
) -> dict[str, Any]:
    """Approve one named manager and invite their explicitly supplied phone."""
    slug = _text(portal_slug, "portal_slug", 63)
    name = _text(person_name, "person_name", 160)
    if portal_role not in MANAGER_ROLES:
        raise ValueError("portal_role must be owner or admin")
    phone = normalise_phone_e164(phone_e164)
    portal = conn.execute(
        "SELECT id, status FROM customer_portals WHERE slug = ?", (slug,),
    ).fetchone()
    if portal is None or portal["status"] != "active":
        raise ValueError("an active customer portal is required")
    people = conn.execute(
        "SELECT id FROM people WHERE name = ? ORDER BY id LIMIT 2", (name,),
    ).fetchall()
    if len(people) > 1:
        raise ValueError("person_name is ambiguous; provision by canonical person id")
    person = (
        repository.create_person(conn, name, "farm_manager")
        if not people
        else repository.get_person(conn, people[0]["id"])
    )
    if person is None:
        raise ValueError("manager person could not be established")

    claimed = conn.execute(
        "SELECT person_id FROM portal_identities WHERE phone_e164 = ?", (phone,),
    ).fetchone()
    if claimed is not None and claimed["person_id"] != person.id:
        raise ValueError("phone is already assigned to another approved identity")
    membership = conn.execute(
        """SELECT id, portal_role, membership_status
           FROM portal_memberships WHERE portal_id = ? AND person_id = ?""",
        (portal["id"], person.id),
    ).fetchone()
    now = datetime.now(timezone.utc).isoformat()
    if membership is None:
        conn.execute(
            """INSERT INTO portal_memberships
               (id, portal_id, person_id, identity_id, portal_role, membership_status,
                invited_at, activated_at, created_at)
               VALUES (?, ?, ?, NULL, ?, 'identity_pending', NULL, NULL, ?)""",
            (_stable_membership_id(str(portal["id"]), person.id), portal["id"], person.id, portal_role, now),
        )
        conn.commit()
    else:
        if membership["membership_status"] == "suspended":
            raise ValueError("a suspended membership cannot be reprovisioned here")
        if membership["portal_role"] != portal_role:
            raise ValueError("existing portal role differs from the requested role")

    identity = conn.execute(
        "SELECT phone_e164, identity_status FROM portal_identities WHERE person_id = ?",
        (person.id,),
    ).fetchone()
    if identity is not None and identity["identity_status"] == "active":
        if identity["phone_e164"] != phone:
            raise ValueError("active identity phone cannot be replaced here")
    else:
        invite_phone_identity(
            conn, portal_id=portal["id"], person_id=person.id, phone_e164=phone,
        )
    established = conn.execute(
        """SELECT membership.portal_role, membership.membership_status,
                  identity.identity_status, identity.phone_e164
           FROM portal_memberships membership
           LEFT JOIN portal_identities identity ON identity.id = membership.identity_id
           WHERE membership.portal_id = ? AND membership.person_id = ?""",
        (portal["id"], person.id),
    ).fetchone()
    return {
        "person_id": person.id,
        "person_name": name,
        "portal_slug": slug,
        "portal_role": established["portal_role"],
        "approval_status": "approved",
        "login_status": established["identity_status"] or established["membership_status"],
        "phone_last4": established["phone_e164"][-4:],
    }


def _stable_membership_id(portal_id: str, person_id: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "field-monitor:portal-manager:" + portal_id + ":" + person_id))


def _text(value: object, label: str, maximum: int) -> str:
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > maximum:
        raise ValueError(label + " is invalid")
    return value.strip()
