from ffl.communications.loopmessage_contract import (
    PresenceRequest,
    ReactionRequest,
    SendMessageRequest,
    VoiceMessageRequest,
    WebhookEnvelope,
)
import pytest


def test_send_request_forces_whatsapp_and_bounds_media():
    request = SendMessageRequest(
        contact="+15550000001", sender="sender-1", text="Crop update",
        attachments=("https://media.example/photo.jpg",),
        reply_to_id="message-1", passthrough="ffl:opaque-1",
    )
    assert request.to_payload() == {
        "contact": "+15550000001", "sender": "sender-1",
        "channel": "whatsapp", "text": "Crop update",
        "attachments": ["https://media.example/photo.jpg"],
        "reply_to_id": "message-1", "passthrough": "ffl:opaque-1",
    }


def test_webhook_envelope_types_group_without_authorizing_it():
    envelope = WebhookEnvelope.from_payload({
        "event": "message_inbound", "webhook_id": "webhook-1",
        "message_id": "message-1", "contact": "+15550000001",
        "sender": "sender-1", "channel": "whatsapp", "text": "update",
        "message_type": "text", "group": {"id": "group-1"},
        "future_provider_field": {"kept": True},
    })
    assert envelope.group_present is True
    assert envelope.extra_fields == {"future_provider_field": {"kept": True}}


@pytest.mark.parametrize("req", [
    SendMessageRequest("+15550000001", "sender", text=""),
    VoiceMessageRequest("+15550000001", "sender", "http://media.example/a.ogg"),
    ReactionRequest("+15550000001", "sender", "message", "unknown"),
    PresenceRequest(typing_seconds=True, message_id="message"),
])
def test_outbound_contract_rejects_untrusted_or_unbounded_values(req):
    with pytest.raises(ValueError):
        req.to_payload()


def test_webhook_rejects_boolean_error_code_and_untrusted_speech_metadata():
    payload = {"event": "message_inbound", "webhook_id": "webhook", "message_id": "message", "contact": "+15550000001", "speech": {"text": "ok"}, "error_code": True}
    with pytest.raises(ValueError):
        WebhookEnvelope.from_payload(payload)
