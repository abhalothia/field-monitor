import json
from pathlib import Path

from ffl.communications.loopmessage_contract import (
    OptInUrl,
    PresenceRequest,
    ReactionRequest,
    SendMessageRequest,
    SenderDetails,
    VoiceMessageRequest,
    WebhookEnvelope,
)
import pytest


_FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "loopmessage"


def _fixture(name):
    return json.loads((_FIXTURES / (name + ".json")).read_text(encoding="utf-8"))


def test_official_fixture_manifest_is_current_primary_documentation_only():
    manifest = _fixture("source-manifest")
    assert manifest["captured_on"] == "2026-08-18"
    assert manifest["sources"]
    assert all(source.startswith("https://loopmessage.com/apidocs/") for source in manifest["sources"])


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


def test_message_and_voice_media_urls_follow_the_documented_256_character_boundary_and_allow_queries():
    base = "https://media.example/asset?token="
    exact = base + "x" * (256 - len(base))

    assert SendMessageRequest(
        "+15550000001", "sender", attachments=(exact,),
    ).to_payload()["attachments"] == [exact]
    assert VoiceMessageRequest(
        "+15550000001", "sender", exact,
    ).to_payload()["media_url"] == exact

    with pytest.raises(ValueError, match="URL"):
        SendMessageRequest(
            "+15550000001", "sender", attachments=(exact + "x",),
        ).to_payload()
    with pytest.raises(ValueError, match="URL"):
        VoiceMessageRequest("+15550000001", "sender", exact + "x").to_payload()


@pytest.mark.parametrize(
    "reaction",
    _fixture("reactions")["outbound"],
)
def test_outbound_reaction_vocabulary_matches_the_current_official_send_contract(reaction):
    assert ReactionRequest(
        "+15550000001", "sender", "message", reaction,
    ).to_payload()["reaction"] == reaction


@pytest.mark.parametrize("reaction", ["wow", "sad", "angry", "unknown", "-unknown"])
def test_outbound_reaction_rejects_undocumented_values(reaction):
    with pytest.raises(ValueError, match="documented"):
        ReactionRequest("+15550000001", "sender", "message", reaction).to_payload()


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


def test_official_nested_language_and_speech_shape_is_typed_and_deeply_frozen():
    payload = _fixture("webhook-speech")

    envelope = WebhookEnvelope.from_payload(payload)
    payload["language"]["code"] = "fr"
    payload["speech"]["language"]["code"] = "fr"
    payload["speech"]["metadata"]["speaking_rate"] = 1.0
    payload["parameters"]["campaign"]["labels"].append("mutated")
    payload["future_provider_field"]["nested"][0]["kept"] = False

    assert envelope.language["code"] == "en"
    assert envelope.speech["language"]["code"] == "en"
    assert envelope.speech["metadata"]["speaking_rate"] == 121.5
    assert envelope.parameters["campaign"]["labels"] == ("review-only",)
    assert envelope.extra_fields["future_provider_field"]["nested"][0]["kept"] is True
    with pytest.raises(TypeError):
        envelope.speech["metadata"]["pitch"] = 2.0


@pytest.mark.parametrize("reaction", _fixture("reactions")["inbound"])
def test_inbound_reaction_vocabulary_matches_the_current_official_webhook_contract(reaction):
    envelope = WebhookEnvelope.from_payload({
        "event": "message_reaction", "webhook_id": "webhook-1",
        "message_id": "message-1", "contact": "+15550000001",
        "message_type": "reaction", "reaction": reaction,
    })
    assert envelope.reaction == reaction


@pytest.mark.parametrize(
    "updates",
    [
        {"language": "en"},
        {"speech": {"text": "ok", "language": "en"}},
        {"speech": {"text": "ok", "language": {"code": "en", "name": "English"}, "metadata": {"pitch": "high"}}},
        {"speech": {"text": "ok", "language": {"code": "en", "name": "English"}, "metadata": {"pitch": float("nan")}}},
    ],
)
def test_webhook_rejects_malformed_documented_language_and_speech_shapes(updates):
    payload = {
        "event": "message_inbound", "webhook_id": "webhook",
        "message_id": "message", "contact": "+15550000001",
        **updates,
    }
    with pytest.raises(ValueError):
        WebhookEnvelope.from_payload(payload)


def test_opt_in_smart_url_accepts_the_documented_query_bearing_https_response():
    result = OptInUrl(
        opt_in_id="opt-in-1",
        url="https://opt-in.imsg.link/opt-in/example/?id=opt-in-1&body=code",
    )
    assert result.opt_in_id == "opt-in-1"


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
        WebhookEnvelope.from_payload({**base, "speech": {"text": "ok", "language": {"code": "en", "name": "English"}, "metadata": {"nested": {"unsafe": True}}}})
    with pytest.raises(ValueError):
        WebhookEnvelope.from_payload({**base, "speech": {"text": "x" * 10_001, "language": {"code": "en", "name": "English"}}})
    with pytest.raises(ValueError):
        WebhookEnvelope.from_payload({**base, "speech": {"text": "ok", "language": {"code": "en", "name": "English"}, "metadata": {"pitch": 1_000_001.0}}})


@pytest.mark.parametrize("details", [
    {"sender_id": "", "status": "active", "whatsapp_state": "active"},
    {"sender_id": 1, "status": "active", "whatsapp_state": "active"},
    {"sender_id": "sender", "status": 1, "whatsapp_state": "active"},
    {"sender_id": "sender", "status": "healthy", "whatsapp_state": "active"},
    {"sender_id": "sender", "status": "active", "whatsapp_state": "healthy"},
])
def test_sender_details_are_bounded_whatsapp_only(details):
    with pytest.raises(ValueError):
        SenderDetails(**details)
