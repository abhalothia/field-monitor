import pytest

from ffl.communications.fake import FakeLoopMessageProvider
from ffl.communications.loopmessage import LoopMessageProvider
from ffl.communications.ports import SendResult


class RecordingLoopMessageClient:
    def __init__(self):
        self.requests = []
        self.calls = []

    def send_message(self, request):
        self.calls.append("send_message")
        self.requests.append(request)
        return SendResult("provider-message-1", "accepted")

    def send_voice_message(self, request):
        self.calls.append("send_voice_message")
        self.requests.append(request)
        return SendResult("provider-message-voice", "accepted")

    def send_reaction(self, request):
        self.calls.append("send_reaction")
        self.requests.append(request)
        return SendResult("provider-message-reaction", "accepted")

    def send_presence(self, request):
        self.calls.append("send_presence")
        self.requests.append(request)
        return True

    def get_audience_status(self, contact):
        self.calls.append("get_audience_status")
        return None

    def get_sender_details(self, sender_id):
        self.calls.append("get_sender_details")
        return None


def proven_provider(api_client=None, **overrides):
    values = dict(
        organization_api_key="organization-key", webhook_authorization="webhook-token",
        sender_id="fortune-sender", whatsapp_channel_enabled=True,
        whatsapp_capability_proof="sandbox-verified",
        whatsapp_capability_proof_ref="reviewed-proof",
    )
    values.update(overrides)
    return LoopMessageProvider(api_client=api_client, **values)


def _payload(**overrides):
    payload = {
        "event": "message_inbound", "channel": "whatsapp",
        "contact": "+15550000001", "sender": "fortune-sender",
        "text": "crop update", "message_type": "text",
        "message_id": "provider-message-1", "webhook_id": "provider-webhook-1",
    }
    payload.update(overrides)
    return payload


def test_template_send_preserves_provider_template_and_parameters():
    provider = FakeLoopMessageProvider()
    result = provider.send_template(
        contact="+15550000001", sender="fake-whatsapp-sender",
        template_id="weekly-checkin-hi-v1", locale="hi-IN",
        parameters={"farm": "North Block"}, passthrough="run-1",
    )
    assert result.provider_message_id == "fake-message-1"
    assert provider.sent[0]["template_id"] == "weekly-checkin-hi-v1"
    assert provider.sent[0]["parameters"] == {"farm": "North Block"}


def test_normalized_reply_exposes_reply_to_and_opt_out_without_raw_address():
    event = FakeLoopMessageProvider().normalize_webhook({
        "event": "message_inbound", "webhook_id": "evt-1", "message_id": "msg-2",
        "contact": "+15550000001", "sender": "fake-whatsapp-sender",
        "text": "STOP", "reply_to_message_id": "outbound-1",
    })
    assert event["reply_to_message_id"] == "outbound-1"
    assert event["intent"] == "opt_out"


def test_real_provider_does_not_infer_opt_out_before_sandbox_proof():
    provider = LoopMessageProvider(
        "organization-key", "webhook-token", "sender-1",
        whatsapp_channel_enabled=True,
        whatsapp_capability_proof="sandbox-verified",
        whatsapp_capability_proof_ref="test-sandbox-proof",
    )

    event = provider.normalize_webhook({
        "event": "message_inbound", "webhook_id": "evt-stop-1", "message_id": "msg-stop-1",
        "contact": "+15550000001", "sender": "sender-1", "text": "STOP",
    })

    assert event["intent"] is None


def test_real_template_send_stays_disabled_without_a_proven_wire_mapping():
    provider = LoopMessageProvider(
        "organization-key", "webhook-token", "sender-1",
        whatsapp_channel_enabled=True,
        whatsapp_capability_proof="sandbox-verified",
        whatsapp_capability_proof_ref="test-sandbox-proof",
    )

    with pytest.raises(RuntimeError, match="template contract is not sandbox-proven"):
        provider.send_template(
            contact="+15550000001", sender="sender-1",
            template_id="weekly-checkin-hi-v1", locale="hi-IN",
            parameters={"farm": "North Block"}, passthrough="run-1",
        )


def test_normalized_attachment_references_are_opaque():
    source_url = "https://provider.example.invalid/private/photo.jpg"
    event = FakeLoopMessageProvider().normalize_webhook({
        "event": "message_inbound", "webhook_id": "evt-media-1", "message_id": "msg-media-1",
        "contact": "+15550000001", "sender": "fake-whatsapp-sender",
        "text": "", "attachments": [source_url],
    })

    assert len(event["attachment_references"]) == 1
    assert source_url not in event["attachment_references"][0]


@pytest.mark.parametrize(
    "overrides",
    [
        {"message_id": ""},
        {"contact": "15550000001"},
        {"passthrough": "x" * 1001},
        {"text": {"unexpected": "shape"}},
        {"attachments": ["https://example.invalid/a"] * 11},
    ],
)
def test_real_provider_rejects_malformed_direct_webhook_shapes(overrides):
    provider = LoopMessageProvider(
        "organization-key", "webhook-token", "sender-1",
        whatsapp_channel_enabled=True,
        whatsapp_capability_proof="sandbox-verified",
        whatsapp_capability_proof_ref="test-sandbox-proof",
    )
    payload = {
        "event": "message_inbound", "webhook_id": "evt-1", "message_id": "msg-1",
        "contact": "+15550000001", "sender": "sender-1", "text": "update",
    }
    payload.update(overrides)

    with pytest.raises(ValueError):
        provider.normalize_webhook(payload)


def test_provider_ignores_call_site_sender_and_forces_configured_sender():
    client = RecordingLoopMessageClient()
    provider = proven_provider(api_client=client)
    provider.send_message(
        "+15550000001", "update", "attacker-selected-sender", "opaque-1",
        attachments=("https://media.example/photo.jpg",), reply_to_id="message-1",
    )
    assert client.requests[0].sender == "fortune-sender"
    assert client.requests[0].to_payload()["channel"] == "whatsapp"
    assert client.requests[0].to_payload()["attachments"] == ["https://media.example/photo.jpg"]


def test_group_payload_is_typed_but_rejected_before_domain_normalization():
    with pytest.raises(ValueError, match="group"):
        proven_provider().normalize_webhook(_payload(group={"id": "group-1"}))


@pytest.mark.parametrize("kwargs", [
    {"sender_id": None},
    {"whatsapp_capability_proof": None}, {"whatsapp_capability_proof_ref": None},
    {"whatsapp_channel_enabled": False},
])
def test_invalid_provider_configuration_makes_zero_client_calls(kwargs):
    client = RecordingLoopMessageClient()
    provider = proven_provider(api_client=client, **kwargs)
    with pytest.raises((RuntimeError, ValueError)):
        provider.send_message("+15550000001", "update", None, "opaque-1")
    assert client.calls == []


@pytest.mark.parametrize(
    ("proof_reference", "enabled"),
    [
        ("r" * 200, True),
        ("r" * 201, False),
        (" \t ", False),
        ("review\x00reference", False),
        (42, False),
    ],
)
def test_transport_requires_bounded_safe_capability_and_ordinary_proof_references(
    proof_reference, enabled,
):
    capability = proven_provider(whatsapp_capability_proof_ref=proof_reference)
    ordinary = proven_provider(
        ordinary_proactive_proof="conversation-window-proven",
        ordinary_proactive_proof_ref=proof_reference,
    )

    assert capability.whatsapp_transport_enabled is enabled
    assert ordinary.ordinary_workflow_transport_enabled is enabled


@pytest.mark.parametrize("contact,attachments", [
    ("not-a-phone", ()),
    ("+15550000001", ("http://insecure.example/photo.jpg",)),
])
def test_invalid_send_inputs_make_zero_client_calls(contact, attachments):
    client = RecordingLoopMessageClient()
    provider = proven_provider(api_client=client)
    with pytest.raises(ValueError):
        provider.send_message(contact, "update", None, "opaque-1", attachments=attachments)
    assert client.calls == []


def test_missing_channel_is_only_admitted_with_reviewed_sandbox_proof():
    payload = _payload(channel=None)
    proven_provider().normalize_webhook(payload)
    with pytest.raises(ValueError, match="channel"):
        proven_provider(whatsapp_capability_proof=None).normalize_webhook(payload)


def test_reaction_never_yields_intent_and_delivery_never_implies_work_completion():
    provider = proven_provider()
    reaction = provider.normalize_webhook(_payload(event="message_reaction", message_type="reaction", reaction="like"))
    delivery = provider.normalize_webhook(_payload(event="message_delivered"))
    assert reaction["intent"] is None
    assert delivery["intent"] is None
    assert delivery["event_type"] == "message_delivered"


def test_status_lookup_requires_transport_proof_before_client_call():
    client = RecordingLoopMessageClient()
    provider = proven_provider(api_client=client, whatsapp_capability_proof=None)
    with pytest.raises(RuntimeError):
        provider.get_message_status("provider-message-1")
    assert client.calls == []


def test_attachment_download_requires_transport_proof_before_http(monkeypatch):
    provider = proven_provider(whatsapp_capability_proof=None)
    def unexpected_http(*args, **kwargs):
        raise AssertionError("HTTP must not be attempted without capability proof")
    monkeypatch.setattr("ffl.communications.loopmessage.httpx.stream", unexpected_http)
    with pytest.raises(RuntimeError, match="capability"):
        provider.download_inbound_attachment("https://media.example/photo.jpg")


@pytest.mark.parametrize("event", ["message_delivered", "message_failed", "message_scheduled", "unknown"])
@pytest.mark.parametrize("sender", [None, "wrong-sender", "différent-sender", "fortune-sender"])
def test_every_admitted_webhook_event_requires_configured_sender(event, sender):
    payload = _payload(event=event, sender=sender)
    provider = proven_provider()
    if sender == "fortune-sender":
        provider.normalize_webhook(payload)
    else:
        with pytest.raises(ValueError, match="sender"):
            provider.normalize_webhook(payload)


def test_nested_unknown_webhook_fields_are_not_projected_into_normalized_raw():
    payload = _payload(
        api_version="1.0", error_code=500,
        future_provider_field={"secret": "must-not-retain"},
        nested_unknown={"sender": "spoof"},
    )
    normalized = proven_provider().normalize_webhook(payload)
    assert normalized["raw"] == {"api_version": "1.0", "error_code": 500}
