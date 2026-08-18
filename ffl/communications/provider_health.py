"""Private sender-binding helpers for LoopMessage health snapshots.

The HMAC output is an opaque deployment-local binding.  It must never be
returned through readiness, logs, or an API response.
"""

from __future__ import annotations

import hashlib
import hmac
import os
from typing import Optional


SENDER_FINGERPRINT_KEY_ENV = "FFL_COMMUNICATION_PROVIDER_HEALTH_SENDER_FINGERPRINT_KEY"
_DOMAIN = b"ffl:communications:provider-health:sender:v1\x00"


def sender_fingerprint(
    provider: object, sender: object, *, key: Optional[str] = None,
) -> Optional[str]:
    """Return an opaque sender binding, or ``None`` when configuration is unsafe.

    The explicit separators make ``(provider, sender)`` unambiguous, and the
    deployment-held key means a database reader cannot manufacture a binding
    for a different configured sender.
    """

    if not isinstance(provider, str) or not provider or len(provider) > 100:
        return None
    if not isinstance(sender, str) or not sender or len(sender) > 200:
        return None
    secret = os.environ.get(SENDER_FINGERPRINT_KEY_ENV) if key is None else key
    if not isinstance(secret, str) or len(secret.encode("utf-8")) < 32:
        return None
    payload = _DOMAIN + provider.encode("utf-8") + b"\x00" + sender.encode("utf-8")
    return hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()
