from typing import Any, Dict, Optional

from ffl.communications.loopmessage import LoopMessageProvider
from ffl.communications.ports import (
    AttachmentContent, MessageStatus, NormalizedInboundEvent, ProviderAmbiguousError,
    ProviderRejectedError, SendResult,
)
from ffl.communications.loopmessage_contract import (
    AudienceStatus, PresenceRequest, ReactionRequest, SendMessageRequest,
    SenderDetails, VoiceMessageRequest,
)


class FakeLoopMessageProvider(LoopMessageProvider):
    """Deterministic test provider; it never uses a network or real credentials."""

    name = "loopmessage"

    def __init__(self, webhook_authorization: str = "test-loopmessage-webhook", whatsapp_capability_enabled: bool = True) -> None:
        super().__init__(
            organization_api_key="fake-loopmessage-organization-key", webhook_authorization=webhook_authorization,
            sender_id="fake-whatsapp-sender" if whatsapp_capability_enabled else None,
            whatsapp_channel_enabled=whatsapp_capability_enabled,
            whatsapp_capability_proof="sandbox-verified" if whatsapp_capability_enabled else None,
            whatsapp_capability_proof_ref="fake-sandbox-proof" if whatsapp_capability_enabled else None,
        )
        self.sent: list[Dict[str, Any]] = []
        self.statuses: Dict[str, Optional[MessageStatus]] = {}
        self.attachments: Dict[str, AttachmentContent] = {}
        self.crash_after_accept = False
        self.ambiguous_after_accept = False
        self.synchronous_error_code: Optional[int] = None

    @property
    def whatsapp_template_transport_enabled(self) -> bool:
        """The deterministic fake implements the template send seam in-process."""
        return self.whatsapp_transport_enabled

    @property
    def ordinary_workflow_transport_enabled(self) -> bool:
        """Explicit in-process capability for deterministic workflow tests."""
        return self.whatsapp_transport_enabled

    @property
    def ordinary_workflow_health_required(self) -> bool:
        """Tests control health separately when exercising the production gate."""
        return False

    def send_message(
        self, contact: str, text: str, sender: Optional[str], passthrough: str,
        *, attachments: tuple[str, ...] = (), reply_to_id: Optional[str] = None,
    ) -> SendResult:
        self._require_transport()
        SendMessageRequest(
            contact=contact, sender=self.sender_id or "", text=text,
            attachments=attachments, reply_to_id=reply_to_id,
            passthrough="ffl:" + passthrough if not passthrough.startswith("ffl:") else passthrough,
        ).to_payload()
        if self.synchronous_error_code is not None:
            raise ProviderRejectedError(self.synchronous_error_code)
        message_id = "fake-message-{}".format(len(self.sent) + 1)
        self.sent.append({"contact": contact, "text": text, "sender": self.sender_id or "", "passthrough": passthrough, "attachments": list(attachments), "reply_to_id": reply_to_id})
        self.statuses[message_id] = MessageStatus(message_id, "processing")
        if self.crash_after_accept:
            raise KeyboardInterrupt("injected process crash after provider acceptance")
        if self.ambiguous_after_accept:
            raise ProviderAmbiguousError("injected ambiguous outcome after provider acceptance")
        return SendResult(provider_message_id=message_id, status="accepted")

    def send_voice_message(self, request: VoiceMessageRequest) -> SendResult:
        self._require_transport()
        request = VoiceMessageRequest(request.contact, self.sender_id or "", request.audio_url, request.reply_to_id, request.passthrough)
        request.to_payload()
        message_id = "fake-message-{}".format(len(self.sent) + 1)
        self.sent.append({"contact": request.contact, "sender": self.sender_id or "", "audio_url": request.audio_url, "reply_to_id": request.reply_to_id, "passthrough": request.passthrough})
        self.statuses[message_id] = MessageStatus(message_id, "processing")
        return SendResult(message_id, "accepted")

    def send_reaction(self, request: ReactionRequest) -> SendResult:
        self._require_transport()
        request = ReactionRequest(request.contact, self.sender_id or "", request.message_id, request.reaction, request.passthrough)
        request.to_payload()
        message_id = "fake-message-{}".format(len(self.sent) + 1)
        self.sent.append({"contact": request.contact, "sender": self.sender_id or "", "message_id": request.message_id, "reaction": request.reaction, "passthrough": request.passthrough})
        self.statuses[message_id] = MessageStatus(message_id, "processing")
        return SendResult(message_id, "accepted")

    def send_presence(self, request: PresenceRequest) -> bool:
        self._require_transport()
        request = PresenceRequest(request.message_id, request.contact, self.sender_id, request.typing_seconds, request.read)
        request.to_payload()
        self.sent.append({"presence": True, "contact": request.contact, "sender": self.sender_id or "", "message_id": request.message_id})
        return True

    def get_audience_status(self, contact: str):
        self._require_transport()
        from ffl.communications.loopmessage_contract import require_e164
        require_e164(contact)
        return AudienceStatus(contact, "unknown")

    def get_sender_details(self, sender_id: str):
        self._require_transport()
        if sender_id != self.sender_id:
            raise ValueError("sender does not match configured sender")
        return SenderDetails(self.sender_id or "", "active", "active")

    def send_template(
        self, contact: str, sender: str, template_id: str, locale: str,
        parameters: Dict[str, str], passthrough: str,
    ) -> SendResult:
        self._require_transport()
        if self.synchronous_error_code is not None:
            raise ProviderRejectedError(self.synchronous_error_code)
        message_id = "fake-message-{}".format(len(self.sent) + 1)
        self.sent.append({
            "contact": contact, "sender": self.sender_id or "", "template_id": template_id,
            "locale": locale, "parameters": dict(parameters), "passthrough": passthrough,
        })
        self.statuses[message_id] = MessageStatus(message_id, "processing")
        if self.crash_after_accept:
            raise KeyboardInterrupt("injected process crash after provider acceptance")
        if self.ambiguous_after_accept:
            raise ProviderAmbiguousError("injected ambiguous outcome after provider acceptance")
        return SendResult(provider_message_id=message_id, status="accepted")

    def get_message_status(self, provider_message_id: str) -> Optional[MessageStatus]:
        return self.statuses.get(provider_message_id)

    def download_inbound_attachment(self, url: str) -> AttachmentContent:
        self._require_transport()
        if url not in self.attachments:
            raise RuntimeError("injected attachment download failure")
        return self.attachments[url]

    def normalize_webhook(self, payload: Dict[str, Any]) -> NormalizedInboundEvent:
        normalized = super().normalize_webhook(payload)
        if "reply_to_message_id" in payload:
            reply_to_message_id = payload.get("reply_to_message_id")
            if reply_to_message_id is not None and not isinstance(reply_to_message_id, str):
                raise ValueError("fake reply_to_message_id must be a string")
            normalized["reply_to_message_id"] = reply_to_message_id
        normalized["intent"] = "opt_out" if normalized["text"].strip().upper() == "STOP" else None
        return normalized
