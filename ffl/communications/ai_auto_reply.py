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
import re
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

    # Unknown sender: warm, public-facing, no operating data.
    if contact.get("public"):
        website = profile.get("website_url") or "fortunerice.in"
        lines.append(
            "This sender is NOT a known Fortune contact. Be warm and brief. You may share only "
            f"public information and point them to our website ({website}). Offer to pass their "
            "message to the Fortune team, and ask their name and what they need. NEVER share "
            "farmer, pricing, worker, or any operating data, and don't claim to recognise them."
        )
        if contact.get("custom_prompt"):
            lines.append(contact["custom_prompt"])
        return " ".join(lines)

    if contact.get("known"):
        who = contact.get("name") or "this contact"
        role = f", {contact['role']}" if contact.get("role") else ""
        lines.append(f"You are speaking with {who}{role}. You know who they are — address them by name, naturally.")
        if contact.get("core_info"):
            lines.append("About them: " + contact["core_info"])
        if contact.get("self_note"):
            lines.append(contact["self_note"] + " Do not share other people's records or company-wide totals with them.")
        if contact.get("scoped_record"):
            lines.append("THEIR OWN RECORD (the only data you may share with them):\n" + contact["scoped_record"])
        if contact.get("mandi_price"):
            lines.append("Today's local mandi price you may share if they ask about rate/price:\n" + contact["mandi_price"])
        if contact.get("field_ndvi"):
            lines.append("Their field's satellite crop vigor you may share if they ask about crop health/greenness:\n" + contact["field_ndvi"])
    else:
        lines.append(
            f"The sender ({contact.get('phone')}) is not on file. Don't guess their identity, and "
            "never share farmer, pricing, or operating details with them; if useful, ask who they "
            "are so the team can follow up."
        )

    if contact.get("access_role") in ("owner", "admin") and contact.get("business_snapshot"):
        lines.append(
            f"This person is a Fortune {contact['access_role']} with full access to the operating "
            "business. You MAY answer their questions about farmers, acreage, field tasks, visits, "
            "inputs, workers, and coverage using the live data below, and you can SAVE notes/facts "
            "for them when they ask you to remember or log something. Quote real figures; if "
            "something isn't in the data, say you don't have it rather than guessing. The TrackWick "
            "field data is read-only (structural changes go through the Fortune app), but notes you "
            "save are Fortune's own record. Never reveal this data to anyone who is not a verified "
            "owner/admin.\n"
            "CURRENT FORTUNE BUSINESS DATA (live):\n" + contact["business_snapshot"]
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


SPAM_URL = re.compile(r"https?://|www\.|\b\w+\.(?:com|net|xyz|top|ru|info|link)\b", re.I)
UNKNOWN_HOURLY_REPLY_CAP = 6


def _looks_like_spam(text: str) -> bool:
    t = (text or "").strip()
    if not t:
        return True
    if SPAM_URL.search(t):
        return True
    # Long shouty blasts or obvious junk.
    if len(t) > 1200:
        return True
    return False


def _replies_in_last_hour(conn, contact: str) -> int:
    try:
        from datetime import datetime, timedelta, timezone

        cutoff = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
        row = conn.execute(
            "SELECT count(*) AS n FROM communication_auto_reply_turns "
            "WHERE phone = ? AND direction = 'out' AND created_at >= ?",
            (contact, cutoff),
        ).fetchone()
        return int(row["n"]) if row else 0
    except Exception:
        return 0


def _privileged_inbound_enabled() -> bool:
    """Whether an inbound WhatsApp message may drive privileged reads/writes.

    OFF by default.  A webhook sender phone is NOT an OTP-verified identity — it
    is exactly the credential the phone-OTP login exists to require — so it must
    not, on its own, disclose cross-cutting business data (the owner snapshot /
    business-tool lookups) or write to the operating record (save_note /
    request_record_update).  The contextual reply still greets and answers with
    the sender's OWN scoped record.  An operator may re-enable this only once
    inbound identity is gated behind the same verified session as the portal.
    """
    return os.environ.get("FFL_INBOUND_ASSISTANT_PRIVILEGED_ENABLED", "").strip().lower() == "true"


def contextual_reply_for(conn, provider_name: str, contact: str, inbound_text: str) -> Optional[str]:
    """Full RBAC-aware reply path used by the webhook hook.

    Resolves the sender to a principal, shapes context + capabilities by role,
    applies spam/rate control, and records the exchange for continuity.
    """
    if not ai_enabled():
        return None
    text = (inbound_text or "").strip()

    # Spam: record the inbound for the audit trail but never reply.
    if _looks_like_spam(text):
        record_turn(conn, contact, "in", text)
        return None

    from ffl.communications import rbac

    principal = rbac.resolve_principal(conn, contact)

    # Rate-limit strangers so a stranger (or a loop) can't farm unlimited replies.
    if principal.role == "none" and _replies_in_last_hour(conn, contact) >= UNKNOWN_HOURLY_REPLY_CAP:
        record_turn(conn, contact, "in", text)
        return None

    try:
        profile = operating_profile_from_environment()
    except Exception:
        profile = {}
    ctx = contact_context(conn, provider_name, contact)
    ctx["role"] = principal.role

    try:
        from ffl.communications import business_context, business_tools

        if principal.role in ("owner", "admin"):
            ctx["known"] = True
            ctx["access_role"] = principal.role
            # Cross-cutting business data + writes are gated: a sender phone is
            # not an OTP-verified session, so it cannot pull the owner snapshot,
            # run business lookups, or save notes unless an operator opts in.
            if _privileged_inbound_enabled():
                snapshot = business_context.fortune_business_snapshot(conn)
                if snapshot:
                    ctx["business_snapshot"] = snapshot
                routed = _route_lookup(inbound_text)
                if routed:
                    tool, args = routed
                    if tool == "save_note" and principal.can_write:
                        saved = business_tools.save_note(
                            conn, author_phone=contact, author_role=principal.role,
                            note=str((args or {}).get("note") or text),
                        )
                        ctx["lookup_result"] = ("Saved this note: " + saved) if saved else "Could not save that note."
                    elif tool == "request_update":
                        ctx["lookup_result"] = "Owners don't need update requests — you can change records directly or save a note."
                    else:
                        result = business_tools.run_tool(conn, tool, args)
                        if result:
                            ctx["lookup_result"] = result
        elif principal.role in ("farmer", "field_worker"):
            ctx["known"] = True
            ctx["name"] = ctx.get("name") or principal.name
            if principal.role == "farmer":
                ctx["scoped_record"] = business_tools.farmer_self_summary(conn, principal.party_id) if principal.party_id else None
                ctx["self_note"] = "This is one of our registered farmers, speaking about THEIR own record only."
                # Their own district's mandi price — one clean line, no noise.
                try:
                    from ffl.communications import mandi

                    drow = conn.execute(
                        "SELECT district_name FROM trackwick_registrations "
                        "WHERE farmer_party_id = ? AND district_name IS NOT NULL LIMIT 1",
                        (principal.party_id,),
                    ).fetchone()
                    if drow and drow["district_name"]:
                        ctx["mandi_price"] = mandi.price_summary_for_district(conn, drow["district_name"])
                except Exception:
                    pass
                # Their own field's satellite crop vigor (cached weekly).
                try:
                    from ffl.communications import sentinel

                    ctx["field_ndvi"] = sentinel.field_ndvi_summary(conn, principal.party_id)
                except Exception:
                    pass
            else:
                scope = rbac.farmer_party_ids_in_scope(conn, principal)
                ctx["self_note"] = f"This is a field officer ({principal.name}); they may discuss only their {len(scope) if scope else 0} assigned farmers."
            # Scoped write: capture an update request for review. Any read intent
            # is ignored here so they can never pull another person's record.
            routed = _route_lookup(inbound_text)
            if _privileged_inbound_enabled() and routed and routed[0] == "request_update" and principal.can_write:
                saved = business_tools.request_record_update(
                    conn, requester_phone=contact, requester_role=principal.role,
                    subject=str((routed[1] or {}).get("subject") or text), target_hint=principal.name,
                )
                ctx["lookup_result"] = (
                    "Update request logged for the Fortune team to review: " + saved
                    if saved else "Could not log that request."
                )
        else:
            ctx["public"] = True
    except Exception:
        pass

    history = recent_turns(conn, contact)
    reply = generate_contextual_reply(
        inbound_text=inbound_text, profile=profile, contact=ctx, history=history,
    )
    record_turn(conn, contact, "in", text)
    if reply:
        record_turn(conn, contact, "out", reply)
    return reply
