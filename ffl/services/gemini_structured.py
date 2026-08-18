"""Small, server-only Gemini structured-output boundary.

Only deliberately approved, small fact packs may reach this module.  It never
receives browser input or exposes the server key.  Callers must still validate
every returned field before any private record is changed.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass, field
import json
import os
import re
from typing import Any, Mapping

import httpx


DEFAULT_MODEL = "gemini-3.5-flash-lite"
INTERACTIONS_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
_MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,199}\Z")


@dataclass(frozen=True, slots=True)
class InlineMedia:
    """A bounded inline input block for a single stateless interaction."""

    mime_type: str
    data: bytes = field(repr=False)

    def __post_init__(self) -> None:
        if (
            type(self.mime_type) is not str
            or not self.mime_type.startswith(("image/", "audio/"))
            or type(self.data) is not bytes
            or not self.data
            or len(self.data) > 3 * 1024 * 1024
        ):
            raise ValueError("inline media is invalid")


def configured_model(environment: Mapping[str, str] | None = None) -> str:
    """Return the one bounded Gemini model choice, without browser input."""
    environment = os.environ if environment is None else environment
    configured = str(environment.get("FFL_GEMINI_MODEL") or DEFAULT_MODEL).strip()
    return configured if _MODEL.fullmatch(configured) is not None else DEFAULT_MODEL


def structured_output(
    *,
    prompt: str,
    schema_name: str,
    schema: Mapping[str, Any],
    model: str | None = None,
    timeout_seconds: float = 25.0,
    environment: Mapping[str, str] | None = None,
) -> tuple[dict[str, Any] | None, str | None]:
    """Request validated JSON from Gemini, or quietly return no suggestion.

    The active Interactions endpoint for this project accepts an explicit JSON
    contract in the prompt, rather than a schema envelope. Keeping the schema
    at this boundary makes the contract visible, while caller validation remains
    the only authority for persistence.
    """
    del schema_name
    environment = os.environ if environment is None else environment
    api_key = str(environment.get("GEMINI_API_KEY") or "").strip()
    if model is not None and type(model) is not str:
        return None, None
    selected_model = (model or configured_model(environment)).strip()
    if not api_key or not selected_model:
        return None, None
    try:
        response = httpx.post(
            INTERACTIONS_URL,
            headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
            json={
                "model": selected_model,
                "input": _json_contract_prompt(prompt, schema),
            },
            timeout=timeout_seconds,
        )
        response.raise_for_status()
        body = response.json()
    except (httpx.HTTPError, ValueError, TypeError):
        return None, None
    text = response_text(body)
    if not text:
        return None, None
    try:
        payload = json.loads(strip_code_fence(text))
    except json.JSONDecodeError:
        return None, None
    return (dict(payload), selected_model) if isinstance(payload, Mapping) else (None, None)


def structured_multimodal_output(
    *,
    prompt: str,
    schema_name: str,
    schema: Mapping[str, Any],
    media: tuple[InlineMedia, ...],
    model: str | None = None,
    timeout_seconds: float = 25.0,
    environment: Mapping[str, str] | None = None,
) -> tuple[dict[str, Any] | None, str | None]:
    """Make one private, stateless structured Interactions API request.

    This deliberately has no tool, file, agent, environment, redirect, or
    interaction-history option.  Callers supply only already-bounded inline
    evidence and still validate the decoded payload themselves.
    """
    del schema_name
    environment = os.environ if environment is None else environment
    api_key = str(environment.get("GEMINI_API_KEY") or "").strip()
    if model is not None and type(model) is not str:
        return None, None
    selected_model = (model or configured_model(environment)).strip()
    if not api_key or _MODEL.fullmatch(selected_model) is None:
        return None, None
    if (
        type(prompt) is not str
        or not prompt
        or type(media) is not tuple
        or len(media) > 3
        or any(type(item) is not InlineMedia for item in media)
        or type(timeout_seconds) not in {int, float}
        or not 0 < timeout_seconds <= 25.0
    ):
        return None, None
    try:
        response = httpx.post(
            INTERACTIONS_URL,
            headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
            json={
                "model": selected_model,
                "store": False,
                "input": [
                    {"type": "text", "text": prompt},
                    *(_inline_block(item) for item in media),
                ],
                "response_format": {
                    "type": "text", "mime_type": "application/json", "schema": _json_value(schema),
                },
            },
            timeout=timeout_seconds,
            follow_redirects=False,
        )
        response.raise_for_status()
        body = response.json()
    except (httpx.HTTPError, ValueError, TypeError, OverflowError):
        return None, None
    payload = _parse_completed_multimodal_response(body)
    return (payload, selected_model) if payload is not None else (None, None)


def response_text(payload: Any) -> str | None:
    """Read only model text from the Gemini Interactions envelope.

    Interaction responses include the original user input in ``steps``.  Never
    treat that echoed input as generated output: it could make a validator parse
    the prompt instead of the model's JSON.
    """
    if isinstance(payload, Mapping):
        for key in ("output_text", "outputText", "text"):
            value = payload.get(key)
            if isinstance(value, str):
                return value
        steps = payload.get("steps")
        if isinstance(steps, list):
            for step in steps:
                if not isinstance(step, Mapping):
                    continue
                if str(step.get("type") or "").lower() not in {
                    "model_output", "message", "assistant_output",
                }:
                    continue
                found = _model_content_text(step.get("content"))
                if found:
                    return found
        for key in ("outputs", "output"):
            value = payload.get(key)
            found = _model_content_text(value)
            if found:
                return found
        if str(payload.get("type") or "").lower() in {
            "model_output", "message", "assistant_output",
        }:
            return _model_content_text(payload.get("content"))
    elif isinstance(payload, list):
        for item in payload:
            found = _model_content_text(item)
            if found:
                return found
    return None


def strip_code_fence(value: str) -> str:
    """Tolerate a harmless Markdown fence while retaining strict JSON parsing."""
    value = value.strip()
    if value.startswith("```") and value.endswith("```"):
        return value.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
    return value


def _json_contract_prompt(prompt: str, schema: Mapping[str, Any]) -> str:
    """Make the requested JSON shape explicit without sending any new facts."""
    return prompt + "\n\nReturn JSON only. Required JSON schema:\n" + json.dumps(
        schema, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
    )


def _model_content_text(value: Any) -> str | None:
    if isinstance(value, Mapping):
        if str(value.get("type") or "").lower() in {"text", "output_text"}:
            text = value.get("text")
            if isinstance(text, str):
                return text
        return _model_content_text(value.get("content"))
    if isinstance(value, list):
        for item in value:
            found = _model_content_text(item)
            if found:
                return found
    return None


def _inline_block(item: InlineMedia) -> dict[str, str]:
    return {
        "type": "image" if item.mime_type.startswith("image/") else "audio",
        "data": base64.b64encode(item.data).decode("ascii"),
        "mime_type": item.mime_type,
    }


def _json_value(value: Any) -> Any:
    """Copy a MappingProxy-backed schema into an ordinary JSON value."""
    if isinstance(value, Mapping):
        return {str(key): _json_value(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_json_value(item) for item in value]
    if isinstance(value, list):
        return [_json_value(item) for item in value]
    return value


def _parse_completed_multimodal_response(payload: Any) -> dict[str, Any] | None:
    """Parse only the documented REST model-output envelope for this boundary."""
    if (
        type(payload) is not dict
        or type(payload.get("status")) is not str
        or payload["status"] != "completed"
        or any(key in payload for key in ("text", "output_text", "outputText", "output", "outputs"))
        or _has_disallowed_response_shape(payload)
    ):
        return None
    steps = payload.get("steps")
    if type(steps) is not list:
        return None
    model_steps = [step for step in steps if type(step) is dict and step.get("type") == "model_output"]
    if len(model_steps) != 1:
        return None
    content = model_steps[0].get("content")
    if type(content) is not list or len(content) != 1:
        return None
    block = content[0]
    if type(block) is not dict or block.get("type") != "text" or type(block.get("text")) is not str:
        return None
    try:
        decoded = json.loads(block["text"])
    except (TypeError, json.JSONDecodeError):
        return None
    return decoded if type(decoded) is dict else None


def _has_disallowed_response_shape(value: Any) -> bool:
    if isinstance(value, Mapping):
        if any(key in value for key in (
            "error", "errors", "refusal", "refusals", "tool", "tools", "tool_call", "tool_calls",
            "function_call", "function_calls", "action", "actions",
        )):
            return True
        kind = value.get("type")
        if isinstance(kind, str) and kind.lower() in {
            "tool_call", "function_call", "action", "computer_call", "agent", "message", "assistant_output",
            "refusal", "error",
        }:
            return True
        return any(_has_disallowed_response_shape(item) for item in value.values())
    if isinstance(value, (list, tuple)):
        return any(_has_disallowed_response_shape(item) for item in value)
    return False
