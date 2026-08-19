"""Admin-configured auto-reply rules for inbound WhatsApp messages.

These rules are deliberately narrow: an admin defines an ordered list of
match -> reply pairs in Settings, and the first enabled rule that matches an
inbound message's text produces exactly one automatic reply.

Matching runs on transient, in-memory inbound text only.  Rule evaluation never
reads or writes the protected inbound receipt, and a matching or sending failure
must never break webhook receipt.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional


MATCH_TYPES = ("any", "exact", "contains", "starts_with")
MAX_PATTERN_LENGTH = 200
MAX_REPLY_LENGTH = 1000

# Sentinel so ``update_rule`` can tell "leave the pattern unchanged" apart from
# "clear the pattern" (the latter is only valid for an ``any`` rule).
_UNSET = object()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _normalize_pattern(match_type: str, pattern: Optional[str]) -> Optional[str]:
    if match_type not in MATCH_TYPES:
        raise ValueError("unknown auto-reply match type")
    if match_type == "any":
        if pattern not in (None, ""):
            raise ValueError("an 'any' auto-reply rule cannot carry a pattern")
        return None
    if not isinstance(pattern, str) or not pattern.strip():
        raise ValueError("this auto-reply match type requires a pattern")
    trimmed = pattern.strip()
    if len(trimmed) > MAX_PATTERN_LENGTH:
        raise ValueError("auto-reply pattern is too long")
    return trimmed


def _validate_reply(reply_text: Any) -> str:
    if not isinstance(reply_text, str) or not reply_text.strip():
        raise ValueError("auto-reply text is required")
    trimmed = reply_text.strip()
    if len(trimmed) > MAX_REPLY_LENGTH:
        raise ValueError("auto-reply text is too long")
    return trimmed


def _row(row: Any) -> Dict[str, Any]:
    return {
        "id": row["id"],
        "match_type": row["match_type"],
        "pattern": row["pattern"],
        "reply_text": row["reply_text"],
        "is_enabled": bool(row["is_enabled"]),
        "position": row["position"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def list_rules(conn) -> List[Dict[str, Any]]:
    rows = conn.execute(
        "SELECT id, match_type, pattern, reply_text, is_enabled, position, created_at, updated_at "
        "FROM communication_auto_reply_rules "
        "ORDER BY position ASC, created_at ASC, id ASC"
    ).fetchall()
    return [_row(row) for row in rows]


def get_rule(conn, rule_id: str) -> Dict[str, Any]:
    row = conn.execute(
        "SELECT id, match_type, pattern, reply_text, is_enabled, position, created_at, updated_at "
        "FROM communication_auto_reply_rules WHERE id = ?",
        (rule_id,),
    ).fetchone()
    if row is None:
        raise ValueError("auto-reply rule not found")
    return _row(row)


def create_rule(
    conn, *, match_type: str, pattern: Optional[str], reply_text: str,
    created_by_person_id: Optional[str] = None,
) -> Dict[str, Any]:
    normalized_pattern = _normalize_pattern(match_type, pattern)
    reply = _validate_reply(reply_text)
    rule_id = str(uuid.uuid4())
    now = _now()
    next_position = conn.execute(
        "SELECT COALESCE(MAX(position), -1) + 1 AS next FROM communication_auto_reply_rules"
    ).fetchone()["next"]
    conn.execute(
        "INSERT INTO communication_auto_reply_rules "
        "(id, match_type, pattern, reply_text, is_enabled, position, created_at, updated_at, created_by_person_id) "
        "VALUES (?, ?, ?, ?, 1, ?, ?, ?, ?)",
        (rule_id, match_type, normalized_pattern, reply, next_position, now, now, created_by_person_id),
    )
    conn.commit()
    return get_rule(conn, rule_id)


def update_rule(
    conn, rule_id: str, *, match_type: Optional[str] = None, pattern: Any = _UNSET,
    reply_text: Optional[str] = None, is_enabled: Optional[bool] = None,
) -> Dict[str, Any]:
    current = get_rule(conn, rule_id)
    new_match_type = match_type if match_type is not None else current["match_type"]
    if match_type is not None or pattern is not _UNSET:
        raw_pattern = current["pattern"] if pattern is _UNSET else pattern
        new_pattern = _normalize_pattern(new_match_type, raw_pattern)
    else:
        new_pattern = current["pattern"]
    new_reply = _validate_reply(reply_text) if reply_text is not None else current["reply_text"]
    new_enabled = current["is_enabled"] if is_enabled is None else bool(is_enabled)
    conn.execute(
        "UPDATE communication_auto_reply_rules "
        "SET match_type = ?, pattern = ?, reply_text = ?, is_enabled = ?, updated_at = ? "
        "WHERE id = ?",
        (new_match_type, new_pattern, new_reply, 1 if new_enabled else 0, _now(), rule_id),
    )
    conn.commit()
    return get_rule(conn, rule_id)


def delete_rule(conn, rule_id: str) -> None:
    get_rule(conn, rule_id)  # raises ValueError if unknown
    conn.execute("DELETE FROM communication_auto_reply_rules WHERE id = ?", (rule_id,))
    conn.commit()


def match_reply(conn, text: Any) -> Optional[str]:
    """Return the reply of the first enabled rule that matches ``text``.

    Comparison is case-insensitive and trimmed.  An ``any`` rule is a catch-all
    default and always matches; place it last.
    """
    if not isinstance(text, str):
        text = ""
    haystack = text.strip().lower()
    rows = conn.execute(
        "SELECT match_type, pattern, reply_text FROM communication_auto_reply_rules "
        "WHERE is_enabled = 1 ORDER BY position ASC, created_at ASC, id ASC"
    ).fetchall()
    for row in rows:
        match_type = row["match_type"]
        if match_type == "any":
            return row["reply_text"]
        needle = (row["pattern"] or "").strip().lower()
        if not haystack or not needle:
            continue
        if match_type == "exact" and haystack == needle:
            return row["reply_text"]
        if match_type == "contains" and needle in haystack:
            return row["reply_text"]
        if match_type == "starts_with" and haystack.startswith(needle):
            return row["reply_text"]
    return None


def maybe_auto_reply(conn, provider, payload: Dict[str, Any], created: bool) -> Optional[Dict[str, Any]]:
    """Send at most one rule-based reply for a freshly received inbound message.

    Returns a small dict describing the send when a reply went out, else None.
    Deliberately swallows every error: an auto-reply must never turn a healthy
    webhook receipt into a provider-visible failure (which would be retried).
    """
    if not created:
        return None
    if not getattr(provider, "whatsapp_transport_enabled", False):
        return None
    try:
        event = provider.normalize_webhook(payload)
    except Exception:
        return None
    if event.get("event_type") != "message_inbound":
        return None
    contact = event.get("contact")
    if not contact:
        return None
    inbound_text = event.get("text")
    # 1) Admin-authored rules are hard overrides (e.g. STOP / opt-out, canned
    #    answers). 2) Otherwise fall back to a contextual AI reply grounded in
    #    the Fortune profile and per-contact context.
    reply_text: Optional[str] = None
    source = "rule"
    try:
        reply_text = match_reply(conn, inbound_text)
    except Exception:
        reply_text = None
    if not reply_text:
        try:
            from ffl.communications import ai_auto_reply

            reply_text = ai_auto_reply.contextual_reply_for(
                conn, getattr(provider, "name", "loopmessage"), contact, inbound_text or "",
            )
            source = "ai"
        except Exception:
            reply_text = None
    if not reply_text:
        return None
    passthrough = ("auto-reply:" + str(event.get("event_id") or uuid.uuid4()))[:996]
    try:
        result = provider.send_message(contact, reply_text, None, passthrough)
    except Exception:
        return None
    return {
        "contact": contact,
        "reply_text": reply_text,
        "source": source,
        "provider_message_id": getattr(result, "provider_message_id", None),
    }
