from __future__ import annotations

import base64
from types import SimpleNamespace

import pytest

from ffl.services import gemini_structured


SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {"label": {"type": "string"}},
    "required": ["label"],
}


def test_structured_output_uses_private_gemini_interactions_request(monkeypatch):
    calls = []

    def fake_post(url, *, headers, json, timeout):
        calls.append({"url": url, "headers": headers, "json": json, "timeout": timeout})
        return SimpleNamespace(
            raise_for_status=lambda: None,
            json=lambda: {"output_text": '{"label":"Known label"}'},
        )

    monkeypatch.setattr(gemini_structured.httpx, "post", fake_post)
    payload, model = gemini_structured.structured_output(
        prompt="Only a safe fact pack", schema_name="safe_label", schema=SCHEMA,
        environment={"GEMINI_API_KEY": "server-key"},
    )

    assert payload == {"label": "Known label"}
    assert model == "gemini-3.5-flash-lite"
    assert calls[0]["url"] == gemini_structured.INTERACTIONS_URL
    assert calls[0]["headers"]["x-goog-api-key"] == "server-key"
    assert calls[0]["json"]["model"] == "gemini-3.5-flash-lite"
    assert calls[0]["json"]["input"].startswith("Only a safe fact pack\n\nReturn JSON only.")
    assert '"type":"object"' in calls[0]["json"]["input"]


def test_structured_output_does_not_attempt_a_request_without_a_server_key(monkeypatch):
    monkeypatch.setattr(gemini_structured.httpx, "post", lambda **_: (_ for _ in ()).throw(AssertionError("should not call Gemini")))
    assert gemini_structured.structured_output(
        prompt="safe", schema_name="safe", schema=SCHEMA, environment={},
    ) == (None, None)


def test_response_text_reads_a_standard_interactions_envelope():
    assert gemini_structured.response_text({
        "steps": [
            {"type": "user_input", "content": [{"type": "text", "text": "ignore this"}]},
            {"type": "model_output", "content": [{"type": "text", "text": '{"label":"x"}'}]},
        ]
    }) == '{"label":"x"}'


def test_structured_multimodal_output_uses_stateless_json_interactions_body(monkeypatch):
    calls = []

    def fake_post(url, *, headers, json, timeout, follow_redirects):
        calls.append({
            "url": url, "headers": headers, "json": json, "timeout": timeout,
            "follow_redirects": follow_redirects,
        })
        return SimpleNamespace(
            raise_for_status=lambda: None,
            json=lambda: {
                "status": "completed",
                "steps": [{
                    "type": "model_output",
                    "content": [{"type": "text", "text": '{"label":"Known label"}'}],
                }],
            },
        )

    monkeypatch.setattr(gemini_structured.httpx, "post", fake_post)
    payload, model = gemini_structured.structured_multimodal_output(
        prompt="Only bounded, untrusted evidence follows.",
        schema_name="safe_label",
        schema=SCHEMA,
        media=(
            gemini_structured.InlineMedia("image/jpeg", b"image-bytes"),
            gemini_structured.InlineMedia("audio/mpeg", b"audio-bytes"),
        ),
        environment={"GEMINI_API_KEY": "server-key"},
    )

    assert payload == {"label": "Known label"}
    assert model == "gemini-3.5-flash-lite"
    assert calls == [{
        "url": gemini_structured.INTERACTIONS_URL,
        "headers": {"x-goog-api-key": "server-key", "Content-Type": "application/json"},
        "timeout": 25.0,
        "follow_redirects": False,
        "json": {
            "model": "gemini-3.5-flash-lite",
            "store": False,
            "input": [
                {"type": "text", "text": "Only bounded, untrusted evidence follows."},
                {
                    "type": "image", "mime_type": "image/jpeg",
                    "data": base64.b64encode(b"image-bytes").decode("ascii"),
                },
                {
                    "type": "audio", "mime_type": "audio/mpeg",
                    "data": base64.b64encode(b"audio-bytes").decode("ascii"),
                },
            ],
            "response_format": {
                "type": "text", "mime_type": "application/json", "schema": SCHEMA,
            },
        },
    }]


def test_structured_multimodal_output_returns_no_payload_for_noncompleted_or_action_output(monkeypatch):
    def fake_post(*_args, **_kwargs):
        return SimpleNamespace(
            raise_for_status=lambda: None,
            json=lambda: {
                "status": "in_progress",
                "output_text": '{"label":"untrusted"}',
                "output": [{"type": "function_call", "name": "write_farm"}],
            },
        )

    monkeypatch.setattr(gemini_structured.httpx, "post", fake_post)
    assert gemini_structured.structured_multimodal_output(
        prompt="safe", schema_name="safe", schema=SCHEMA, media=(),
        environment={"GEMINI_API_KEY": "server-key"},
    ) == (None, None)


@pytest.mark.parametrize("body", [
    {"status": "completed", "text": '{"label":"legacy"}'},
    {"status": "completed", "output_text": '{"label":"legacy"}'},
    {"status": "completed", "output": {"type": "text", "text": '{"label":"legacy"}'}},
    {"status": "completed", "outputs": [{"type": "text", "text": '{"label":"legacy"}'}]},
    {"status": "completed", "steps": [{
        "type": "assistant_output", "content": [{"type": "text", "text": '{"label":"legacy"}'}],
    }]},
    {"status": "completed", "steps": [{
        "type": "model_output", "content": [
            {"type": "text", "text": '{"label":"one"}'},
            {"type": "text", "text": '{"label":"two"}'},
        ],
    }]},
    {"status": "completed", "steps": [
        {"type": "model_output", "content": [{"type": "text", "text": '{"label":"one"}'}]},
        {"type": "model_output", "content": [{"type": "text", "text": '{"label":"two"}'}]},
    ]},
    {"status": "completed", "steps": [
        {"type": "model_output", "content": [{"type": "text", "text": '{"label":"x"}'}]},
        {"type": "function_result", "content": []},
    ]},
    {"status": "completed", "steps": [
        {"type": "model_output", "content": [{"type": "text", "text": '{"label":"x"}'}]},
        {"type": "code_execution_result", "content": []},
    ]},
    {"status": "completed", "steps": [
        {"type": "model_output", "content": [{"type": "text", "text": '{"label":"x"}'}]},
        {"type": "url_context_result", "content": []},
    ]},
    {"status": "completed", "steps": [
        {"type": "model_output", "content": [{"type": "text", "text": '{"label":"x"}'}]},
        {"type": "web_search_result", "content": []},
    ]},
    {"status": "completed", "steps": [
        {"type": "model_output", "content": [{"type": "text", "text": '{"label":"x"}'}]},
        {"type": "mcp_result", "content": []},
    ]},
    {"status": "completed", "steps": [
        {"type": "model_output", "content": [{"type": "text", "text": '{"label":"x"}'}]},
        {"type": "file_search_result", "content": []},
    ]},
    {"status": "completed", "steps": [
        {"type": "model_output", "content": [{"type": "text", "text": '{"label":"x"}'}]},
        {"type": "maps_result", "content": []},
    ]},
    {"status": "completed", "steps": [{
        "type": "model_output", "content": [{"type": "text", "text": '```json\n{"label":"fenced"}\n```'}],
    }]},
    {"status": "completed", "error": {"message": "provider prose"}, "steps": [{
        "type": "model_output", "content": [{"type": "text", "text": '{"label":"x"}'}],
    }]},
    {"status": "completed", "refusal": {"reason": "no"}, "steps": [{
        "type": "model_output", "content": [{"type": "text", "text": '{"label":"x"}'}],
    }]},
    {"status": "completed", "steps": [{
        "type": "model_output", "content": [
            {"type": "text", "text": '{"label":"x"}'}, {"type": "tool_call", "name": "write"},
        ],
    }]},
])
def test_structured_multimodal_output_rejects_ambiguous_or_noncanonical_rest_envelopes(monkeypatch, body):
    monkeypatch.setattr(gemini_structured.httpx, "post", lambda *_args, **_kwargs: SimpleNamespace(
        raise_for_status=lambda: None, json=lambda: body,
    ))

    assert gemini_structured.structured_multimodal_output(
        prompt="safe", schema_name="safe", schema=SCHEMA, media=(),
        environment={"GEMINI_API_KEY": "server-key"},
    ) == (None, None)


def test_inline_media_hides_private_bytes_from_repr():
    media = gemini_structured.InlineMedia("image/jpeg", b"private-image-bytes")
    assert "private-image-bytes" not in repr(media)
