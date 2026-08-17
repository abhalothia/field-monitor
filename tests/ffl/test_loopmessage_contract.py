from ffl.communications.loopmessage_contract import (
    PresenceRequest,
    ReactionRequest,
    SendMessageRequest,
    SenderDetails,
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


def test_voice_and_presence_use_documented_wire_field_names():
    assert VoiceMessageRequest("+15550000001", "sender-1", "https://media.example/audio.mp3").to_payload()["media_url"] == "https://media.example/audio.mp3"
    assert PresenceRequest(message_id="message-1", typing_seconds=5).to_payload()["typing"] == 5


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


@pytest.mark.parametrize("payload", [
    {"event": "message_inbound", "webhook_id": "", "message_id": "message", "contact": "+15550000001"},
    {"event": "message_inbound", "webhook_id": "webhook", "message_id": "message", "contact": "not-a-phone"},
    {"event": "message_inbound", "webhook_id": "webhook", "message_id": "message", "contact": "+15550000001", "attachments": ["https://media.example/a"] * 11},
    {"event": "not_documented", "webhook_id": "webhook", "message_id": "message", "contact": "+15550000001"},
])
def test_webhook_rejects_malformed_identifier_contact_attachment_and_event(payload):
    with pytest.raises(ValueError):
        WebhookEnvelope.from_payload(payload)


def test_speech_metadata_is_flat_bounded_and_typed():
    base = {"event": "message_inbound", "webhook_id": "webhook", "message_id": "message", "contact": "+15550000001"}
    with pytest.raises(ValueError):
        WebhookEnvelope.from_payload({**base, "speech": {"text": "ok", "nested": {"unsafe": True}}})
    with pytest.raises(ValueError):
        WebhookEnvelope.from_payload({**base, "speech": {"text": "x" * 10_001}})
    with pytest.raises(ValueError):
        WebhookEnvelope.from_payload({**base, "speech": {"score": 1_000_001}})


@pytest.mark.parametrize("details", [
    {"sender_id": "", "status": "active"},
    {"sender_id": "sender", "status": "active", "channel": "sms"},
    {"sender_id": 1, "status": "active"},
    {"sender_id": "sender", "status": 1},
    {"sender_id": "sender", "status": "healthy"},
])
def test_sender_details_are_bounded_whatsapp_only(details):
    with pytest.raises(ValueError):
        SenderDetails(**details)
