"""Small, provider-specific client for LoopMessage's Conversation API.

The rest of Fortune speaks through ``CommunicationsProvider``.  This module
owns only LoopMessage's HTTP wire contract so the provider can be replaced or
tested without leaking API details into workflow, identity, or farm logic.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, Mapping, Optional
import math
from urllib.parse import quote, urlparse

import httpx

from ffl.communications.ports import (
    MessageStatus,
    ProviderAmbiguousError,
    ProviderRejectedError,
    SendResult,
)
from ffl.communications.loopmessage_contract import (
    AudienceStatus,
    OptInUrl,
    PresenceRequest,
    ReactionRequest,
    SendMessageRequest,
    SenderDetails,
    VoiceMessageRequest,
    identifiers_match,
    require_e164,
    require_identifier,
)


DEFAULT_API_BASE_URL = "https://a.loopmessage.com"
DEFAULT_TIMEOUT_SECONDS = 15.0
OPT_IN_BODY = "Continue with Fortune [opt-in-code]"

HttpRequest = Callable[..., httpx.Response]


class ProviderUnavailableError(RuntimeError):
    """A read-only provider lookup could not establish availability."""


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
        if (
            isinstance(timeout_seconds, bool)
            or not isinstance(timeout_seconds, (int, float))
            or not math.isfinite(timeout_seconds)
            or not 0 < timeout_seconds <= 60.0
        ):
            raise ValueError("LoopMessage timeout must be finite and between 0 and 60 seconds")
        self.organization_api_key = organization_api_key
        self.api_base_url = _validated_api_base_url(api_base_url or DEFAULT_API_BASE_URL)
        self.timeout_seconds = float(timeout_seconds)
        self._request = request or httpx.request

    def send_message(self, request: SendMessageRequest) -> SendResult:
        if not isinstance(request, SendMessageRequest):
            raise TypeError("send_message requires SendMessageRequest")
        return self._accepted_send(request.to_payload())

    def send_voice_message(self, request: VoiceMessageRequest) -> SendResult:
        if not isinstance(request, VoiceMessageRequest):
            raise TypeError("send_voice_message requires VoiceMessageRequest")
        return self._accepted_send(request.to_payload())

    def send_reaction(self, request: ReactionRequest) -> SendResult:
        if not isinstance(request, ReactionRequest):
            raise TypeError("send_reaction requires ReactionRequest")
        return self._accepted_send(request.to_payload())

    def send_presence(self, request: PresenceRequest) -> bool:
        if not isinstance(request, PresenceRequest):
            return False
        try:
            response = self._call("POST", "/api/v1/message/show-typing/", json=request.to_payload())
            return _successful_boolean_response(response, ambiguous=False)
        except (httpx.HTTPError, ProviderUnavailableError, ValueError, TypeError):
            return False

    def _accepted_send(self, payload: Dict[str, Any]) -> SendResult:
        try:
            response = self._call("POST", "/api/v1/message/send/", json=payload)
        except (httpx.HTTPError, TimeoutError, ValueError) as error:
            raise ProviderAmbiguousError("LoopMessage send response was ambiguous") from error
        body = _json_body(response)
        if 500 <= response.status_code <= 599:
            raise ProviderAmbiguousError("LoopMessage send response was ambiguous")
        if 400 <= response.status_code <= 499 or body.get("success") is False:
            raise ProviderRejectedError(_error_code(body))
        if not response.is_success:
            raise ProviderAmbiguousError("LoopMessage send response was ambiguous")
        message_id = body.get("message_id")
        try:
            message_id = require_identifier(message_id, "message_id")
        except ValueError:
            raise ProviderAmbiguousError("LoopMessage send acceptance was missing its message id")
        return SendResult(provider_message_id=message_id, status="accepted")

    def generate_opt_in_url(self, parameter: str) -> OptInUrl:
        if not isinstance(parameter, str) or not parameter or len(parameter) > 1000:
            raise ValueError("LoopMessage opt-in parameter is required")
        response = self._read_call(
            "POST", "/api/v1/opt-in/generate-url/",
            json={"body": OPT_IN_BODY, "ffl_correlation": parameter},
        )
        body = _required_json(response)
        try:
            return OptInUrl(opt_in_id=body.get("id"), url=body.get("url"))
        except (TypeError, ValueError) as error:
            raise ProviderUnavailableError("LoopMessage opt-in URL was unavailable") from error

    def get_audience_status(self, contact: str) -> AudienceStatus:
        require_e164(contact)
        response = self._read_call(
            "GET", "/api/v1/audience/check-status/{0}/".format(quote(contact, safe="+")),
        )
        if response.status_code == 404:
            return AudienceStatus(contact=contact, status="unknown")
        body = _required_json(response)
        value = body.get("status")
        normalized = value.lower() if isinstance(value, str) else "unknown"
        if normalized in {"subscribed", "active", "opted_in", "opt-in"}:
            normalized = "active"
        elif normalized not in {"unsubscribed", "unknown"}:
            normalized = "unknown"
        return AudienceStatus(contact=contact, status=normalized)

    def get_sender_details(self, sender_id: str) -> SenderDetails:
        require_identifier(sender_id, "sender_id")
        response = self._read_call(
            "GET", "/api/v1/sender/{0}/".format(quote(sender_id, safe="")),
        )
        if response.status_code == 404:
            raise ProviderUnavailableError("LoopMessage sender details were unavailable")
        body = _required_json(response)
        try:
            returned_id = require_identifier(body.get("id"), "sender_id")
        except ValueError as error:
            raise ProviderUnavailableError("LoopMessage sender details were unavailable") from error
        if not identifiers_match(returned_id, sender_id):
            raise ProviderUnavailableError("LoopMessage sender details were unavailable")
        value = body.get("status")
        normalized = value.lower() if isinstance(value, str) else "unknown"
        if normalized not in {"active", "inactive"}:
            normalized = "unknown"
        system = body.get("system")
        if not isinstance(system, Mapping):
            raise ProviderUnavailableError("LoopMessage sender details were unavailable")
        whatsapp_state = system.get("whatsapp")
        if whatsapp_state not in {"active", "degradation", "outage"}:
            raise ProviderUnavailableError("LoopMessage sender details were unavailable")
        return SenderDetails(
            sender_id=returned_id, status=normalized, whatsapp_state=whatsapp_state,
        )

    def get_message_status(self, provider_message_id: str) -> Optional[MessageStatus]:
        if not isinstance(provider_message_id, str) or not provider_message_id:
            raise ValueError("LoopMessage message id is required")
        requested_id = require_identifier(provider_message_id, "message_id")
        response = self._read_call(
            "GET", "/v1/message/status/{0}/".format(quote(requested_id, safe="")),
        )
        if response.status_code == 404:
            return None
        body = _required_json(response)
        if not response.is_success or body.get("success") is False:
            raise ProviderRejectedError(_error_code(body))
        value = body.get("status")
        if not isinstance(value, str) or value.lower() not in {
            "processing", "failed", "delivered", "unknown",
        }:
            raise ProviderUnavailableError("LoopMessage status was unavailable")
        returned_id = body.get("message_id")
        if returned_id is None:
            returned_id = requested_id
        else:
            try:
                returned_id = require_identifier(returned_id, "message_id")
            except ValueError as error:
                raise ProviderUnavailableError("LoopMessage status was unavailable") from error
            if not identifiers_match(returned_id, requested_id):
                raise ProviderUnavailableError("LoopMessage status was unavailable")
        return MessageStatus(
            returned_id,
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

    def _read_call(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        try:
            response = self._call(method, path, **kwargs)
        except httpx.HTTPError as error:
            raise ProviderUnavailableError("LoopMessage provider was unavailable") from error
        if 500 <= response.status_code <= 599:
            raise ProviderUnavailableError("LoopMessage provider was unavailable")
        if 300 <= response.status_code <= 399:
            raise ProviderUnavailableError("LoopMessage provider was unavailable")
        if 400 <= response.status_code <= 499 and response.status_code != 404:
            raise ProviderRejectedError(_error_code(_json_body(response)))
        return response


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


def _required_json(response: httpx.Response) -> Dict[str, Any]:
    body = _json_body(response)
    if not body:
        raise ProviderUnavailableError("LoopMessage response was unavailable")
    return body


def _successful_boolean_response(response: httpx.Response, *, ambiguous: bool) -> bool:
    body = _json_body(response)
    if 400 <= response.status_code <= 499 or body.get("success") is False:
        return False
    if 500 <= response.status_code <= 599 or not response.is_success:
        if ambiguous:
            raise ProviderAmbiguousError("LoopMessage response was ambiguous")
        return False
    return body.get("success") is True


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
