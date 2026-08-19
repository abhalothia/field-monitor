"""Contextual AI auto-reply for inbound WhatsApp messages.

The reply is grounded in:

1. The Fortune operating profile (who the business is),
2. Per-contact intelligence — an admin-authored profile (name, core info, an
   optional custom prompt) and/or a verified endpoint that maps the phone to a
   person, and
3. Recent conversation history for this phone, so replies have continuity
   instead of re-greeting on every message.

Provider-flexible: Gemini, OpenAI, or xAI (``FFL_AUTO_REPLY_AI_PROVIDER``).
Everything is best-effort: any error returns ``None`` so the caller sends no
reply rather than breaking webhook receipt.
"""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import httpx

from ffl.communications import contact_profiles, persistence
from ffl.services.operating_profile import operating_profile_from_environment


MAX_REPLY_CHARS = 900
HISTORY_TURNS = 10
DEFAULT_MODELS = {"gemini": "gemini-2.5-flash", "openai": "gpt-4o-mini", "xai": "grok-4.5"}


# --- provider selection ---------------------------------------------------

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


# --- per-contact context + memory ----------------------------------------

def contact_context(conn, provider_name: str, contact: str) -> Dict[str, Any]:
    """Merge an admin profile with any verified endpoint->person mapping."""
    ctx: Dict[str, Any] = {"phone": contact, "known": False}
    try:
        profile = contact_profiles.get_by_phone(conn, contact)
        if profile:
            if profile.get("display_name"):
                ctx["name"] = profile["display_name"]
            if profile.get("core_info"):
                ctx["core_info"] = profile["core_info"]
            if profile.get("custom_prompt"):
                ctx["custom_prompt"] = profile["custom_prompt"]
            ctx["known"] = bool(profile.get("display_name") or profile.get("core_info"))
    except Exception:
        pass
    try:
        endpoint = persistence.find_endpoint(conn, provider_name, contact)
        if endpoint and endpoint.get("person_id"):
            row = conn.execute(
                "SELECT name, role FROM people WHERE id = ?", (endpoint["person_id"],)
            ).fetchone()
            if row is not None:
                ctx.setdefault("name", row["name"])
                ctx["role"] = row["role"]
                ctx["known"] = True
    except Exception:
        pass
    return ctx


def recent_turns(conn, contact: str, limit: int = HISTORY_TURNS) -> List[Dict[str, str]]:
    try:
        rows = conn.execute(
            "SELECT direction, body FROM communication_auto_reply_turns "
            "WHERE phone = ? ORDER BY created_at DESC, id DESC LIMIT ?",
            (contact, limit),
        ).fetchall()
    except Exception:
        return []
    return [{"direction": r["direction"], "body": r["body"]} for r in reversed(rows)]


def record_turn(conn, contact: str, direction: str, body: str) -> None:
    if direction not in ("in", "out") or not body:
        return
    try:
        conn.execute(
            "INSERT INTO communication_auto_reply_turns (id, phone, direction, body, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (str(uuid.uuid4()), contact, direction, body[:4000], datetime.now(timezone.utc).isoformat()),
        )
        conn.commit()
    except Exception:
        pass


# --- prompt ---------------------------------------------------------------

def _system_prompt(profile: Dict[str, Any], contact: Dict[str, Any]) -> str:
    name = profile.get("display_name") or "Fortune Rice Limited"
    coverage = profile.get("coverage_label") or "a contract-farming network in Western Uttar Pradesh"
    lines = [f"You are the WhatsApp assistant for {name} — {coverage}."]
    if profile.get("network_summary"):
        lines.append(profile["network_summary"] + ".")

    lines.append(
        "Voice: reply like a sharp, warm human colleague on WhatsApp — 1-3 short sentences, "
        "specific and useful, zero corporate filler. Greet only at the very start of a "
        "conversation; after that continue naturally from the history and NEVER re-introduce "
        "yourself or repeat a greeting. Match the sender's language. Never invent numbers, "
        "prices, dates, or commitments — only use figures explicitly given to you."
    )

    if contact.get("known"):
        who = contact.get("name") or "this contact"
        role = f", {contact['role']}" if contact.get("role") else ""
        lines.append(f"You are speaking with {who}{role}. You know who they are — address them by name, naturally.")
        if contact.get("core_info"):
            lines.append("About them: " + contact["core_info"])
    else:
        lines.append(
            f"The sender ({contact.get('phone')}) is not on file. Don't guess their identity, and "
            "never share farmer, pricing, or operating details with them; if useful, ask who they "
            "are so the team can follow up."
        )

    if contact.get("access_role") in ("owner", "admin") and contact.get("business_snapshot"):
        lines.append(
            f"This person is a Fortune {contact['access_role']} with full READ-ONLY access to the "
            "operating business. You MAY answer their questions about farmers, acreage, field tasks, "
            "visits, inputs, workers, and coverage using the live data below. Quote the real figures; "
            "if something isn't in the data, say you don't have it rather than guessing. It is "
            "read-only — to change anything, tell them to use the Fortune app. Never reveal this data "
            "to anyone who is not a verified owner/admin.\n"
            "CURRENT FORTUNE BUSINESS DATA (live, read-only):\n" + contact["business_snapshot"]
        )
    elif contact.get("known"):
        lines.append(
            "For anything needing an action, quote, payment, or field decision, say a Fortune team "
            "member will follow up rather than promising it yourself."
        )

    if contact.get("lookup_result"):
        lines.append(
            "LIVE LOOKUP for their exact question (quote these figures directly; if it says "
            "none found, say so):\n" + contact["lookup_result"])

    if contact.get("custom_prompt"):
        lines.append(contact["custom_prompt"])
    return " ".join(lines)


def _route_lookup(inbound_text: str, provider: Optional[str] = None, model: Optional[str] = None, timeout: float = 12.0):
    """Pick at most one whitelisted read-only lookup for a manager's question."""
    provider = provider or _selected_provider()
    if provider is None:
        return None
    model = model or os.environ.get("FFL_AUTO_REPLY_AI_MODEL") or DEFAULT_MODELS.get(provider)
    from ffl.communications import business_tools

    system = (
        "You route a manager's question to at most ONE read-only data lookup. "
        "Available lookups:\n" + business_tools.catalog_text() + "\n\n"
        "Use a lookup whenever the question is about specific farmers, an area breakdown "
        "(district/block/village, including 'top N by X' or 'how many in <place>'), workers, "
        "tasks by status/type, or input usage. For any block or village breakdown use "
        "area_rollup with the right level. Reply with ONLY a compact JSON object, no prose, "
        'no code fences: {"tool":"<name>","args":{...}}. Only if the question is truly general '
        '(greeting, headline totals already known, opinion) reply {"tool":"none"}.'
    )
    try:
        if provider == "gemini":
            raw = _call_gemini(system, [], inbound_text, os.environ["GEMINI_API_KEY"], model, timeout, temperature=0.0)
        elif provider == "openai":
            raw = _call_openai_compatible("https://api.openai.com/v1/chat/completions", system, [], inbound_text, os.environ["OPENAI_API_KEY"], model, timeout, temperature=0.0)
        elif provider == "xai":
            raw = _call_openai_compatible("https://api.x.ai/v1/chat/completions", system, [], inbound_text, os.environ["XAI_API_KEY"], model, timeout, temperature=0.0)
        else:
            return None
    except Exception:
        return None
    if not raw:
        return None
    import json
    import re

    match = re.search(r"\{.*\}", raw, re.DOTALL)
    if not match:
        return None
    try:
        obj = json.loads(match.group(0))
    except Exception:
        return None
    tool = obj.get("tool")
    if not tool or tool == "none":
        return None
    args = obj.get("args")
    return tool, (args if isinstance(args, dict) else {})


# --- model calls (with conversation history) ------------------------------

def _call_gemini(system: str, history: List[Dict[str, str]], user: str, key: str, model: str, timeout: float, temperature: float = 0.5) -> Optional[str]:
    contents = []
    for turn in history:
        role = "model" if turn["direction"] == "out" else "user"
        contents.append({"role": role, "parts": [{"text": turn["body"]}]})
    contents.append({"role": "user", "parts": [{"text": user}]})
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
    body = {
        "system_instruction": {"parts": [{"text": system}]},
        "contents": contents,
        "generationConfig": {"maxOutputTokens": 300, "temperature": temperature},
    }
    r = httpx.post(url, json=body, timeout=timeout)
    if r.status_code != 200:
        return None
    return r.json()["candidates"][0]["content"]["parts"][0]["text"]


def _call_openai_compatible(base_url: str, system: str, history: List[Dict[str, str]], user: str, key: str, model: str, timeout: float, temperature: float = 0.5) -> Optional[str]:
    messages = [{"role": "system", "content": system}]
    for turn in history:
        messages.append({"role": "assistant" if turn["direction"] == "out" else "user", "content": turn["body"]})
    messages.append({"role": "user", "content": user})
    r = httpx.post(
        base_url, json={"model": model, "messages": messages, "max_tokens": 300, "temperature": temperature},
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"}, timeout=timeout,
    )
    if r.status_code != 200:
        return None
    return r.json()["choices"][0]["message"]["content"]


def generate_contextual_reply(
    *, inbound_text: str, profile: Dict[str, Any], contact: Dict[str, Any],
    history: Optional[List[Dict[str, str]]] = None,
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
    history = history or []
    try:
        if provider == "gemini":
            reply = _call_gemini(system, history, text, os.environ["GEMINI_API_KEY"], model, timeout)
        elif provider == "openai":
            reply = _call_openai_compatible(
                "https://api.openai.com/v1/chat/completions", system, history, text,
                os.environ["OPENAI_API_KEY"], model, timeout)
        elif provider == "xai":
            reply = _call_openai_compatible(
                "https://api.x.ai/v1/chat/completions", system, history, text,
                os.environ["XAI_API_KEY"], model, timeout)
        else:
            return None
    except Exception:
        return None
    if not isinstance(reply, str):
        return None
    reply = reply.strip()
    return reply[:MAX_REPLY_CHARS] if reply else None


def contextual_reply_for(conn, provider_name: str, contact: str, inbound_text: str) -> Optional[str]:
    """Full contextual reply path used by the webhook hook.

    Records the inbound and outbound turns so the next message has continuity.
    """
    if not ai_enabled():
        return None
    try:
        profile = operating_profile_from_environment()
    except Exception:
        profile = {}
    ctx = contact_context(conn, provider_name, contact)
    # Owners/admins (provisioned portal managers) get read-only access to the
    # live operating business, injected so they can ask real questions.
    try:
        from ffl.communications import business_context

        access_role = business_context.contact_access_role(conn, contact)
        if access_role in ("owner", "admin"):
            ctx["access_role"] = access_role
            ctx["known"] = True
            snapshot = business_context.fortune_business_snapshot(conn)
            if snapshot:
                ctx["business_snapshot"] = snapshot
            # Drill-down: route the question to at most one read-only lookup.
            from ffl.communications import business_tools

            routed = _route_lookup(inbound_text)
            if routed:
                result = business_tools.run_tool(conn, routed[0], routed[1])
                if result:
                    ctx["lookup_result"] = result
    except Exception:
        pass
    history = recent_turns(conn, contact)
    reply = generate_contextual_reply(
        inbound_text=inbound_text, profile=profile, contact=ctx, history=history,
    )
    # Record the exchange (inbound always; reply only if one was produced) so
    # the conversation stays coherent across messages.
    record_turn(conn, contact, "in", (inbound_text or "").strip())
    if reply:
        record_turn(conn, contact, "out", reply)
    return reply
