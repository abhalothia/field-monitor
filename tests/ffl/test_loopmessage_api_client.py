import json
from pathlib import Path

import httpx
import pytest

from ffl.communications.loopmessage_client import LoopMessageApiClient, ProviderUnavailableError
from ffl.communications.ports import ProviderAmbiguousError, ProviderRejectedError
from ffl.communications.loopmessage_contract import (
    AudienceStatus,
    PresenceRequest,
    ReactionRequest,
    SendMessageRequest,
    SenderDetails,
    VoiceMessageRequest,
)


_FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "loopmessage"


def _fixture(name):
    return json.loads((_FIXTURES / (name + ".json")).read_text(encoding="utf-8"))


def _response(status: int, body=None) -> httpx.Response:
    return httpx.Response(
        status,
        json={} if body is None else body,
        request=httpx.Request("POST", "https://a.loopmessage.com/test"),
    )


def test_client_sends_the_exact_conversation_api_request_and_records_acceptance():
    observed = {}

    def request(method, url, **kwargs):
        observed.update({"method": method, "url": url, **kwargs})
        return _response(200, {"success": True, "message_id": "provider-message-1"})

    client = LoopMessageApiClient("organization-key", request=request)
    result = client.send_message(SendMessageRequest(
        contact="+15550000001", text="Farm update", sender="sender-id",
        passthrough="ffl:interaction-token",
    ))

    assert result.provider_message_id == "provider-message-1"
    assert result.status == "accepted"
    assert observed["method"] == "POST"
    assert observed["url"] == "https://a.loopmessage.com/api/v1/message/send/"
    assert observed["headers"] == {
        "Authorization": "organization-key",
        "Content-Type": "application/json",
    }
    assert observed["json"]["channel"] == "whatsapp"
    assert observed["json"] == {"contact": "+15550000001", "sender": "sender-id", "channel": "whatsapp", "text": "Farm update", "passthrough": "ffl:interaction-token"}
    assert observed["follow_redirects"] is False


def test_client_uses_current_code_field_for_definite_rejection():
    client = LoopMessageApiClient(
        "organization-key",
        request=lambda *args, **kwargs: _response(400, {"success": False, "code": 321}),
    )

    with pytest.raises(ProviderRejectedError) as rejected:
        client.send_message(SendMessageRequest("+15550000001", "sender", text="test"))

    assert rejected.value.error_code == 321


@pytest.mark.parametrize(
    "method_name,path,request_obj",
    [
        ("send_voice_message", "/api/v1/message/send/", VoiceMessageRequest("+15550000001", "sender", "https://media.example/a.ogg")),
        ("send_reaction", "/api/v1/message/send/", ReactionRequest("+15550000001", "sender", "message-1", "like")),
        ("send_presence", "/api/v1/message/show-typing/", PresenceRequest(message_id="message-1", typing_seconds=5)),
    ],
)
def test_client_uses_documented_post_paths(method_name, path, request_obj):
    observed = {}
    client = LoopMessageApiClient(
        "organization-key",
        request=lambda method, url, **kwargs: observed.update(method=method, url=url, kwargs=kwargs)
        or _response(200, {"success": True, "message_id": "message-1"}),
    )
    getattr(client, method_name)(request_obj)
    assert (observed["method"], observed["url"]) == ("POST", "https://a.loopmessage.com" + path)


def test_client_emits_exact_json_bodies_for_voice_reaction_and_presence():
    seen = []
    client = LoopMessageApiClient(
        "organization-key",
        request=lambda method, url, **kwargs: seen.append(kwargs["json"]) or _response(200, {"success": True, "message_id": "message-1"}),
    )
    client.send_voice_message(VoiceMessageRequest("+15550000001", "sender", "https://media.example/audio.mp3"))
    client.send_reaction(ReactionRequest("+15550000001", "sender", "message-1", "like"))
    client.send_presence(PresenceRequest(message_id="message-1", typing_seconds=5))
    assert seen == [
        {"contact": "+15550000001", "sender": "sender", "channel": "whatsapp", "media_url": "https://media.example/audio.mp3"},
        {"contact": "+15550000001", "sender": "sender", "channel": "whatsapp", "message_id": "message-1", "reaction": "like"},
        {"channel": "whatsapp", "message_id": "message-1", "typing": 5},
    ]


@pytest.mark.parametrize("method,request_obj", [
    ("send_message", {}), ("send_voice_message", object()), ("send_reaction", object()), ("send_presence", object()),
])
def test_client_rejects_non_contract_request_before_transport(method, request_obj):
    called = []
    client = LoopMessageApiClient("organization-key", request=lambda *args, **kwargs: called.append(True))
    if method == "send_presence":
        assert getattr(client, method)(request_obj) is False
    else:
        with pytest.raises((TypeError, ValueError)):
            getattr(client, method)(request_obj)
    assert called == []


@pytest.mark.parametrize("message_id", ["", "x" * 201, "bad\u0000id"])
def test_client_rejects_invalid_accepted_message_id_as_ambiguous(message_id):
    client = LoopMessageApiClient("organization-key", request=lambda *args, **kwargs: _response(200, {"success": True, "message_id": message_id}))
    with pytest.raises(ProviderAmbiguousError):
        client.send_message(SendMessageRequest("+15550000001", "sender", text="hello"))


@pytest.mark.parametrize("failure", [TimeoutError("timed out"), ValueError("malformed")])
def test_client_converts_send_transport_failures_to_ambiguous(failure):
    def request(*args, **kwargs):
        raise failure
    client = LoopMessageApiClient("organization-key", request=request)
    with pytest.raises(ProviderAmbiguousError):
        client.send_message(SendMessageRequest("+15550000001", "sender", text="hello"))


def test_client_converts_malformed_success_json_to_ambiguous():
    class MalformedResponse:
        status_code = 200
        is_success = True
        def json(self):
            raise ValueError("not json")
    client = LoopMessageApiClient("organization-key", request=lambda *args, **kwargs: MalformedResponse())
    with pytest.raises(ProviderAmbiguousError):
        client.send_message(SendMessageRequest("+15550000001", "sender", text="hello"))


def test_client_normalizes_audience_enum_and_handles_missing_status_records():
    responses = iter([
        _response(200, {"status": "subscribed"}),
        _response(404, {}),
    ])
    client = LoopMessageApiClient("organization-key", request=lambda *args, **kwargs: next(responses))
    assert client.get_audience_status("+15550000001") == AudienceStatus("+15550000001", "active")
    assert client.get_message_status("missing") is None


@pytest.mark.parametrize(
    ("fixture_name", "expected"),
    [
        ("sender-details-active", SenderDetails("sender-1", "active", "active")),
        ("sender-details-degradation", SenderDetails("sender-1", "active", "degradation")),
        ("sender-details-outage", SenderDetails("sender-1", "active", "outage")),
    ],
)
def test_client_parses_the_current_official_nested_sender_whatsapp_state(fixture_name, expected):
    client = LoopMessageApiClient(
        "organization-key",
        request=lambda *args, **kwargs: _response(200, _fixture(fixture_name)),
    )
    assert client.get_sender_details("sender-1") == expected


@pytest.mark.parametrize(
    "body",
    [
        {"id": "different-sender", "status": "active", "system": {"whatsapp": "active"}},
        {"id": "différent-sender", "status": "active", "system": {"whatsapp": "active"}},
        {"status": "active", "system": {"whatsapp": "active"}},
        {"id": "sender-1", "status": "active"},
        {"id": "sender-1", "status": "active", "system": []},
        {"id": "sender-1", "status": "active", "system": {"whatsapp": "new-state"}},
    ],
)
def test_client_fails_closed_for_mismatched_or_malformed_sender_details(body):
    client = LoopMessageApiClient(
        "organization-key", request=lambda *args, **kwargs: _response(200, body),
    )
    with pytest.raises(ProviderUnavailableError, match="unavailable"):
        client.get_sender_details("sender-1")


def test_client_uses_explicit_audience_and_sender_get_paths():
    seen = []
    responses = iter([
        _response(200, {"status": "active"}),
        _response(200, {"id": "sender-1", "status": "inactive", "system": {"whatsapp": "outage"}}),
    ])
    client = LoopMessageApiClient("organization-key", request=lambda method, url, **kwargs: seen.append((method, url)) or next(responses))
    client.get_audience_status("+15550000001")
    client.get_sender_details("sender-1")
    assert seen == [("GET", "https://a.loopmessage.com/api/v1/audience/check-status/+15550000001/"), ("GET", "https://a.loopmessage.com/api/v1/sender/sender-1/")]


def test_client_generates_opt_in_url_with_exact_post_wire_contract():
    observed = {}

    def request(method, url, **kwargs):
        observed.update(method=method, url=url, kwargs=kwargs)
        return _response(200, _fixture("opt-in-response"))

    result = LoopMessageApiClient("organization-key", request=request).generate_opt_in_url("opaque-parameter")

    assert result.opt_in_id == "opt-in-1"
    assert result.url == "https://opt-in.imsg.link/opt-in/example/?id=opt-in-1&body=code"
    assert (observed["method"], observed["url"]) == ("POST", "https://a.loopmessage.com/api/v1/opt-in/generate-url/")
    assert observed["kwargs"]["json"] == _fixture("opt-in-request")
    assert "params" not in observed["kwargs"]


@pytest.mark.parametrize(
    "body",
    [
        {"url": "https://opt-in.imsg.link/opt-in/example/?id=missing"},
        {"id": "opt-in-1", "url": "http://opt-in.example.invalid/?id=opt-in-1"},
        {"id": "opt-in-1", "url": "https://opt-in.example.invalid/" + "x" * 2050},
    ],
)
def test_client_rejects_malformed_opt_in_responses(body):
    client = LoopMessageApiClient(
        "organization-key", request=lambda *args, **kwargs: _response(200, body),
    )
    with pytest.raises(ProviderUnavailableError, match="unavailable"):
        client.generate_opt_in_url("opaque-parameter")


@pytest.mark.parametrize(
    "status,body",
    [
        (503, {"success": False, "code": 100}),
        (302, {}),
        (200, {"success": True}),
    ],
)
def test_client_keeps_uncertain_send_outcomes_ambiguous(status, body):
    client = LoopMessageApiClient(
        "organization-key",
        request=lambda *args, **kwargs: _response(status, body),
    )

    with pytest.raises(ProviderAmbiguousError):
        client.send_message(SendMessageRequest("+15550000001", "sender", text="test"))


def test_client_reads_documented_status_without_exposing_provider_prose():
    observed = {}

    def request(method, url, **kwargs):
        observed.update({"method": method, "url": url})
        return _response(200, {
            **_fixture("status-delivered"),
            "message": "provider prose must not escape",
        })

    status = LoopMessageApiClient("organization-key", request=request).get_message_status(
        "provider-message-1",
    )

    assert status is not None
    assert status.provider_message_id == "provider-message-1"
    assert status.status == "delivered"
    assert observed == {
        "method": "GET",
        "url": "https://a.loopmessage.com/v1/message/status/provider-message-1/",
    }


@pytest.mark.parametrize(
    "base_url",
    [
        "http://a.loopmessage.com",
        "https://user:pass@a.loopmessage.com",
        "https://a.loopmessage.com/api",
        "https://a.loopmessage.com?key=value",
    ],
)
def test_client_rejects_non_origin_api_base_urls(base_url):
    with pytest.raises(ValueError, match="HTTPS origin"):
        LoopMessageApiClient("organization-key", base_url)


@pytest.mark.parametrize("timeout", [True, False, float("nan"), float("inf"), 60.001, 0, -1])
def test_client_rejects_invalid_timeout_values(timeout):
    with pytest.raises(ValueError, match="timeout"):
        LoopMessageApiClient("organization-key", timeout_seconds=timeout)


def test_client_bounds_and_encodes_status_id_and_validates_provider_id():
    observed = {}

    def request(method, url, **kwargs):
        observed.update(method=method, url=url)
        return _response(200, {"status": "delivered", "message_id": "id/with?delimiters"})

    status = LoopMessageApiClient("organization-key", request=request).get_message_status("id/with?delimiters")
    assert status.provider_message_id == "id/with?delimiters"
    assert observed["url"].endswith("/v1/message/status/id%2Fwith%3Fdelimiters/")

    client = LoopMessageApiClient(
        "organization-key", request=lambda *args, **kwargs: _response(200, {"status": "delivered", "message_id": "bad\u0000id"}),
    )
    with pytest.raises(ProviderUnavailableError, match="unavailable"):
        client.get_message_status("message-1")


def test_client_status_falls_back_only_when_the_documented_optional_id_is_absent():
    client = LoopMessageApiClient(
        "organization-key",
        request=lambda *args, **kwargs: _response(200, _fixture("status-processing-without-optional-id")),
    )
    status = client.get_message_status("requested-message")
    assert status is not None
    assert status.provider_message_id == "requested-message"
    assert status.status == "processing"


def test_client_status_rejects_a_different_returned_message_id():
    client = LoopMessageApiClient(
        "organization-key",
        request=lambda *args, **kwargs: _response(200, {
            "status": "delivered", "message_id": "different-message",
        }),
    )
    with pytest.raises(ProviderUnavailableError, match="unavailable"):
        client.get_message_status("requested-message")


def test_client_status_treats_a_non_ascii_returned_id_as_unavailable():
    client = LoopMessageApiClient(
        "organization-key",
        request=lambda *args, **kwargs: _response(200, {
            "status": "delivered", "message_id": "différent-message",
        }),
    )
    with pytest.raises(ProviderUnavailableError, match="unavailable"):
        client.get_message_status("requested-message")
