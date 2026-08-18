"""Shared fail-closed validation for reviewed WhatsApp proof references."""

from __future__ import annotations

import unicodedata


MAX_PROOF_REFERENCE_LENGTH = 200


def is_bounded_proof_reference(value: object) -> bool:
    """Accept only a short, nonblank, control-free textual review reference."""
    return (
        isinstance(value, str)
        and bool(value.strip())
        and len(value) <= MAX_PROOF_REFERENCE_LENGTH
        and not any(unicodedata.category(character) == "Cc" for character in value)
    )
