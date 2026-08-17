"""Bounded decoding for direct and legacy-forwarded LoopMessage webhooks."""

from __future__ import annotations

import json
from typing import Any, Dict


MAX_WEBHOOK_BODY_BYTES = 1024 * 1024


def decode_loopmessage_webhook(raw_body: bytes) -> Dict[str, Any]:
    """Decode one provider body without allowing an unbounded JSON request."""
    if not isinstance(raw_body, bytes):
        raise ValueError("LoopMessage webhook body must be bytes")
    if len(raw_body) > MAX_WEBHOOK_BODY_BYTES:
        raise ValueError("LoopMessage webhook body exceeds the inbound limit")
    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError("LoopMessage webhook body must be valid UTF-8 JSON") from error
    if not isinstance(payload, dict):
        raise ValueError("LoopMessage webhook body must be a JSON object")
    return payload
