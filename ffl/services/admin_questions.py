"""Audited, typed owner/admin questions over prepared operating projections."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import uuid
from typing import Any

from ffl.communications.commands import execute_admin_browser_question


def ask_admin_question(
    conn,
    *,
    actor_person_id: str,
    portal_id: str,
    question: str,
) -> dict[str, Any]:
    """Answer and audit a browser question without retaining its raw prose."""
    answer = execute_admin_browser_question(
        conn, actor_person_id=actor_person_id, portal_id=portal_id, text=question,
    )
    identifier = str(uuid.uuid4())
    created_at = datetime.now(timezone.utc).isoformat()
    conn.execute(
        """INSERT INTO manager_question_events
           (id, portal_id, person_id, input_fingerprint, intent, arguments_json,
            result_json, answer_text, source_label, as_of, limitations_json,
            links_json, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            identifier, answer.portal_id, answer.actor_person_id,
            hashlib.sha256(question.strip().encode("utf-8")).hexdigest(),
            answer.intent, _json(answer.arguments), _json(answer.result), answer.answer,
            answer.source, answer.as_of, _json(list(answer.limitations)),
            _json(list(answer.links)), created_at,
        ),
    )
    conn.commit()
    return {
        "id": identifier,
        "intent": answer.intent,
        "answer": answer.answer,
        "source": answer.source,
        "as_of": answer.as_of,
        "limitations": list(answer.limitations),
        "links": list(answer.links),
        "created_at": created_at,
        "write_capability": False,
    }


def recent_admin_questions(
    conn, *, actor_person_id: str, portal_id: str, limit: int = 10,
) -> tuple[dict[str, Any], ...]:
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 25:
        raise ValueError("recent question limit must be between 1 and 25")
    rows = conn.execute(
        """SELECT id, intent, answer_text, source_label, as_of,
                  limitations_json, links_json, created_at
           FROM manager_question_events
           WHERE portal_id = ? AND person_id = ?
           ORDER BY created_at DESC, id DESC LIMIT ?""",
        (portal_id, actor_person_id, limit),
    ).fetchall()
    return tuple({
        "id": row["id"], "intent": row["intent"], "answer": row["answer_text"],
        "source": row["source_label"], "as_of": row["as_of"],
        "limitations": _list(row["limitations_json"]), "links": _list(row["links_json"]),
        "created_at": row["created_at"], "write_capability": False,
    } for row in rows)


def _json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _list(value: str) -> list[Any]:
    parsed = json.loads(value)
    return parsed if isinstance(parsed, list) else []
