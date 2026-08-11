"""Authentication for LoopMessage webhooks forwarded by Hermes.

Hermes authenticates the provider request before forwarding the unchanged JSON
body.  Field Monitor authenticates Hermes independently; the provider's
Authorization value is never copied across the service boundary.
"""

from __future__ import annotations

import hashlib
import hmac
import time
from typing import Optional


FORWARD_VERSION = "v1"
MAX_FORWARD_BODY_BYTES = 1024 * 1024
DEFAULT_MAX_AGE_SECONDS = 300


def forwarded_webhook_signature(secret: str, timestamp: str, raw_body: bytes) -> str:
    """Return the versioned HMAC value shared with the Hermes forwarder."""
    if not isinstance(secret, str) or not secret:
        raise ValueError("Hermes forwarding secret is not configured")
    if not isinstance(timestamp, str) or not timestamp:
        raise ValueError("Hermes forwarding timestamp is missing")
    message = FORWARD_VERSION.encode("ascii") + b"." + timestamp.encode("ascii") + b"." + raw_body
    digest = hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()
    return "sha256=" + digest


def verify_forwarded_webhook(
    secret: Optional[str],
    timestamp: Optional[str],
    signature: Optional[str],
    raw_body: bytes,
    *,
    now: Optional[float] = None,
    max_age_seconds: int = DEFAULT_MAX_AGE_SECONDS,
) -> bool:
    """Verify body size, freshness, and the exact raw-body HMAC."""
    if not isinstance(secret, str) or len(secret) < 32 or not isinstance(raw_body, bytes):
        return False
    if len(raw_body) > MAX_FORWARD_BODY_BYTES:
        return False
    if not isinstance(timestamp, str) or not timestamp.isdigit():
        return False
    if not isinstance(signature, str) or not signature.startswith("sha256="):
        return False
    if not isinstance(max_age_seconds, int) or isinstance(max_age_seconds, bool) or max_age_seconds < 1:
        return False
    observed_at = int(timestamp)
    checked_at = time.time() if now is None else now
    if not isinstance(checked_at, (int, float)) or abs(checked_at - observed_at) > max_age_seconds:
        return False
    try:
        expected = forwarded_webhook_signature(secret, timestamp, raw_body)
    except (UnicodeEncodeError, ValueError):
        return False
    return hmac.compare_digest(expected, signature)
