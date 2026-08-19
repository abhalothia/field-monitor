"""Phone-based RBAC for the WhatsApp assistant.

Resolves an inbound phone number to a principal (role + data scope) so reads and
writes can be authorised uniformly:

- owner / admin  -> provisioned portal managers; full read, full (audited) write
- field_worker   -> a TrackWick officer; reads/writes only their assigned farmers
- farmer         -> a TrackWick farmer; reads/updates only their own record
- None           -> unknown number; generic, no operating data

Identity sources: portal_memberships (owner/admin) and trackwick_contact_points
(farmer/officer mobiles). TrackWick is a read-only ingest, so writes are never
mutations of the source — they are captured as scoped, audited update requests.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

from ffl.communications import business_context


@dataclass(frozen=True)
class Principal:
    role: str                       # owner | admin | field_worker | farmer | none
    phone: str
    party_id: Optional[str] = None  # trackwick party for farmer/field_worker
    name: Optional[str] = None
    can_write: bool = False
    scope: str = "none"             # all | assigned | self | none


def _phone_variants(phone: str) -> List[str]:
    """E.164 and bare-local forms so +91XXXXXXXXXX matches a stored 10-digit."""
    p = (phone or "").strip()
    digits = "".join(ch for ch in p if ch.isdigit())
    variants = {p, digits}
    if digits.startswith("91") and len(digits) == 12:
        variants.add(digits[2:])          # drop country code
    if len(digits) == 10:
        variants.add("91" + digits)
        variants.add("+91" + digits)
    return [v for v in variants if v]


def resolve_principal(conn, phone: str) -> Principal:
    # 1) Provisioned owner/admin wins (strongest identity: portal membership).
    role = business_context.contact_access_role(conn, phone)
    if role in ("owner", "admin"):
        return Principal(role=role, phone=phone, can_write=True, scope="all")

    variants = _phone_variants(phone)
    placeholders = ",".join("?" for _ in variants)

    # 2) Explicitly provisioned field officer (officers have no phone in the
    #    TrackWick data, so they are onboarded via field_officer_identities).
    try:
        officer = conn.execute(
            f"SELECT officer_party_id AS pid, display_name AS name FROM field_officer_identities "
            f"WHERE phone IN ({placeholders}) LIMIT 1",
            tuple(variants),
        ).fetchone()
    except Exception:
        officer = None
    if officer is not None:
        return Principal(role="field_worker", phone=phone, party_id=officer["pid"], name=officer["name"], can_write=True, scope="assigned")

    # 3) TrackWick party by mobile (farmer or field worker).
    try:
        row = conn.execute(
            f"""SELECT party.id AS id, party.party_kind AS kind, party.display_name AS name
                FROM trackwick_contact_points contact
                JOIN trackwick_parties party ON party.id = contact.party_id
                WHERE contact.contact_kind = 'mobile'
                  AND contact.contact_value IN ({placeholders})
                ORDER BY CASE party.party_kind WHEN 'field_worker' THEN 0 ELSE 1 END
                LIMIT 1""",
            tuple(variants),
        ).fetchone()
    except Exception:
        row = None
    if row is None:
        return Principal(role="none", phone=phone, scope="none")
    if row["kind"] == "field_worker":
        return Principal(role="field_worker", phone=phone, party_id=row["id"], name=row["name"], can_write=True, scope="assigned")
    return Principal(role="farmer", phone=phone, party_id=row["id"], name=row["name"], can_write=True, scope="self")


def provision_field_officer(conn, *, phone: str, display_name: str, officer_party_id: Optional[str] = None) -> Principal:
    """Onboard a field officer's phone so they get scoped access.

    If officer_party_id is not given, match the officer to a TrackWick
    field_worker party by display name (best-effort) so their assignments resolve.
    """
    from datetime import datetime, timezone

    phone = (phone or "").strip()
    name = (display_name or "").strip()
    if not (phone.startswith("+") and phone[1:].isdigit()):
        raise ValueError("phone must be E.164")
    if not name:
        raise ValueError("display_name is required")
    party_id = officer_party_id
    if party_id is None:
        try:
            match = conn.execute(
                "SELECT id FROM trackwick_parties WHERE party_kind = 'field_worker' "
                "AND LOWER(display_name) LIKE LOWER(?) ORDER BY id LIMIT 1",
                ("%" + name + "%",),
            ).fetchone()
            party_id = match["id"] if match else None
        except Exception:
            party_id = None
    conn.execute(
        "INSERT INTO field_officer_identities (phone, officer_party_id, display_name, created_at) "
        "VALUES (?, ?, ?, ?) "
        "ON CONFLICT (phone) DO UPDATE SET officer_party_id = excluded.officer_party_id, display_name = excluded.display_name",
        (phone, party_id, name, datetime.now(timezone.utc).isoformat()),
    )
    conn.commit()
    return Principal(role="field_worker", phone=phone, party_id=party_id, name=name, can_write=True, scope="assigned")


def farmer_party_ids_in_scope(conn, principal: Principal) -> Optional[List[str]]:
    """The farmer party ids a principal may read/write. None means 'all'."""
    if principal.scope == "all":
        return None
    if principal.scope == "self" and principal.party_id:
        return [principal.party_id]
    if principal.scope == "assigned" and principal.party_id:
        try:
            rows = conn.execute(
                "SELECT DISTINCT farmer_party_id FROM trackwick_tasks "
                "WHERE field_worker_party_id = ? AND farmer_party_id IS NOT NULL",
                (principal.party_id,),
            ).fetchall()
            return [r["farmer_party_id"] for r in rows]
        except Exception:
            return []
    return []
