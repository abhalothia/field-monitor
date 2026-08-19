from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ffl.app import create_app
from ffl.communications import auto_reply
from ffl.communications.fake import FakeLoopMessageProvider
from ffl.persistence import repository


MANAGER_TOKEN = "test-manager-token"


@pytest.fixture
def client(tmp_path: Path):
    provider = FakeLoopMessageProvider()
    app = create_app(
        str(tmp_path / "auto_reply.db"),
        communication_provider=provider,
        manager_api_token=MANAGER_TOKEN,
        communication_receipt_key="test-receipt-key",
    )
    with TestClient(app, headers={"X-FFL-Manager-Token": MANAGER_TOKEN}) as test_client:
        manager = repository.create_person(app.state.conn, "Rules Admin", "farm_manager")
        app.state.manager_person_id = manager.id
        app.state.conn.commit()
        test_client.provider = provider  # type: ignore[attr-defined]
        yield test_client


def _inbound(client, *, text, event_id="evt-1", message_id="msg-1", contact="+15550000001"):
    return client.post(
        "/api/v1/communications/loopmessage/webhook",
        json={
            "event": "message_inbound", "contact": contact, "text": text,
            "message_id": message_id, "webhook_id": event_id, "sender": "fake-whatsapp-sender",
        },
        headers={"Authorization": client.provider.webhook_authorization},
    )


# --- rule matching (pure) -------------------------------------------------

def test_match_reply_respects_type_order_and_enabled(ffl_db):
    from ffl.communications.persistence import create_communications_schema

    create_communications_schema(ffl_db)
    auto_reply.create_rule(ffl_db, match_type="exact", pattern="hi", reply_text="Exact hi")
    auto_reply.create_rule(ffl_db, match_type="starts_with", pattern="order", reply_text="About your order")
    auto_reply.create_rule(ffl_db, match_type="contains", pattern="price", reply_text="Pricing info")
    catch_all = auto_reply.create_rule(ffl_db, match_type="any", pattern=None, reply_text="Default reply")

    assert auto_reply.match_reply(ffl_db, "HI") == "Exact hi"
    assert auto_reply.match_reply(ffl_db, "Order #42 status?") == "About your order"
    assert auto_reply.match_reply(ffl_db, "what is the price today") == "Pricing info"
    # No specific rule matches -> the catch-all wins.
    assert auto_reply.match_reply(ffl_db, "something unrelated") == "Default reply"

    auto_reply.update_rule(ffl_db, catch_all["id"], is_enabled=False)
    assert auto_reply.match_reply(ffl_db, "something unrelated") is None


def test_rule_validation_rejects_bad_shapes(ffl_db):
    from ffl.communications.persistence import create_communications_schema

    create_communications_schema(ffl_db)
    with pytest.raises(ValueError):
        auto_reply.create_rule(ffl_db, match_type="contains", pattern="", reply_text="x")
    with pytest.raises(ValueError):
        auto_reply.create_rule(ffl_db, match_type="any", pattern="oops", reply_text="x")
    with pytest.raises(ValueError):
        auto_reply.create_rule(ffl_db, match_type="unknown", pattern="a", reply_text="x")
    with pytest.raises(ValueError):
        auto_reply.create_rule(ffl_db, match_type="exact", pattern="a", reply_text="   ")


# --- inbound webhook -> auto reply ---------------------------------------

def test_inbound_message_triggers_single_auto_reply(client):
    created = client.post(
        "/api/v1/communications/auto-reply/rules",
        json={"match_type": "any", "reply_text": "Thanks — Fortune received your message."},
    )
    assert created.status_code == 201

    response = _inbound(client, text="Hello fortune")
    assert response.status_code == 200
    assert response.json()["auto_replied"] is True

    sent = client.provider.sent
    assert len(sent) == 1
    assert sent[0]["contact"] == "+15550000001"
    assert sent[0]["text"] == "Thanks — Fortune received your message."


def test_inbound_without_matching_rule_sends_nothing(client):
    client.post(
        "/api/v1/communications/auto-reply/rules",
        json={"match_type": "exact", "pattern": "STOP", "reply_text": "You are opted out."},
    )
    response = _inbound(client, text="just chatting")
    assert response.status_code == 200
    assert response.json()["auto_replied"] is False
    assert client.provider.sent == []


def test_duplicate_webhook_does_not_double_reply(client):
    client.post(
        "/api/v1/communications/auto-reply/rules",
        json={"match_type": "any", "reply_text": "Got it."},
    )
    first = _inbound(client, text="hi", event_id="dup", message_id="dup-msg")
    second = _inbound(client, text="hi", event_id="dup", message_id="dup-msg")
    assert first.json()["auto_replied"] is True
    assert second.json()["auto_replied"] is False
    assert len(client.provider.sent) == 1


def test_transport_disabled_never_sends(ffl_db):
    from ffl.communications.persistence import create_communications_schema

    create_communications_schema(ffl_db)
    auto_reply.create_rule(ffl_db, match_type="any", pattern=None, reply_text="hi")
    disabled = FakeLoopMessageProvider(whatsapp_capability_enabled=False)
    payload = {"event": "message_inbound", "contact": "+15550000001", "text": "hello",
               "message_id": "m", "webhook_id": "w", "sender": "fake-whatsapp-sender"}
    assert auto_reply.maybe_auto_reply(ffl_db, disabled, payload, created=True) is None
    assert disabled.sent == []


# --- CRUD API -------------------------------------------------------------

def test_rule_crud_roundtrip(client):
    created = client.post(
        "/api/v1/communications/auto-reply/rules",
        json={"match_type": "contains", "pattern": "hours", "reply_text": "We are open 9-5."},
    )
    assert created.status_code == 201
    rule = created.json()
    assert rule["match_type"] == "contains"
    assert rule["is_enabled"] is True

    listed = client.get("/api/v1/communications/auto-reply/rules")
    assert listed.status_code == 200
    assert [r["id"] for r in listed.json()["rules"]] == [rule["id"]]

    patched = client.patch(
        "/api/v1/communications/auto-reply/rules/" + rule["id"],
        json={"reply_text": "We are open 8-6.", "is_enabled": False},
    )
    assert patched.status_code == 200
    assert patched.json()["reply_text"] == "We are open 8-6."
    assert patched.json()["is_enabled"] is False

    deleted = client.delete("/api/v1/communications/auto-reply/rules/" + rule["id"])
    assert deleted.status_code == 204
    assert client.get("/api/v1/communications/auto-reply/rules").json()["rules"] == []


def test_create_rule_rejects_invalid_payload(client):
    response = client.post(
        "/api/v1/communications/auto-reply/rules",
        json={"match_type": "contains", "reply_text": "x"},  # missing pattern
    )
    assert response.status_code == 422


def test_unknown_rule_returns_404(client):
    assert client.patch(
        "/api/v1/communications/auto-reply/rules/does-not-exist", json={"reply_text": "x"}
    ).status_code == 404
    assert client.delete(
        "/api/v1/communications/auto-reply/rules/does-not-exist"
    ).status_code == 404


def test_rules_require_manager_auth(client):
    unauth = client.get(
        "/api/v1/communications/auto-reply/rules", headers={"X-FFL-Manager-Token": "wrong"}
    )
    assert unauth.status_code == 403


# --- contextual AI layer --------------------------------------------------

def test_ai_provider_selection_and_gate(monkeypatch):
    from ffl.communications import ai_auto_reply as ai

    for var in ("FFL_AUTO_REPLY_AI_PROVIDER", "GEMINI_API_KEY", "OPENAI_API_KEY", "XAI_API_KEY", "FFL_AUTO_REPLY_AI_ENABLED"):
        monkeypatch.delenv(var, raising=False)
    assert ai.ai_enabled() is False
    monkeypatch.setenv("OPENAI_API_KEY", "x")
    assert ai._selected_provider() == "openai"
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    assert ai._selected_provider() == "gemini"  # gemini preferred
    monkeypatch.setenv("FFL_AUTO_REPLY_AI_PROVIDER", "xai")
    monkeypatch.setenv("XAI_API_KEY", "x")
    assert ai._selected_provider() == "xai"  # explicit override wins
    monkeypatch.setenv("FFL_AUTO_REPLY_AI_ENABLED", "false")
    assert ai.ai_enabled() is False


def test_ai_system_prompt_grounds_on_profile_and_contact():
    from ffl.communications import ai_auto_reply as ai

    profile = {"display_name": "Fortune Rice Limited", "coverage_label": "Contract farming in Western UP"}
    known = ai._system_prompt(profile, {"phone": "+1", "known": True, "name": "Asha", "role": "field_operator"})
    assert "Fortune Rice Limited" in known and "Asha" in known
    unknown = ai._system_prompt(profile, {"phone": "+1", "known": False})
    assert "not on file" in unknown


def test_ai_reply_generation_parses_gemini(monkeypatch):
    from ffl.communications import ai_auto_reply as ai

    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.delenv("FFL_AUTO_REPLY_AI_PROVIDER", raising=False)

    class FakeResponse:
        status_code = 200

        def json(self):
            return {"candidates": [{"content": {"parts": [{"text": "Hi from Fortune!"}]}}]}

    monkeypatch.setattr(ai.httpx, "post", lambda *a, **k: FakeResponse())
    reply = ai.generate_contextual_reply(
        inbound_text="hello", profile={"display_name": "Fortune"}, contact={"phone": "+1", "known": False},
    )
    assert reply == "Hi from Fortune!"


def test_ai_reply_returns_none_on_http_error(monkeypatch):
    from ffl.communications import ai_auto_reply as ai

    monkeypatch.setenv("GEMINI_API_KEY", "test-key")

    class FakeResponse:
        status_code = 429

        def json(self):
            return {}

    monkeypatch.setattr(ai.httpx, "post", lambda *a, **k: FakeResponse())
    assert ai.generate_contextual_reply(
        inbound_text="hello", profile={}, contact={"phone": "+1", "known": False},
    ) is None


# --- per-contact profiles + conversation memory ---------------------------

def _schema(conn):
    from ffl.communications.persistence import create_communications_schema

    create_communications_schema(conn)


def test_contact_profile_upsert_and_context(ffl_db):
    from ffl.communications import ai_auto_reply as ai, contact_profiles

    _schema(ffl_db)
    contact_profiles.upsert(
        ffl_db, phone="+16092975251", display_name="Daksh Bhatia",
        core_info="Operations lead, procurement in Western UP.",
        custom_prompt="Greet by first name.",
    )
    # unknown number -> generic
    unknown = ai.contact_context(ffl_db, "loopmessage", "+15550009999")
    assert unknown["known"] is False
    # known number -> merged profile
    ctx = ai.contact_context(ffl_db, "loopmessage", "+16092975251")
    assert ctx["known"] is True and ctx["name"] == "Daksh Bhatia"
    assert "procurement" in ctx["core_info"] and ctx["custom_prompt"] == "Greet by first name."
    prompt = ai._system_prompt({"display_name": "Fortune"}, ctx)
    assert "Daksh Bhatia" in prompt and "procurement" in prompt and "Greet by first name." in prompt


def test_contact_profile_upsert_is_idempotent_by_phone(ffl_db):
    from ffl.communications import contact_profiles

    _schema(ffl_db)
    a = contact_profiles.upsert(ffl_db, phone="+16092975251", display_name="D")
    b = contact_profiles.upsert(ffl_db, phone="+16092975251", display_name="Daksh", core_info="lead")
    assert a["id"] == b["id"] and b["display_name"] == "Daksh"
    assert len(contact_profiles.list_profiles(ffl_db)) == 1


def test_contact_profile_rejects_bad_phone(ffl_db):
    from ffl.communications import contact_profiles

    _schema(ffl_db)
    with pytest.raises(ValueError):
        contact_profiles.upsert(ffl_db, phone="not-a-phone", display_name="x")


def test_conversation_memory_records_and_orders(ffl_db):
    from ffl.communications import ai_auto_reply as ai

    _schema(ffl_db)
    ai.record_turn(ffl_db, "+16092975251", "in", "hi")
    ai.record_turn(ffl_db, "+16092975251", "out", "Hello Daksh!")
    ai.record_turn(ffl_db, "+16092975251", "in", "what do you buy")
    turns = ai.recent_turns(ffl_db, "+16092975251")
    assert [t["direction"] for t in turns] == ["in", "out", "in"]
    assert turns[-1]["body"] == "what do you buy"


def test_history_is_passed_to_model(monkeypatch, ffl_db):
    from ffl.communications import ai_auto_reply as ai

    _schema(ffl_db)
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    monkeypatch.delenv("FFL_AUTO_REPLY_AI_PROVIDER", raising=False)
    captured = {}

    class FakeResponse:
        status_code = 200

        def json(self):
            return {"candidates": [{"content": {"parts": [{"text": "ok"}]}}]}

    def fake_post(url, json=None, **k):
        captured["contents"] = json.get("contents")
        return FakeResponse()

    monkeypatch.setattr(ai.httpx, "post", fake_post)
    ai.generate_contextual_reply(
        inbound_text="again", profile={}, contact={"phone": "+1", "known": False},
        history=[{"direction": "in", "body": "hi"}, {"direction": "out", "body": "hey"}],
    )
    roles = [c["role"] for c in captured["contents"]]
    assert roles == ["user", "model", "user"]  # history + new message


def test_business_access_is_gated_to_owner_admin(ffl_db):
    from ffl.communications import ai_auto_reply as ai, business_context

    _schema(ffl_db)
    # An unknown phone has no business access.
    assert business_context.contact_access_role(ffl_db, "+14155550123") is None
    # The system prompt only carries operating data when access_role is set.
    admin_ctx = {"phone": "+1", "known": True, "name": "Daksh", "access_role": "admin",
                 "business_snapshot": "- Registered farmers: 1,273"}
    admin_prompt = ai._system_prompt({"display_name": "Fortune"}, admin_ctx)
    assert "full access" in admin_prompt and "1,273" in admin_prompt
    plain_ctx = {"phone": "+1", "known": False}
    plain_prompt = ai._system_prompt({"display_name": "Fortune"}, plain_ctx)
    assert "1,273" not in plain_prompt and "not on file" in plain_prompt


def test_inbound_privileged_reads_and_writes_are_off_by_default(ffl_db, monkeypatch):
    """A webhook sender phone is not an OTP-verified identity, so by default it
    must not pull cross-cutting business data or write to the operating record —
    even when it resolves to an owner principal. An operator can opt back in."""

    from ffl.communications import ai_auto_reply as ai, business_context, business_tools, rbac

    # Isolate the gate: stub the surrounding I/O so only the branch is exercised.
    monkeypatch.setattr(ai, "ai_enabled", lambda: True)
    monkeypatch.setattr(ai, "_looks_like_spam", lambda text: False)
    monkeypatch.setattr(ai, "contact_context", lambda conn, provider, contact: {"phone": contact})
    monkeypatch.setattr(ai, "recent_turns", lambda conn, contact: [])
    monkeypatch.setattr(ai, "record_turn", lambda *a, **k: None)
    monkeypatch.setattr(ai, "_route_lookup", lambda text: ("save_note", {"note": "hi"}))
    monkeypatch.setattr(rbac, "resolve_principal", lambda conn, contact: rbac.Principal(
        role="owner", phone=contact, can_write=True, scope="all", name="Daksh"))
    monkeypatch.setattr(business_context, "fortune_business_snapshot", lambda conn: "SECRET-SNAPSHOT-1273")
    saved = []
    monkeypatch.setattr(business_tools, "save_note", lambda conn, **kw: saved.append(kw) or "note-1")
    captured = {}
    monkeypatch.setattr(ai, "generate_contextual_reply", lambda **kw: captured.update(kw) or "ok")

    # Default (no env): no write, no business_snapshot disclosed to the model.
    monkeypatch.delenv("FFL_INBOUND_ASSISTANT_PRIVILEGED_ENABLED", raising=False)
    reply = ai.contextual_reply_for(ffl_db, "loopmessage", "+19998887777", "save note: hi")
    assert reply == "ok"
    assert saved == []
    assert "business_snapshot" not in captured["contact"]
    assert "lookup_result" not in captured["contact"]

    # Operator opt-in restores the privileged behavior.
    monkeypatch.setenv("FFL_INBOUND_ASSISTANT_PRIVILEGED_ENABLED", "true")
    saved.clear(); captured.clear()
    ai.contextual_reply_for(ffl_db, "loopmessage", "+19998887777", "save note: hi")
    assert len(saved) == 1
    assert captured["contact"].get("business_snapshot") == "SECRET-SNAPSHOT-1273"


def test_business_tools_registry_is_safe(ffl_db):
    from ffl.communications import business_tools

    _schema(ffl_db)
    assert business_tools.catalog_text()  # non-empty catalog
    # unknown tool never raises, returns None
    assert business_tools.run_tool(ffl_db, "does_not_exist", {}) is None
    # a real tool with missing/empty args degrades gracefully, never raises
    assert isinstance(business_tools.farmer_lookup(ffl_db, {}), str)
    # every registered tool runs without raising even on an empty schema
    for name, spec in business_tools.TOOLS.items():
        out = business_tools.run_tool(ffl_db, name, {})
        assert out is None or isinstance(out, str)


def test_contact_profile_api_roundtrip(client):
    created = client.put(
        "/api/v1/communications/contact-profiles",
        json={"phone": "+16092975251", "display_name": "Daksh", "core_info": "ops lead"},
    )
    assert created.status_code == 200
    profile = created.json()
    assert profile["display_name"] == "Daksh"
    listed = client.get("/api/v1/communications/contact-profiles").json()["profiles"]
    assert len(listed) == 1
    assert client.delete("/api/v1/communications/contact-profiles/" + profile["id"]).status_code == 204
