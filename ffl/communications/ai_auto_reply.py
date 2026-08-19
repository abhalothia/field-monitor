"""Contextual AI auto-reply for inbound WhatsApp messages.

The reply is grounded in two things:

1. The Fortune operating profile (who the business is), and
2. Per-contact context (whether this phone maps to a known person/role), which
   is looked up read-only and only used when a verified endpoint exists.

Provider-flexible: uses Gemini, OpenAI, or xAI depending on which API key is
configured (override with ``FFL_AUTO_REPLY_AI_PROVIDER``).  Everything here is
best-effort: any error returns ``None`` so the caller sends no reply rather than
breaking webhook receipt.  The model is instructed never to invent prices,
commitments, or field facts and to defer to a human for anything requiring action.
"""

from __future__ import annotations

import os
from typing import Any, Dict, Optional

import httpx

from ffl.communications import persistence
from ffl.services.operating_profile import operating_profile_from_environment


MAX_REPLY_CHARS = 900
DEFAULT_MODELS = {"gemini": "gemini-2.5-flash", "openai": "gpt-4o-mini", "xai": "grok-4.5"}


def _selected_provider() -> Optional[str]:
    override = os.environ.get("FFL_AUTO_REPLY_AI_PROVIDER", "").strip().lower()
    if override in {"gemini", "openai", "xai"}:
        return override
    if os.environ.get("GEMINI_API_KEY"):
        return "gemini"
    if os.environ.get("OPENAI_API_KEY"):
        return "openai"
    if os.environ.get("XAI_API_KEY"):
        return "xai"
    return None


def ai_enabled() -> bool:
    if os.environ.get("FFL_AUTO_REPLY_AI_ENABLED", "").lower() in {"false", "0", "no"}:
        return False
    return _selected_provider() is not None


def contact_context(conn, provider_name: str, contact: str) -> Dict[str, Any]:
    """Safe, read-only per-contact context. Empty when the phone is unknown."""
    context: Dict[str, Any] = {"phone": contact, "known": False}
    try:
        endpoint = persistence.find_endpoint(conn, provider_name, contact)
        if not endpoint or not endpoint.get("person_id"):
            return context
        row = conn.execute(
            "SELECT name, role FROM people WHERE id = ?", (endpoint["person_id"],)
        ).fetchone()
        if row is not None:
            context.update({"known": True, "name": row["name"], "role": row["role"]})
    except Exception:
        return {"phone": contact, "known": False}
    return context


def _system_prompt(profile: Dict[str, Any], contact: Dict[str, Any]) -> str:
    name = profile.get("display_name") or "Fortune Rice"
    lines = [f"You are the WhatsApp assistant for {name}."]
    if profile.get("coverage_label"):
        lines.append(profile["coverage_label"] + ".")
    if profile.get("network_summary"):
        lines.append(profile["network_summary"] + ".")
    if profile.get("website_url"):
        lines.append(f"Website: {profile['website_url']}.")
    if contact.get("known"):
        lines.append(
            f"You are talking to {contact.get('name')} (role: {contact.get('role')}), "
            "a known contact in the operating record."
        )
    else:
        lines.append(
            "The sender is not yet a verified contact — do not assume their identity, "
            "and never disclose farmer, price, or operating record details to them."
        )
    lines.append(
        "Reply in the sender's language, briefly (WhatsApp style, 1-3 sentences). "
        "Be warm and helpful. Never invent prices, quantities, dates, or commitments. "
        "For anything that needs an action, a quote, a payment, or a field decision, "
        "say a Fortune team member will follow up rather than promising it yourself."
    )
    return " ".join(lines)


def _call_gemini(system: str, user: str, key: str, model: str, timeout: float) -> Optional[str]:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
    body = {
        "system_instruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": user}]}],
        "generationConfig": {"maxOutputTokens": 300, "temperature": 0.4},
    }
    response = httpx.post(url, json=body, timeout=timeout)
    if response.status_code != 200:
        return None
    return response.json()["candidates"][0]["content"]["parts"][0]["text"]


def _call_openai_compatible(base_url: str, system: str, user: str, key: str, model: str, timeout: float) -> Optional[str]:
    body = {
        "model": model,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "max_tokens": 300, "temperature": 0.4,
    }
    response = httpx.post(
        base_url, json=body,
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
        timeout=timeout,
    )
    if response.status_code != 200:
        return None
    return response.json()["choices"][0]["message"]["content"]


def generate_contextual_reply(
    *, inbound_text: str, profile: Dict[str, Any], contact: Dict[str, Any],
    provider: Optional[str] = None, model: Optional[str] = None, timeout: float = 15.0,
) -> Optional[str]:
    text = (inbound_text or "").strip()
    if not text:
        return None
    provider = provider or _selected_provider()
    if provider is None:
        return None
    model = model or os.environ.get("FFL_AUTO_REPLY_AI_MODEL") or DEFAULT_MODELS.get(provider)
    system = _system_prompt(profile, contact)
    try:
        if provider == "gemini":
            reply = _call_gemini(system, text, os.environ["GEMINI_API_KEY"], model, timeout)
        elif provider == "openai":
            reply = _call_openai_compatible(
                "https://api.openai.com/v1/chat/completions", system, text,
                os.environ["OPENAI_API_KEY"], model, timeout,
            )
        elif provider == "xai":
            reply = _call_openai_compatible(
                "https://api.x.ai/v1/chat/completions", system, text,
                os.environ["XAI_API_KEY"], model, timeout,
            )
        else:
            return None
    except Exception:
        return None
    if not isinstance(reply, str):
        return None
    reply = reply.strip()
    return reply[:MAX_REPLY_CHARS] if reply else None


def contextual_reply_for(conn, provider_name: str, contact: str, inbound_text: str) -> Optional[str]:
    """Full contextual reply path used by the webhook hook."""
    if not ai_enabled():
        return None
    try:
        profile = operating_profile_from_environment()
    except Exception:
        profile = {}
    context = contact_context(conn, provider_name, contact)
    return generate_contextual_reply(inbound_text=inbound_text, profile=profile, contact=context)
