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

    # 2) TrackWick party by mobile (farmer or field worker).
    variants = _phone_variants(phone)
    placeholders = ",".join("?" for _ in variants)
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
