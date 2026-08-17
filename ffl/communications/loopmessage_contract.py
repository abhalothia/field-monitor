"""Validated, provider-wire-only types for the LoopMessage API.

This module deliberately has no knowledge of Fortune identities, roles, or
storage.  Values entering here are still untrusted provider data.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from types import MappingProxyType
from typing import Any, Mapping
from urllib.parse import urlparse


EVENTS = {"message_inbound", "message_reaction", "message_scheduled", "message_delivered", "message_failed", "inbound_call", "unknown"}
MESSAGE_TYPES = {"text", "reaction", "audio", "attachments", "sticker", "location"}
REACTIONS = {"like", "love", "laugh", "wow", "sad", "angry", "dislike"}


def require_identifier(value: str, name: str = "identifier") -> str:
    if not isinstance(value, str) or not value or len(value) > 200 or any(ord(c) < 32 for c in value):
        raise ValueError(f"{name} must be a bounded identifier")
    return value


def require_e164(value: str) -> str:
    if not isinstance(value, str) or not value.startswith("+") or not value[1:].isdigit() or not (8 <= len(value[1:]) <= 15) or value[1] == "0":
        raise ValueError("contact must be an E.164 phone number")
    return value


def require_text(value: str, *, maximum: int) -> str:
    if not isinstance(value, str) or len(value) > maximum:
        raise ValueError("text exceeds its limit")
    return value


def _optional_identifier(value: Any, name: str) -> str | None:
    return None if value is None else require_identifier(value, name)


def _validate_speech_metadata(value: Any) -> Mapping[str, Any]:
    if not isinstance(value, Mapping) or len(value) > 20:
        raise ValueError("speech metadata is invalid")
    for key, item in value.items():
        if not isinstance(key, str) or not key or len(key) > 100:
            raise ValueError("speech metadata key is invalid")
        if isinstance(item, str):
            require_text(item, maximum=10_000)
        elif isinstance(item, bool):
            continue
        elif isinstance(item, (int, float)):
            if (isinstance(item, float) and not math.isfinite(item)) or abs(item) > 1_000_000:
                raise ValueError("speech metadata number is invalid")
        else:
            raise ValueError("speech metadata value is invalid")
    if "text" in value and not isinstance(value["text"], str):
        raise ValueError("speech text must be a string")
    if "language" in value and (not isinstance(value["language"], str) or len(value["language"]) > 35):
        raise ValueError("speech language is invalid")
    return value


def require_public_https_url(value: str) -> str:
    if not isinstance(value, str) or len(value) > 2048:
        raise ValueError("media URL is invalid")
    parsed = urlparse(value)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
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
        attachments = tuple(require_public_https_url(v) for v in self.attachments)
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
        payload: dict[str, Any] = {"contact": require_e164(self.contact), "sender": require_identifier(self.sender, "sender"), "channel": "whatsapp", "audio": require_public_https_url(self.audio_url)}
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
        if reaction not in REACTIONS: raise ValueError("reaction is not documented")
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
        if self.typing_seconds is not None: payload["typing_seconds"] = self.typing_seconds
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
    language: str | None = None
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
        attachments = tuple(require_public_https_url(v) for v in attachments_raw)
        sender = payload.get("sender")
        if sender is not None: sender = require_identifier(sender, "sender")
        reaction = payload.get("reaction")
        if reaction is not None and reaction not in REACTIONS: raise ValueError("reaction is not documented")
        speech = payload.get("speech")
        if speech is not None:
            speech = _validate_speech_metadata(speech)
        error_code = payload.get("error_code")
        if error_code is not None and (isinstance(error_code, bool) or not isinstance(error_code, int)):
            raise ValueError("error_code must be an integer")
        group = payload.get("group")
        if group is not None and not isinstance(group, Mapping): raise ValueError("group must be an object")
        known = {"event", "webhook_id", "message_id", "contact", "sender", "channel", "text", "message_type", "subject", "attachments", "reaction", "thread_id", "error_code", "api_version", "language", "group", "speech", "parameters", "passthrough"}
        extra = {k: v for k, v in payload.items() if k not in known}
        return cls(event=event, webhook_id=webhook_id, message_id=message_id, contact=contact, sender=sender, channel=payload.get("channel"), text=text, message_type=message_type, subject=_optional_identifier(payload.get("subject"), "subject"), attachments=attachments, reaction=reaction, thread_id=_optional_identifier(payload.get("thread_id"), "thread_id"), error_code=error_code, language=payload.get("language"), group=MappingProxyType(dict(group)) if isinstance(group, Mapping) else None, speech=MappingProxyType(dict(speech)) if isinstance(speech, Mapping) else None, parameters=payload.get("parameters"), passthrough=_passthrough(payload.get("passthrough")), extra_fields=MappingProxyType(extra))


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
    channel: str = "whatsapp"

    def __post_init__(self) -> None:
        require_identifier(self.sender_id, "sender_id")
        if self.status not in {"active", "inactive", "unknown"}:
            raise ValueError("sender status is invalid")
        if self.channel != "whatsapp":
            raise ValueError("sender channel must be WhatsApp")


@dataclass(frozen=True)
class OptInUrl:
    url: str
    parameter: str

    def __post_init__(self) -> None:
        require_public_https_url(self.url)
        require_text(self.parameter, maximum=1000)
