"""Small, provider-specific client for LoopMessage's Conversation API.

The rest of Fortune speaks through ``CommunicationsProvider``.  This module
owns only LoopMessage's HTTP wire contract so the provider can be replaced or
tested without leaking API details into workflow, identity, or farm logic.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, Optional
from urllib.parse import urlparse

import httpx

from ffl.communications.ports import (
    MessageStatus,
    ProviderAmbiguousError,
    ProviderRejectedError,
    SendResult,
)


DEFAULT_API_BASE_URL = "https://a.loopmessage.com"
DEFAULT_TIMEOUT_SECONDS = 15.0

HttpRequest = Callable[..., httpx.Response]


class LoopMessageApiClient:
    """The bounded subset of LoopMessage used by Fortune.

    A successful send response proves provider acceptance only.  Every
    uncertain outcome stays ambiguous so callers reconcile it instead of
    risking a duplicate send.
    """

    def __init__(
        self,
        organization_api_key: str,
        api_base_url: Optional[str] = None,
        *,
        request: Optional[HttpRequest] = None,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    ) -> None:
        if not isinstance(organization_api_key, str) or not organization_api_key:
            raise ValueError("LoopMessage organization API key is required")
        if not isinstance(timeout_seconds, (int, float)) or timeout_seconds <= 0:
            raise ValueError("LoopMessage timeout must be positive")
        self.organization_api_key = organization_api_key
        self.api_base_url = _validated_api_base_url(api_base_url or DEFAULT_API_BASE_URL)
        self.timeout_seconds = float(timeout_seconds)
        self._request = request or httpx.request

    def send_message(self, payload: Dict[str, Any]) -> SendResult:
        response = self._call("POST", "/api/v1/message/send/", json=payload)
        body = _json_body(response)
        if 500 <= response.status_code <= 599:
            raise ProviderAmbiguousError("LoopMessage send response was ambiguous")
        if 400 <= response.status_code <= 499 or body.get("success") is False:
            raise ProviderRejectedError(_error_code(body))
        if not response.is_success:
            raise ProviderAmbiguousError("LoopMessage send response was ambiguous")
        message_id = body.get("message_id")
        if not isinstance(message_id, str) or not message_id:
            raise ProviderAmbiguousError("LoopMessage send acceptance was missing its message id")
        return SendResult(provider_message_id=message_id, status="accepted")

    def get_message_status(self, provider_message_id: str) -> Optional[MessageStatus]:
        if not isinstance(provider_message_id, str) or not provider_message_id:
            raise ValueError("LoopMessage message id is required")
        response = self._call(
            "GET",
            "/v1/message/status/{0}/".format(provider_message_id),
        )
        body = _json_body(response)
        if response.status_code == 404:
            return None
        if 500 <= response.status_code <= 599:
            raise ProviderAmbiguousError("LoopMessage status response was unavailable")
        if not response.is_success or body.get("success") is False:
            raise ProviderRejectedError(_error_code(body))
        value = body.get("status")
        if not isinstance(value, str) or value.lower() not in {
            "processing", "failed", "delivered", "unknown",
        }:
            raise RuntimeError("LoopMessage returned an invalid message status")
        returned_id = body.get("message_id")
        return MessageStatus(
            returned_id if isinstance(returned_id, str) and returned_id else provider_message_id,
            value.lower(),
            _error_code(body),
        )

    def _call(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        return self._request(
            method,
            self.api_base_url + path,
            headers={
                "Authorization": self.organization_api_key,
                "Content-Type": "application/json",
            },
            timeout=self.timeout_seconds,
            follow_redirects=False,
            **kwargs,
        )


def _validated_api_base_url(value: str) -> str:
    parsed = urlparse(value)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or parsed.path not in {"", "/"}
    ):
        raise ValueError("LoopMessage API base URL must be an HTTPS origin")
    return value.rstrip("/")


def _json_body(response: httpx.Response) -> Dict[str, Any]:
    try:
        body = response.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


def _error_code(body: Dict[str, Any]) -> Optional[int]:
    # The current API documents ``code`` for immediate send failures while
    # status/webhook examples still use ``error_code``.  Accept both without
    # trusting the optional provider prose.
    for key in ("code", "error_code"):
        value = body.get(key)
        if isinstance(value, int) and not isinstance(value, bool):
            return value
        if isinstance(value, str) and value.isdigit():
            return int(value)
    return None
