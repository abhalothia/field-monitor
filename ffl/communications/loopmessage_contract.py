"""Validated, provider-wire-only types for the LoopMessage API.

This module deliberately has no knowledge of Fortune identities, roles, or
storage.  Values entering here are still untrusted provider data.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import hmac
import math
from types import MappingProxyType
from typing import Any, Mapping
from urllib.parse import urlparse


EVENTS = {"message_inbound", "message_reaction", "message_scheduled", "message_delivered", "message_failed", "inbound_call", "unknown"}
MESSAGE_TYPES = {"text", "reaction", "audio", "attachments", "sticker", "location"}
OUTBOUND_REACTIONS = {
    "love", "like", "dislike", "laugh", "emphasize", "question",
    "-love", "-like", "-dislike", "-laugh", "-emphasize", "-question",
}
INBOUND_REACTIONS = {"love", "like", "dislike", "laugh", "emphasize", "question", "unknown"}
SPEECH_METADATA_FIELDS = {
    "speaking_rate", "average_pause_duration", "speech_start_timestamp",
    "speech_duration", "jitter", "shimmer", "pitch", "voicing",
}
_MAX_NESTED_DEPTH = 8
_MAX_NESTED_NODES = 5_000
_MAX_NESTED_ITEMS = 200


def require_identifier(value: str, name: str = "identifier") -> str:
    if not isinstance(value, str) or not value or len(value) > 200 or any(ord(c) < 32 for c in value):
        raise ValueError(f"{name} must be a bounded identifier")
    return value


def identifiers_match(left: Any, right: Any) -> bool:
    """Compare two bounded provider identifiers without Unicode type errors."""
    try:
        left_value = require_identifier(left)
        right_value = require_identifier(right)
    except (TypeError, ValueError):
        return False
    return hmac.compare_digest(
        left_value.encode("utf-8"), right_value.encode("utf-8"),
    )


def require_e164(value: str) -> str:
    if not isinstance(value, str) or not value.startswith("+") or not value[1:].isascii() or not value[1:].isdigit() or not (8 <= len(value[1:]) <= 15) or value[1] == "0":
        raise ValueError("contact must be an E.164 phone number")
    return value


def require_text(value: str, *, maximum: int) -> str:
    if not isinstance(value, str) or len(value) > maximum:
        raise ValueError("text exceeds its limit")
    return value


def _optional_identifier(value: Any, name: str) -> str | None:
    return None if value is None else require_identifier(value, name)


def _bounded_string(value: Any, name: str, *, maximum: int) -> str:
    if not isinstance(value, str) or not value or len(value) > maximum or any(ord(c) < 32 for c in value):
        raise ValueError(f"{name} is invalid")
    return value


def _validate_language(value: Any) -> Mapping[str, str]:
    if not isinstance(value, Mapping):
        raise ValueError("language must be an object")
    code = _bounded_string(value.get("code"), "language code", maximum=35)
    name = _bounded_string(value.get("name"), "language name", maximum=100)
    language: dict[str, str] = {"code": code, "name": name}
    script = value.get("script")
    if script is not None:
        language["script"] = _bounded_string(script, "language script", maximum=35)
    return MappingProxyType(language)


def _validate_speech(value: Any) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise ValueError("speech must be an object")
    text = require_text(value.get("text"), maximum=10_000)
    language = _validate_language(value.get("language"))
    speech: dict[str, Any] = {"text": text, "language": language}
    metadata = value.get("metadata")
    if metadata is not None:
        if not isinstance(metadata, Mapping) or len(metadata) > len(SPEECH_METADATA_FIELDS):
            raise ValueError("speech metadata is invalid")
        validated_metadata: dict[str, float] = {}
        for key, item in metadata.items():
            if key not in SPEECH_METADATA_FIELDS:
                raise ValueError("speech metadata key is invalid")
            if isinstance(item, bool) or not isinstance(item, (int, float)):
                raise ValueError("speech metadata value is invalid")
            numeric = float(item)
            if not math.isfinite(numeric) or abs(numeric) > 1_000_000:
                raise ValueError("speech metadata number is invalid")
            validated_metadata[key] = numeric
        speech["metadata"] = MappingProxyType(validated_metadata)
    return MappingProxyType(speech)


def _freeze_bounded_json(value: Any, *, _depth: int = 0, _budget: list[int] | None = None) -> Any:
    """Copy and recursively freeze provider JSON before exposing typed state."""
    budget = [_MAX_NESTED_NODES] if _budget is None else _budget
    budget[0] -= 1
    if budget[0] < 0 or _depth > _MAX_NESTED_DEPTH:
        raise ValueError("nested provider JSON exceeds its limit")
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, str):
        return require_text(value, maximum=10_000)
    if isinstance(value, int) and not isinstance(value, bool):
        if abs(value) > 1_000_000_000_000:
            raise ValueError("nested provider number is invalid")
        return value
    if isinstance(value, float):
        if not math.isfinite(value) or abs(value) > 1_000_000_000_000:
            raise ValueError("nested provider number is invalid")
        return value
    if isinstance(value, Mapping):
        if len(value) > _MAX_NESTED_ITEMS:
            raise ValueError("nested provider object exceeds its limit")
        frozen: dict[str, Any] = {}
        for key, item in value.items():
            frozen[_bounded_string(key, "nested provider key", maximum=100)] = _freeze_bounded_json(
                item, _depth=_depth + 1, _budget=budget,
            )
        return MappingProxyType(frozen)
    if isinstance(value, (list, tuple)):
        if len(value) > _MAX_NESTED_ITEMS:
            raise ValueError("nested provider array exceeds its limit")
        return tuple(
            _freeze_bounded_json(item, _depth=_depth + 1, _budget=budget)
            for item in value
        )
    raise ValueError("nested provider JSON is invalid")


def require_public_https_url(
    value: str, *, maximum: int = 2048, allow_query: bool = True,
) -> str:
    if not isinstance(value, str) or len(value) > maximum:
        raise ValueError("media URL is invalid")
    parsed = urlparse(value)
    if (
        parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
        or (parsed.query and not allow_query) or parsed.fragment
    ):
        raise ValueError("media URL must be a syntactic HTTPS URL")
    return value


def _passthrough(value: str | None) -> str | None:
    return None if value is None else require_text(value, maximum=1000)


@dataclass(frozen=True)
class SendMessageRequest:
    contact: str
    sender: str
    text: str = ""
    attachments: tuple[str, ...] = ()
    reply_to_id: str | None = None
    passthrough: str | None = None

    def to_payload(self) -> dict[str, Any]:
        contact, sender, text = require_e164(self.contact), require_identifier(self.sender, "sender"), require_text(self.text, maximum=10_000)
        attachments = tuple(require_public_https_url(v, maximum=256) for v in self.attachments)
        if len(attachments) > 10 or (not text and not attachments):
            raise ValueError("LoopMessage message requires bounded content")
        payload: dict[str, Any] = {"contact": contact, "sender": sender, "channel": "whatsapp", "text": text}
        if attachments: payload["attachments"] = list(attachments)
        if self.reply_to_id is not None: payload["reply_to_id"] = require_identifier(self.reply_to_id, "reply_to_id")
        if self.passthrough is not None: payload["passthrough"] = _passthrough(self.passthrough)
        return payload


@dataclass(frozen=True)
class VoiceMessageRequest:
    contact: str
    sender: str
    audio_url: str
    reply_to_id: str | None = None
    passthrough: str | None = None

    def to_payload(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"contact": require_e164(self.contact), "sender": require_identifier(self.sender, "sender"), "channel": "whatsapp", "media_url": require_public_https_url(self.audio_url, maximum=256)}
        if self.reply_to_id is not None: payload["reply_to_id"] = require_identifier(self.reply_to_id, "reply_to_id")
        if self.passthrough is not None: payload["passthrough"] = _passthrough(self.passthrough)
        return payload


@dataclass(frozen=True)
class ReactionRequest:
    contact: str
    sender: str
    message_id: str
    reaction: str
    passthrough: str | None = None

    def to_payload(self) -> dict[str, Any]:
        reaction = require_text(self.reaction, maximum=32).lower()
        if reaction not in OUTBOUND_REACTIONS: raise ValueError("reaction is not documented")
        payload: dict[str, Any] = {"contact": require_e164(self.contact), "sender": require_identifier(self.sender, "sender"), "channel": "whatsapp", "message_id": require_identifier(self.message_id, "message_id"), "reaction": reaction}
        if self.passthrough is not None: payload["passthrough"] = _passthrough(self.passthrough)
        return payload


@dataclass(frozen=True)
class PresenceRequest:
    message_id: str | None = None
    contact: str | None = None
    sender: str | None = None
    typing_seconds: int | None = None
    read: bool | None = None

    def to_payload(self) -> dict[str, Any]:
        if self.message_id is None and (self.contact is None or self.sender is None): raise ValueError("presence requires a message or contact and sender")
        if self.typing_seconds is None and self.read is None: raise ValueError("presence requires typing or read state")
        if self.typing_seconds is not None and (isinstance(self.typing_seconds, bool) or not isinstance(self.typing_seconds, int) or not 0 <= self.typing_seconds <= 60): raise ValueError("typing_seconds is invalid")
        if self.read is not None and not isinstance(self.read, bool): raise ValueError("read state is invalid")
        payload: dict[str, Any] = {"channel": "whatsapp"}
        if self.message_id is not None: payload["message_id"] = require_identifier(self.message_id, "message_id")
        if self.contact is not None: payload["contact"] = require_e164(self.contact)
        if self.sender is not None: payload["sender"] = require_identifier(self.sender, "sender")
        if self.typing_seconds is not None: payload["typing"] = self.typing_seconds
        if self.read is not None: payload["read"] = self.read
        return payload


@dataclass(frozen=True)
class WebhookEnvelope:
    event: str
    webhook_id: str
    message_id: str
    contact: str
    sender: str | None = None
    channel: str | None = None
    text: str = ""
    message_type: str = "text"
    subject: str | None = None
    attachments: tuple[str, ...] = ()
    reaction: str | None = None
    thread_id: str | None = None
    error_code: int | None = None
    language: Mapping[str, str] | None = None
    group: Mapping[str, Any] | None = None
    speech: Mapping[str, Any] | None = None
    parameters: Mapping[str, Any] | None = None
    passthrough: str | None = None
    extra_fields: Mapping[str, Any] = field(default_factory=dict)

    @property
    def group_present(self) -> bool:
        return self.group is not None

    @classmethod
    def from_payload(cls, payload: Mapping[str, Any]) -> "WebhookEnvelope":
        if not isinstance(payload, Mapping): raise ValueError("webhook payload must be an object")
        event = payload.get("event", "unknown")
        if event not in EVENTS: raise ValueError("unknown LoopMessage webhook event")
        message_type = payload.get("message_type", "text")
        if message_type not in MESSAGE_TYPES: raise ValueError("unknown LoopMessage message type")
        webhook_id = require_identifier(payload.get("webhook_id"), "webhook_id")
        message_id = require_identifier(payload.get("message_id"), "message_id")
        contact = require_e164(payload.get("contact"))
        text = require_text(payload.get("text", ""), maximum=10_000)
        attachments_raw = payload.get("attachments", ())
        if not isinstance(attachments_raw, (list, tuple)) or len(attachments_raw) > 10: raise ValueError("attachments exceed the inbound limit")
        attachments = tuple(require_public_https_url(v, maximum=2048) for v in attachments_raw)
        sender = payload.get("sender")
        if sender is not None: sender = require_identifier(sender, "sender")
        reaction = payload.get("reaction")
        if reaction is not None and reaction not in INBOUND_REACTIONS: raise ValueError("reaction is not documented")
        language = payload.get("language")
        if language is not None:
            language = _validate_language(language)
        speech = payload.get("speech")
        if speech is not None:
            speech = _validate_speech(speech)
        error_code = payload.get("error_code")
        if error_code is not None and (isinstance(error_code, bool) or not isinstance(error_code, int)):
            raise ValueError("error_code must be an integer")
        group = payload.get("group")
        if group is not None and not isinstance(group, Mapping): raise ValueError("group must be an object")
        parameters = payload.get("parameters")
        if parameters is not None and not isinstance(parameters, Mapping):
            raise ValueError("parameters must be an object")
        known = {"event", "webhook_id", "message_id", "contact", "sender", "channel", "text", "message_type", "subject", "attachments", "reaction", "thread_id", "error_code", "api_version", "language", "group", "speech", "parameters", "passthrough"}
        budget = [_MAX_NESTED_NODES]
        extra = {
            _bounded_string(k, "provider field", maximum=100): _freeze_bounded_json(
                v, _budget=budget,
            )
            for k, v in payload.items() if k not in known
        }
        return cls(event=event, webhook_id=webhook_id, message_id=message_id, contact=contact, sender=sender, channel=payload.get("channel"), text=text, message_type=message_type, subject=_optional_identifier(payload.get("subject"), "subject"), attachments=attachments, reaction=reaction, thread_id=_optional_identifier(payload.get("thread_id"), "thread_id"), error_code=error_code, language=language, group=_freeze_bounded_json(group, _budget=budget) if group is not None else None, speech=speech, parameters=_freeze_bounded_json(parameters, _budget=budget) if parameters is not None else None, passthrough=_passthrough(payload.get("passthrough")), extra_fields=MappingProxyType(extra))


@dataclass(frozen=True)
class AudienceStatus:
    contact: str
    status: str

    def __post_init__(self) -> None:
        require_e164(self.contact)
        if self.status not in {"active", "unsubscribed", "unknown"}: raise ValueError("invalid audience status")


@dataclass(frozen=True)
class SenderDetails:
    sender_id: str
    status: str
    whatsapp_state: str

    def __post_init__(self) -> None:
        require_identifier(self.sender_id, "sender_id")
        if self.status not in {"active", "inactive", "unknown"}:
            raise ValueError("sender status is invalid")
        if self.whatsapp_state not in {"active", "degradation", "outage", "unknown"}:
            raise ValueError("sender WhatsApp state is invalid")


@dataclass(frozen=True)
class OptInUrl:
    opt_in_id: str
    url: str

    def __post_init__(self) -> None:
        require_identifier(self.opt_in_id, "opt_in_id")
        require_public_https_url(self.url, maximum=2048)
