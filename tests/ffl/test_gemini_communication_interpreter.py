from __future__ import annotations

import base64
import json
from types import SimpleNamespace

import pytest

from ffl.communications.communication_interpreter import (
    InterpretationEvidence,
    InterpretationRequest,
)
from ffl.communications.gemini_communication_interpreter import GeminiCommunicationInterpreter
from ffl.services import gemini_structured


def request_fixture(**changes):
    values = {
        "event_id": "event-1",
        "allocation_id": "allocation-1",
        "actor_role": "farmer",
        "source_text": "Leaves have spots.",
        "transcript": "Please call me after checking this.",
        "evidence": (
            InterpretationEvidence("evidence-1", "image/jpeg", b"private-image-bytes"),
            InterpretationEvidence("evidence-2", "audio/mpeg", b"private-audio-bytes"),
        ),
    }
    values.update(changes)
    return InterpretationRequest(**values)


def valid_model_payload():
    return {
        "condition": "watch",
        "problem_type": "reported_leaf_spots",
        "support_requested": True,
        "citations": {
            "condition": ["event-1"],
            "problem_type": ["event-1", "evidence-1"],
            "support_requested": ["event-1"],
        },
        "uncertainties": [{"code": "diagnosis_not_made", "citations": ["event-1"]}],
    }


def completed_response():
    return {
        "status": "completed",
        "steps": [{
            "type": "model_output",
            "content": [{"type": "text", "text": json.dumps(valid_model_payload())}],
        }],
    }


def media_only_projection(kwargs):
    return {
        "prompt": kwargs["prompt"],
        "schema_name": kwargs["schema_name"],
        "media": [(item.mime_type, item.data) for item in kwargs["media"]],
    }


def test_adapter_makes_media_only_request_and_accepts_a_valid_structured_response(monkeypatch):
    captured = {}

    def fake_post(url, *, headers, json, timeout, follow_redirects):
        captured.update({
            "url": url, "headers": headers, "body": json, "timeout": timeout,
            "follow_redirects": follow_redirects,
        })
        return SimpleNamespace(raise_for_status=lambda: None, json=completed_response)

    monkeypatch.setattr(gemini_structured.httpx, "post", fake_post)
    source = "Bearer source-secret; call +15550000000; https://private.example/path"
    transcript = "farmer@example.com said irrigation was 24/7 at 2026-08-17 10:30"

    result = GeminiCommunicationInterpreter(environment={
        "FFL_COMMUNICATION_INTERPRETER_ENABLED": "true", "GEMINI_API_KEY": "test",
    }).interpret(request_fixture(source_text=source, transcript=transcript))

    assert result is not None
    assert result.model == "gemini-3.5-flash-lite"
    assert result.adapter_version == "communication-v1"
    assert captured["url"] == gemini_structured.INTERACTIONS_URL
    assert captured["body"]["store"] is False
    assert captured["body"]["input"][0]["type"] == "text"
    assert captured["body"]["input"][1:] == [
        {
            "type": "image", "mime_type": "image/jpeg",
            "data": base64.b64encode(b"private-image-bytes").decode("ascii"),
        },
        {
            "type": "audio", "mime_type": "audio/mpeg",
            "data": base64.b64encode(b"private-audio-bytes").decode("ascii"),
        },
    ]
    prompt = captured["body"]["input"][0]["text"]
    assert "Actor role: farmer" in prompt
    assert "Allocation ID: allocation-1" in prompt
    assert "Event ID: event-1" in prompt
    assert "evidence-1 (image/jpeg)" in prompt
    assert "may infer only from inline media" in prompt
    assert "unknown values and uncertainty" in prompt
    captured_body = json.dumps(captured["body"], sort_keys=True)
    captured_base64 = [block["data"] for block in captured["body"]["input"][1:]]
    for private_value in (source, transcript, "source-secret", "farmer@example.com"):
        assert private_value not in prompt
        assert private_value not in captured_body
        assert base64.b64encode(private_value.encode()).decode() not in captured_base64
        assert private_value not in repr(result)


@pytest.mark.parametrize("source", [
    "farmer@example.com", "https://provider.example/private", "www.provider.example",
    "provider.example.com", "192.0.2.1", "2001:db8::1", "ftp://provider.example/private",
    "mailto:farmer@example.com", "＋９１／９８７６５／４３２１０", "00919876543210",
    "password is source-secret", "API key source-secret", "x-goog-api-key: source-secret",
    "secret = source-secret", "Bearer source-secret-token", "token source-secret",
    "authorization is Basic source-secret", "private_key=source-secret", "client secret: source-secret",
    "उपयोगकर्ता@उदाहरण.भारत", "user@xn--e1afmkfd.xn--p1ai", "x://private.example",
    "urn:private:opaque-value", "sip:farmer@example.invalid", "magnet:?xt=urn:btih:opaque",
    "tel:+15550000000", "data:text/plain,private", "field.unknown/path", "例子.测试/path",
    "9876543210", "call 1111111111", "Call (987) 654-3210",
    "Batch +1234567890 kg", "Batch 2026-08-17 yielded 1250 kg from plot 12.",
    "Lot 1234, moisture 12.5%, pH:7.2, irrigation 24/7.", "Cultivar IR64.2026 remains on track.",
    "Ratio was 12345/67890.", "Recorded at 2026-08-17 10:30.",
])
def test_source_and_transcript_never_change_the_media_only_boundary_request(monkeypatch, source):
    calls = []
    monkeypatch.setattr(gemini_structured, "structured_multimodal_output", lambda **kwargs: (
        calls.append(media_only_projection(kwargs)) or valid_model_payload(), kwargs["model"],
    ))
    interpreter = GeminiCommunicationInterpreter(environment={
        "FFL_COMMUNICATION_INTERPRETER_ENABLED": "true", "GEMINI_API_KEY": "test",
    })

    baseline = interpreter.interpret(request_fixture(source_text="", transcript=None))
    varied = interpreter.interpret(request_fixture(source_text=source, transcript=source))

    assert baseline is not None
    assert varied is not None
    assert calls[1] == calls[0]
    assert source not in repr(varied)


def test_adapter_rejects_text_only_requests_without_a_boundary_call(monkeypatch):
    monkeypatch.setattr(gemini_structured, "structured_multimodal_output", lambda **_kwargs: (
        (_ for _ in ()).throw(AssertionError("must not call Gemini"))
    ))
    request = request_fixture(
        source_text="arbitrary credential token=source-secret and crop prose",
        transcript="call +15550000000", evidence=(),
    )

    assert GeminiCommunicationInterpreter(environment={
        "FFL_COMMUNICATION_INTERPRETER_ENABLED": "true", "GEMINI_API_KEY": "test",
    }).interpret(request) is None


def test_adapter_discards_provider_errors_without_a_source_derived_error(monkeypatch, caplog):
    source = "private-source-token=credential-value"
    captured = {}

    def failing_boundary(**kwargs):
        captured.update(media_only_projection(kwargs))
        raise RuntimeError(source)

    monkeypatch.setattr(gemini_structured, "structured_multimodal_output", failing_boundary)
    result = GeminiCommunicationInterpreter(environment={
        "FFL_COMMUNICATION_INTERPRETER_ENABLED": "true", "GEMINI_API_KEY": "test",
    }).interpret(request_fixture(source_text=source, transcript=source))

    assert result is None
    assert source not in captured["prompt"]
    assert not caplog.records


@pytest.mark.parametrize("environment", [
    {},
    {"FFL_COMMUNICATION_INTERPRETER_ENABLED": "false", "GEMINI_API_KEY": "test"},
    {"FFL_COMMUNICATION_INTERPRETER_ENABLED": "true"},
])
def test_adapter_is_dark_or_uncredentialed_without_calling_gemini(monkeypatch, environment):
    monkeypatch.setattr(gemini_structured, "structured_multimodal_output", lambda **_kwargs: (
        (_ for _ in ()).throw(AssertionError("must not call Gemini"))
    ))
    interpreter = GeminiCommunicationInterpreter(environment=environment)

    assert interpreter.enabled is False
    assert interpreter.interpret(request_fixture()) is None


@pytest.mark.parametrize("boundary_result", [
    (None, None),
    ({"condition": "watch"}, "gemini-test"),
    ({"refusal": "cannot help"}, "gemini-test"),
    ({"condition": "watch", "tool": "write"}, "gemini-test"),
])
def test_adapter_fails_closed_for_unavailable_malformed_or_action_payloads(monkeypatch, boundary_result):
    monkeypatch.setattr(gemini_structured, "structured_multimodal_output", lambda **_kwargs: boundary_result)
    interpreter = GeminiCommunicationInterpreter(environment={
        "FFL_COMMUNICATION_INTERPRETER_ENABLED": "true", "GEMINI_API_KEY": "test",
    })

    assert interpreter.interpret(request_fixture()) is None


def test_adapter_exposes_separate_safe_model_and_adapter_metadata_without_credentials():
    interpreter = GeminiCommunicationInterpreter(environment={
        "FFL_COMMUNICATION_INTERPRETER_ENABLED": "true", "GEMINI_API_KEY": "private-key",
        "FFL_GEMINI_MODEL": "gemini-custom",
    })

    assert interpreter.enabled is True
    assert interpreter.model == "gemini-custom"
    assert interpreter.adapter_version == "communication-v1"
    assert interpreter.version == "communication-v1"
    assert "private-key" not in repr(interpreter)


def test_adapter_metadata_rejects_an_unsafe_configured_model_by_falling_back_to_the_safe_default():
    interpreter = GeminiCommunicationInterpreter(environment={
        "FFL_COMMUNICATION_INTERPRETER_ENABLED": "true", "GEMINI_API_KEY": "private-key",
        "FFL_GEMINI_MODEL": "unsafe model\nprivate-key",
    })

    assert interpreter.model == gemini_structured.DEFAULT_MODEL
    assert interpreter.adapter_version == "communication-v1"
