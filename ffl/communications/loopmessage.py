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
from ffl.communications.loopmessage_contract import (
    AudienceStatus, PresenceRequest, ReactionRequest, SendMessageRequest,
    SenderDetails, VoiceMessageRequest, WebhookEnvelope, require_e164,
    identifiers_match, require_public_https_url,
)
from ffl.communications.ports import (
    AttachmentContent, MessageStatus, NormalizedInboundEvent, SendResult,
)
from ffl.communications.proof_references import is_bounded_proof_reference


MAX_INBOUND_ATTACHMENT_BYTES = 10 * 1024 * 1024


class LoopMessageProvider:
    name = "loopmessage"

    def __init__(
        self, organization_api_key: Optional[str] = None, webhook_authorization: Optional[str] = None,
        sender_id: Optional[str] = None, api_base_url: Optional[str] = None, whatsapp_channel_enabled: bool = False,
        whatsapp_capability_proof: Optional[str] = None, whatsapp_capability_proof_ref: Optional[str] = None,
        ordinary_proactive_proof: Optional[str] = None, ordinary_proactive_proof_ref: Optional[str] = None,
        api_client: Optional[LoopMessageApiClient] = None,
    ) -> None:
        self.organization_api_key = organization_api_key
        self.webhook_authorization = webhook_authorization
        self.sender_id = sender_id
        self.api_base_url = (api_base_url or "https://a.loopmessage.com").rstrip("/")
        self.whatsapp_channel_enabled = whatsapp_channel_enabled
        self.whatsapp_capability_proof = whatsapp_capability_proof
        self.whatsapp_capability_proof_ref = whatsapp_capability_proof_ref
        self.ordinary_proactive_proof = ordinary_proactive_proof
        self.ordinary_proactive_proof_ref = ordinary_proactive_proof_ref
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
            ordinary_proactive_proof=os.environ.get("FFL_LOOPMESSAGE_ORDINARY_PROACTIVE_PROOF"),
            ordinary_proactive_proof_ref=os.environ.get("FFL_LOOPMESSAGE_ORDINARY_PROACTIVE_PROOF_REF"),
        )

    @property
    def whatsapp_transport_enabled(self) -> bool:
        return bool(
            self.organization_api_key
            and self.whatsapp_channel_enabled
            and self.sender_id
            and self.whatsapp_capability_proof == "sandbox-verified"
            and is_bounded_proof_reference(self.whatsapp_capability_proof_ref)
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

    @property
    def ordinary_workflow_transport_enabled(self) -> bool:
        """Whether reviewed ordinary WhatsApp workflow sends are permitted."""
        return bool(
            self.whatsapp_transport_enabled
            and self.ordinary_proactive_proof == "conversation-window-proven"
            and is_bounded_proof_reference(self.ordinary_proactive_proof_ref)
        )

    @property
    def ordinary_workflow_health_required(self) -> bool:
        """Production ordinary sends need a fresh private sender-health read."""
        return True

    def verify_webhook(self, authorization: Optional[str]) -> bool:
        if not self.webhook_authorization or authorization is None:
            return False
        return hmac.compare_digest(self.webhook_authorization, authorization)

    def _require_transport(self) -> None:
        if not self.organization_api_key:
            raise RuntimeError("LoopMessage credentials are not configured")
        if not self.whatsapp_transport_enabled:
            raise RuntimeError("validated WhatsApp capability is not configured")
        if not self.sender_id:
            raise RuntimeError("configured WhatsApp sender is required")

    def send_message(
        self, contact: str, text: str, sender: Optional[str], passthrough: str,
        *, attachments: tuple[str, ...] = (), reply_to_id: Optional[str] = None,
    ) -> SendResult:
        self._require_transport()
        request = SendMessageRequest(
            contact=contact, sender=self.sender_id, text=text,
            attachments=attachments, reply_to_id=reply_to_id,
            passthrough=_outbound_passthrough(passthrough),
        )
        request.to_payload()
        return self._api_client().send_message(request)

    def send_voice_message(self, request: VoiceMessageRequest) -> SendResult:
        self._require_transport()
        if not isinstance(request, VoiceMessageRequest):
            raise TypeError("send_voice_message requires VoiceMessageRequest")
        request = VoiceMessageRequest(
            contact=request.contact, sender=self.sender_id, audio_url=request.audio_url,
            reply_to_id=request.reply_to_id, passthrough=request.passthrough,
        )
        request.to_payload()
        return self._api_client().send_voice_message(request)

    def send_reaction(self, request: ReactionRequest) -> SendResult:
        self._require_transport()
        if not isinstance(request, ReactionRequest):
            raise TypeError("send_reaction requires ReactionRequest")
        request = ReactionRequest(
            contact=request.contact, sender=self.sender_id, message_id=request.message_id,
            reaction=request.reaction, passthrough=request.passthrough,
        )
        request.to_payload()
        return self._api_client().send_reaction(request)

    def send_presence(self, request: PresenceRequest) -> bool:
        self._require_transport()
        if not isinstance(request, PresenceRequest):
            return False
        request = PresenceRequest(
            message_id=request.message_id, contact=request.contact,
            sender=self.sender_id, typing_seconds=request.typing_seconds, read=request.read,
        )
        request.to_payload()
        return self._api_client().send_presence(request)

    def get_audience_status(self, contact: str) -> AudienceStatus:
        self._require_transport()
        require_e164(contact)
        return self._api_client().get_audience_status(contact)

    def get_sender_details(self, sender_id: str) -> SenderDetails:
        self._require_transport()
        if sender_id != self.sender_id:
            raise ValueError("sender does not match configured sender")
        return self._api_client().get_sender_details(self.sender_id)

    def send_template(
        self, contact: str, sender: str, template_id: str, locale: str,
        parameters: Dict[str, str], passthrough: str,
    ) -> SendResult:
        """Refuse live template traffic until the exact sandbox wire contract is proven."""
        raise RuntimeError("LoopMessage WhatsApp template contract is not sandbox-proven")

    def get_message_status(self, provider_message_id: str) -> Optional[MessageStatus]:
        """Use LoopMessage's documented status endpoint for an accepted message."""
        self._require_transport()
        return self._api_client().get_message_status(provider_message_id)

    def download_inbound_attachment(self, url: str) -> AttachmentContent:
        """Retrieve a documented inbound attachment URL without retaining the URL.

        URLs originate in an authenticated provider webhook, but are still treated
        as untrusted input: HTTPS only, no credentials/redirects, no private IP
        targets, and a bounded response body.
        """
        self._require_transport()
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
        self._require_transport()
        return SendMessageRequest(
            contact=contact, sender=self.sender_id, text=text,
            passthrough=_outbound_passthrough(passthrough),
        ).to_payload()

    def normalize_webhook(self, payload: Dict[str, Any]) -> NormalizedInboundEvent:
        envelope = WebhookEnvelope.from_payload(payload)
        if envelope.channel is None and not self.whatsapp_transport_enabled:
            raise ValueError("LoopMessage inbound channel is required outside reviewed sandbox proof")
        if envelope.channel is not None and envelope.channel != "whatsapp":
            raise ValueError("LoopMessage inbound channel is not WhatsApp")
        # Field Monitor has a direct-message-only authority model.  A group
        # message cannot prove which approved person supplied an observation
        # or consented to its disclosure, so never admit it to the receipt
        # workflow even when a perimeter selector was misconfigured.
        if envelope.group_present:
            raise ValueError("LoopMessage group messages are not supported")
        if not envelope.sender:
            raise ValueError("LoopMessage WhatsApp webhook requires sender")
        if not identifiers_match(envelope.sender, self.sender_id):
            raise ValueError("LoopMessage WhatsApp webhook sender does not match the configured sender")
        receipt_fields: Dict[str, Any] = {}
        api_version = payload.get("api_version")
        if isinstance(api_version, str) and len(api_version) <= 35:
            receipt_fields["api_version"] = api_version
        if envelope.error_code is not None:
            receipt_fields["error_code"] = envelope.error_code
        return {
            "event_id": envelope.webhook_id,
            "message_id": envelope.message_id,
            "event_type": envelope.event,
            "contact": envelope.contact,
            "text": envelope.text,
            "message_type": envelope.message_type,
            "attachments": list(envelope.attachments),
            "attachment_references": [_attachment_reference(envelope.webhook_id, item) for item in envelope.attachments],
            "channel": envelope.channel,
            # The private receipt retains the provider payload for recovery,
            # but ordinary event storage gets only this non-reversible marker.
            "sender_fingerprint": _sender_fingerprint(envelope.sender) if envelope.sender else None,
            "passthrough": _inbound_passthrough(envelope.passthrough),
            # The provider correlation field is intentionally unmapped until
            # a non-production sandbox proves its exact wire location.
            # The documented reaction message_id identifies the message that
            # received the reaction.  It is safe only as context resolution;
            # the reaction itself remains review-only and never confirms work.
            "reply_to_message_id": envelope.message_id if envelope.event == "message_reaction" else None,
            "intent": None,
            "raw": receipt_fields,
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
    return value.startswith("+") and value[1:].isascii() and value[1:].isdigit() and 8 <= len(value[1:]) <= 15 and value[1] != "0"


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
