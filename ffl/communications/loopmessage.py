"""The narrow adapter for the documented LoopMessage API surface."""

import hashlib
import hmac
import ipaddress
import os
import socket
from typing import Any, Dict, Optional
from urllib.parse import urlparse

import httpx

from ffl.communications.loopmessage_client import LoopMessageApiClient
from ffl.communications.loopmessage_contract import SendMessageRequest
from ffl.communications.ports import (
    AttachmentContent, MessageStatus, NormalizedInboundEvent, SendResult,
)


MAX_INBOUND_ATTACHMENT_BYTES = 10 * 1024 * 1024


class LoopMessageProvider:
    name = "loopmessage"

    def __init__(
        self, organization_api_key: Optional[str] = None, webhook_authorization: Optional[str] = None,
        sender_id: Optional[str] = None, api_base_url: Optional[str] = None, whatsapp_channel_enabled: bool = False,
        whatsapp_capability_proof: Optional[str] = None, whatsapp_capability_proof_ref: Optional[str] = None,
        api_client: Optional[LoopMessageApiClient] = None,
    ) -> None:
        self.organization_api_key = organization_api_key
        self.webhook_authorization = webhook_authorization
        self.sender_id = sender_id
        self.api_base_url = (api_base_url or "https://a.loopmessage.com").rstrip("/")
        self.whatsapp_channel_enabled = whatsapp_channel_enabled
        self.whatsapp_capability_proof = whatsapp_capability_proof
        self.whatsapp_capability_proof_ref = whatsapp_capability_proof_ref
        self._configured_api_client = api_client

    @classmethod
    def from_environment(cls) -> "LoopMessageProvider":
        return cls(
            organization_api_key=os.environ.get("FFL_LOOPMESSAGE_ORGANIZATION_API_KEY"),
            webhook_authorization=os.environ.get("FFL_LOOPMESSAGE_WEBHOOK_AUTHORIZATION"),
            sender_id=os.environ.get("FFL_LOOPMESSAGE_SENDER_ID"),
            api_base_url=os.environ.get("FFL_LOOPMESSAGE_API_BASE_URL"),
            whatsapp_channel_enabled=os.environ.get("FFL_LOOPMESSAGE_WHATSAPP_CHANNEL_ENABLED") == "true",
            whatsapp_capability_proof=os.environ.get("FFL_LOOPMESSAGE_WHATSAPP_CAPABILITY_PROOF"),
            whatsapp_capability_proof_ref=os.environ.get("FFL_LOOPMESSAGE_WHATSAPP_CAPABILITY_PROOF_REF"),
        )

    @property
    def whatsapp_transport_enabled(self) -> bool:
        return bool(
            self.organization_api_key
            and self.whatsapp_channel_enabled
            and self.sender_id
            and self.whatsapp_capability_proof == "sandbox-verified"
            and self.whatsapp_capability_proof_ref
        )

    @property
    def whatsapp_capability_enabled(self) -> bool:
        """Complete direct-provider lane, retained for backwards compatibility."""
        return bool(self.webhook_authorization and self.whatsapp_transport_enabled)

    @property
    def whatsapp_template_transport_enabled(self) -> bool:
        """Stay false until the exact provider template wire contract exists.

        A capability-proof environment flag cannot make an unimplemented
        request shape safe.  The manager readiness surface consumes this fact
        so it cannot claim that proactive outbound traffic is executable while
        ``send_template`` still refuses every call.
        """
        return False

    def verify_webhook(self, authorization: Optional[str]) -> bool:
        if not self.webhook_authorization or authorization is None:
            return False
        return hmac.compare_digest(self.webhook_authorization, authorization)

    def send_message(self, contact: str, text: str, sender: Optional[str], passthrough: str) -> SendResult:
        if not self.organization_api_key:
            raise RuntimeError("LoopMessage credentials are not configured")
        if not self.whatsapp_transport_enabled:
            raise RuntimeError("validated WhatsApp capability is not configured")
        payload = self.build_send_payload(contact, text, sender, passthrough)
        return self._api_client().send_message(SendMessageRequest(
            contact=payload["contact"], sender=payload["sender"],
            text=payload["text"], passthrough=payload["passthrough"],
        ))

    def send_template(
        self, contact: str, sender: str, template_id: str, locale: str,
        parameters: Dict[str, str], passthrough: str,
    ) -> SendResult:
        """Refuse live template traffic until the exact sandbox wire contract is proven."""
        raise RuntimeError("LoopMessage WhatsApp template contract is not sandbox-proven")

    def get_message_status(self, provider_message_id: str) -> Optional[MessageStatus]:
        """Use LoopMessage's documented status endpoint for an accepted message."""
        if not self.organization_api_key:
            raise RuntimeError("LoopMessage credentials are not configured")
        return self._api_client().get_message_status(provider_message_id)

    def download_inbound_attachment(self, url: str) -> AttachmentContent:
        """Retrieve a documented inbound attachment URL without retaining the URL.

        URLs originate in an authenticated provider webhook, but are still treated
        as untrusted input: HTTPS only, no credentials/redirects, no private IP
        targets, and a bounded response body.
        """
        parsed = urlparse(url)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError("inbound attachment URL is not an allowed HTTPS URL")
        _require_public_host(parsed.hostname)
        with httpx.stream("GET", url, timeout=15.0, follow_redirects=False) as response:
            response.raise_for_status()
            media_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
            if not media_type:
                raise ValueError("inbound attachment has no media type")
            content = bytearray()
            for chunk in response.iter_bytes():
                content.extend(chunk)
                if len(content) > MAX_INBOUND_ATTACHMENT_BYTES:
                    raise ValueError("inbound attachment exceeds the size limit")
        if not content:
            raise ValueError("inbound attachment is empty")
        return AttachmentContent(bytes(content), media_type)

    def build_send_payload(self, contact: str, text: str, sender: Optional[str], passthrough: str) -> Dict[str, Any]:
        if not self.whatsapp_transport_enabled:
            raise RuntimeError("validated WhatsApp capability is not configured")
        payload: Dict[str, Any] = {
            "contact": contact,
            "text": text,
            "passthrough": _outbound_passthrough(passthrough),
            "channel": "whatsapp",
        }
        selected_sender = sender or self.sender_id
        if selected_sender:
            payload["sender"] = selected_sender
        return payload

    def normalize_webhook(self, payload: Dict[str, Any]) -> NormalizedInboundEvent:
        webhook_id = payload.get("webhook_id")
        event = payload.get("event")
        contact = payload.get("contact")
        message_id = payload.get("message_id")
        if not all(
            isinstance(value, str) and bool(value) and len(value) <= 200
            for value in (webhook_id, event, contact, message_id)
        ):
            raise ValueError("LoopMessage webhook requires bounded webhook_id, message_id, event, and contact")
        if not _is_e164_phone(contact):
            raise ValueError("LoopMessage WhatsApp contact must be E.164")
        attachments = payload.get("attachments") or []
        if not isinstance(attachments, list) or not all(isinstance(item, str) for item in attachments):
            raise ValueError("LoopMessage attachments must be URL strings")
        if len(attachments) > 10 or any(not item or len(item) > 2048 for item in attachments):
            raise ValueError("LoopMessage attachments exceed the inbound limits")
        channel = payload.get("channel")
        if channel is not None and channel != "whatsapp":
            raise ValueError("LoopMessage inbound channel is not WhatsApp")
        # Field Monitor has a direct-message-only authority model.  A group
        # message cannot prove which approved person supplied an observation
        # or consented to its disclosure, so never admit it to the receipt
        # workflow even when a perimeter selector was misconfigured.
        if payload.get("group") is not None:
            raise ValueError("LoopMessage group messages are not supported")
        sender = payload.get("sender")
        if event in {"message_inbound", "message_reaction"} and self.whatsapp_transport_enabled:
            if not isinstance(sender, str) or not sender:
                raise ValueError("LoopMessage WhatsApp webhook requires sender")
            if not hmac.compare_digest(sender, self.sender_id):
                raise ValueError("LoopMessage WhatsApp webhook sender does not match the configured sender")
        passthrough_value = payload.get("passthrough")
        if passthrough_value is not None and (
            not isinstance(passthrough_value, str) or len(passthrough_value) > 1000
        ):
            raise ValueError("LoopMessage passthrough is invalid")
        passthrough = passthrough_value
        inbound_text = payload.get("text", "")
        if not isinstance(inbound_text, str):
            raise ValueError("LoopMessage webhook text must be a string")
        if len(inbound_text) > 10_000:
            raise ValueError("LoopMessage webhook text exceeds the inbound limit")
        return {
            "event_id": webhook_id,
            "message_id": message_id,
            "event_type": event,
            "contact": contact,
            "text": inbound_text,
            "message_type": str(payload.get("message_type", "text")),
            "attachments": attachments,
            "attachment_references": [_attachment_reference(webhook_id, item) for item in attachments],
            "channel": channel,
            # The private receipt retains the provider payload for recovery,
            # but ordinary event storage gets only this non-reversible marker.
            "sender_fingerprint": _sender_fingerprint(sender) if isinstance(sender, str) else None,
            "passthrough": _inbound_passthrough(passthrough),
            # The provider correlation field is intentionally unmapped until
            # a non-production sandbox proves its exact wire location.
            # The documented reaction message_id identifies the message that
            # received the reaction.  It is safe only as context resolution;
            # the reaction itself remains review-only and never confirms work.
            "reply_to_message_id": message_id if event == "message_reaction" else None,
            "intent": None,
            "raw": payload,
        }

    def _api_client(self) -> LoopMessageApiClient:
        if self._configured_api_client is not None:
            return self._configured_api_client
        if not self.organization_api_key:
            raise RuntimeError("LoopMessage credentials are not configured")
        return LoopMessageApiClient(self.organization_api_key, self.api_base_url)


def _sender_fingerprint(sender: str) -> str:
    return hashlib.sha256(("loopmessage:sender:" + sender).encode("utf-8")).hexdigest()


def _is_e164_phone(value: str) -> bool:
    return value.startswith("+") and value[1:].isdigit() and 8 <= len(value[1:]) <= 15 and value[1] != "0"


def _attachment_reference(event_id: str, source: str) -> str:
    digest = hashlib.sha256(("loopmessage:attachment:" + event_id + ":" + source).encode("utf-8")).hexdigest()
    return "loopmessage-attachment:" + digest


def _outbound_passthrough(value: str) -> str:
    if not isinstance(value, str) or not value or len(value) > 996:
        raise ValueError("LoopMessage passthrough is invalid")
    return "ffl:" + value


def _inbound_passthrough(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    return value[4:] if value.startswith("ffl:") else value


def _require_public_host(hostname: str) -> None:
    try:
        addresses = {record[4][0] for record in socket.getaddrinfo(hostname, None, type=socket.SOCK_STREAM)}
    except OSError as error:
        raise RuntimeError("could not resolve inbound attachment host") from error
    if not addresses:
        raise ValueError("inbound attachment host has no address")
    for address in addresses:
        ip = ipaddress.ip_address(address)
        if not ip.is_global:
            raise ValueError("inbound attachment host resolves to a non-public address")
