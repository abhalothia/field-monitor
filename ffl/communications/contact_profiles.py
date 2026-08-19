"""Admin-authored per-contact profiles for the WhatsApp assistant.

A profile lets an admin tell the assistant who a phone number belongs to
(display name + free-text core info) and optionally attach a custom system
prompt that only applies to that contact.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional


MAX_TEXT = 4000
_UNSET = object()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _is_e164(value: Any) -> bool:
    return isinstance(value, str) and value.startswith("+") and value[1:].isdigit() and 8 <= len(value[1:]) <= 15


def _clean(value: Any, field: str) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{field} must be text")
    trimmed = value.strip()
    if not trimmed:
        return None
    if len(trimmed) > MAX_TEXT:
        raise ValueError(f"{field} is too long")
    return trimmed


def _row(row: Any) -> Dict[str, Any]:
    return {
        "id": row["id"], "phone": row["phone"], "display_name": row["display_name"],
        "core_info": row["core_info"], "custom_prompt": row["custom_prompt"],
        "created_at": row["created_at"], "updated_at": row["updated_at"],
    }


def get_by_phone(conn, phone: str) -> Optional[Dict[str, Any]]:
    row = conn.execute(
        "SELECT id, phone, display_name, core_info, custom_prompt, created_at, updated_at "
        "FROM communication_contact_profiles WHERE phone = ?", (phone,)
    ).fetchone()
    return _row(row) if row is not None else None


def get(conn, profile_id: str) -> Dict[str, Any]:
    row = conn.execute(
        "SELECT id, phone, display_name, core_info, custom_prompt, created_at, updated_at "
        "FROM communication_contact_profiles WHERE id = ?", (profile_id,)
    ).fetchone()
    if row is None:
        raise ValueError("contact profile not found")
    return _row(row)


def list_profiles(conn) -> List[Dict[str, Any]]:
    rows = conn.execute(
        "SELECT id, phone, display_name, core_info, custom_prompt, created_at, updated_at "
        "FROM communication_contact_profiles ORDER BY display_name IS NULL, display_name, phone"
    ).fetchall()
    return [_row(r) for r in rows]


def upsert(
    conn, *, phone: str, display_name: Any = None, core_info: Any = None,
    custom_prompt: Any = None, created_by_person_id: Optional[str] = None,
) -> Dict[str, Any]:
    if not _is_e164(phone):
        raise ValueError("phone must be E.164 (e.g. +16092975251)")
    display_name = _clean(display_name, "display_name")
    core_info = _clean(core_info, "core_info")
    custom_prompt = _clean(custom_prompt, "custom_prompt")
    now = _now()
    existing = get_by_phone(conn, phone)
    if existing is None:
        profile_id = str(uuid.uuid4())
        conn.execute(
            "INSERT INTO communication_contact_profiles "
            "(id, phone, display_name, core_info, custom_prompt, created_at, updated_at, created_by_person_id) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (profile_id, phone, display_name, core_info, custom_prompt, now, now, created_by_person_id),
        )
    else:
        profile_id = existing["id"]
        conn.execute(
            "UPDATE communication_contact_profiles "
            "SET display_name = ?, core_info = ?, custom_prompt = ?, updated_at = ? WHERE id = ?",
            (display_name, core_info, custom_prompt, now, profile_id),
        )
    conn.commit()
    return get(conn, profile_id)


def delete(conn, profile_id: str) -> None:
    get(conn, profile_id)
    conn.execute("DELETE FROM communication_contact_profiles WHERE id = ?", (profile_id,))
    conn.commit()
