from pathlib import Path

from fastapi.testclient import TestClient

from ffl.api.portal_routes import _WHATSAPP_START_PREFILL
from ffl.app import create_app
from ffl.portal import (
    activate_phone_identity,
    invite_phone_identity,
    normalise_phone_e164,
    portal_host_is_under_base,
    provision_fortune_portal,
)
from ffl.portal_auth import VerifiedPhone
from ffl.portal_auth import SupabasePhoneOtpProvider
from ffl.services.access import provision_initial_fortune_team


ROOT = Path(__file__).resolve().parents[2]
MIGRATION = ROOT / "db" / "postgres" / "0012_agro_customer_portals.sql"


class FakePhoneProvider:
    configured = True
    delivery_channel = "sms"

    def __init__(self):
        self.requested = []

    def request_code(self, phone_e164):
        self.requested.append(phone_e164)

    def verify_code(self, phone_e164, code):
        if code != "123456":
            raise RuntimeError("bad code")
        return VerifiedPhone(auth_subject="auth-user-daksh", phone_e164=phone_e164)


def _portal_app(tmp_path):
    provider = FakePhoneProvider()
    app = create_app(
        str(tmp_path / "portal.db"), portal_auth_provider=provider,
        portal_session_secret="portal-test-signing-secret", portal_session_max_age_seconds=600,
    )
    provision_initial_fortune_team(app.state.conn, observed_at="2026-08-04T12:00:00+00:00")
    portal = provision_fortune_portal(app.state.conn, observed_at="2026-08-04T12:00:00+00:00")
    return app, provider, portal


def _portal_app_on_primary_host(tmp_path, primary_host):
    provider = FakePhoneProvider()
    app = create_app(
        str(tmp_path / "portal.db"), portal_auth_provider=provider,
        portal_session_secret="portal-test-signing-secret", portal_session_max_age_seconds=600,
        portal_primary_hosts=[primary_host], portal_default_slug="fortune",
        # The launch shell MUST be active: it is exactly the gate that used to
        # 401 the phone-OTP endpoints on a primary host before they were exempted.
        launch_password="pilot-shell-secret",
    )
    provision_initial_fortune_team(app.state.conn, observed_at="2026-08-04T12:00:00+00:00")
    portal = provision_fortune_portal(app.state.conn, observed_at="2026-08-04T12:00:00+00:00")
    return app, provider, portal


def test_phone_sign_in_works_end_to_end_on_a_primary_manager_host(tmp_path):
    """The manager app's own host (not a customer subdomain) resolves the
    Fortune portal, so staff sign in by phone there and land as a manager."""

    primary_host = "app.agroceo.co"
    app, provider, portal = _portal_app_on_primary_host(tmp_path, primary_host)
    daksh = app.state.conn.execute("SELECT id FROM people WHERE name = ?", ("Daksh Bhatia",)).fetchone()
    invite_phone_identity(
        app.state.conn, portal_id=portal.id, person_id=daksh["id"], phone_e164="+919876543210",
        observed_at="2026-08-04T12:01:00+00:00",
    )
    app.state.conn.commit()

    with TestClient(app, base_url=f"https://{primary_host}") as client:
        # The launch shell is active: a protected operating path is 401'd before
        # sign-in, but the phone-OTP endpoints must still be reachable.
        gated_before_login = client.get("/api/v1/manager-session/status")
        bootstrap = client.get("/api/v1/portal/bootstrap")
        unknown = client.post("/api/v1/portal/auth/request-code", json={"phone": "+911111111111"})
        requested = client.post("/api/v1/portal/auth/request-code", json={"phone": "+919876543210"})
        verified = client.post(
            "/api/v1/portal/auth/verify-code", json={"phone": "+919876543210", "code": "123456"},
        )
        manager_session = client.get("/api/v1/manager-session/status")

    # The manager host is NOT a customer subdomain, yet the portal resolves.
    assert not portal_host_is_under_base(primary_host, "agroceo.com")
    # Launch shell genuinely gates protected paths on this host...
    assert gated_before_login.status_code == 401
    # ...but must NOT block the phone sign-in flow (the bug this guards against).
    assert bootstrap.status_code == 200 and bootstrap.json()["phone_sign_in"]["enabled"] is True
    # Enumeration stays impossible: unknown and known numbers look identical.
    assert unknown.json() == requested.json() == {"status": "code_requested"}
    assert provider.requested == ["+919876543210"]
    assert verified.json()["portal_role"] == "admin"
    assert verified.json()["next_path"] == "/manager"
    assert manager_session.json()["authenticated"] is True
    assert manager_session.json()["auth_method"] == "phone"


def test_customer_portal_schema_keeps_crm_contacts_out_of_identity_authority():
    sql = MIGRATION.read_text(encoding="utf-8")

    assert "CREATE TABLE IF NOT EXISTS agro_customer_portals" in sql
    assert "CREATE TABLE IF NOT EXISTS agro_portal_identities" in sql
    assert "CREATE TABLE IF NOT EXISTS agro_portal_memberships" in sql
    assert "portal_role IN ('owner', 'admin', 'field_worker', 'farmer')" in sql
    assert "TrackWick contact point is deliberately not an identity" in sql
    assert "REVOKE ALL ON TABLE agro_portal_identities FROM PUBLIC" in sql


def test_fortune_portal_provisions_hostname_and_staff_roles_but_no_logins(ffl_db):
    provision_initial_fortune_team(ffl_db, observed_at="2026-08-04T12:00:00+00:00")
    portal = provision_fortune_portal(ffl_db, observed_at="2026-08-04T12:00:00+00:00")
    rows = ffl_db.execute(
        """SELECT person.name, membership.portal_role, membership.membership_status
           FROM portal_memberships membership JOIN people person ON person.id = membership.person_id
           ORDER BY person.name"""
    ).fetchall()

    assert (portal.slug, portal.hostname, portal.display_name) == (
        "fortune", "fortune.agroceo.com", "Fortune Rice",
    )
    assert [dict(row) for row in rows] == [
        {"name": "Aakash Bhalothia", "portal_role": "owner", "membership_status": "identity_pending"},
        {"name": "Ajay Bhalothia", "portal_role": "owner", "membership_status": "identity_pending"},
        {"name": "Daksh Bhatia", "portal_role": "admin", "membership_status": "identity_pending"},
    ]


def test_phone_identity_requires_explicit_invitation_then_verified_otp(ffl_db):
    provision_initial_fortune_team(ffl_db, observed_at="2026-08-04T12:00:00+00:00")
    portal = provision_fortune_portal(ffl_db, observed_at="2026-08-04T12:00:00+00:00")
    daksh = ffl_db.execute("SELECT id FROM people WHERE name = ?", ("Daksh Bhatia",)).fetchone()

    identity_id = invite_phone_identity(
        ffl_db, portal_id=portal.id, person_id=daksh["id"], phone_e164="+919876543210",
        observed_at="2026-08-04T12:01:00+00:00",
    )
    principal = activate_phone_identity(
        ffl_db, portal_id=portal.id, phone_e164="+919876543210", auth_subject="auth-daksh",
        observed_at="2026-08-04T12:02:00+00:00",
    )
    identity = ffl_db.execute(
        "SELECT identity_status, auth_subject FROM portal_identities WHERE id = ?", (identity_id,)
    ).fetchone()
    access = ffl_db.execute(
        "SELECT identity_phone, identity_status FROM access_memberships WHERE person_id = ?", (daksh["id"],)
    ).fetchone()

    assert principal.person_name == "Daksh Bhatia"
    assert principal.portal_role == "admin"
    assert dict(identity) == {"identity_status": "active", "auth_subject": "auth-daksh"}
    assert dict(access) == {"identity_phone": "+919876543210", "identity_status": "active"}


def test_portal_phone_flow_is_generic_for_unknown_numbers_and_unlocks_only_an_active_admin(tmp_path):
    app, provider, portal = _portal_app(tmp_path)
    daksh = app.state.conn.execute("SELECT id FROM people WHERE name = ?", ("Daksh Bhatia",)).fetchone()
    invite_phone_identity(
        app.state.conn, portal_id=portal.id, person_id=daksh["id"], phone_e164="+919876543210",
        observed_at="2026-08-04T12:01:00+00:00",
    )

    with TestClient(app, base_url="https://fortune.agroceo.com") as client:
        portal_shell = client.get("/")
        portal_css = client.get("/assets/portal.css")
        portal_js = client.get("/assets/portal.js")
        bootstrap = client.get("/api/v1/portal/bootstrap")
        anonymous = client.get("/api/v1/portal/session")
        unknown = client.post("/api/v1/portal/auth/request-code", json={"phone": "+919999999999"})
        known = client.post("/api/v1/portal/auth/request-code", json={"phone": "+919876543210"})
        authenticated = client.post(
            "/api/v1/portal/auth/verify-code", json={"phone": "+919876543210", "code": "123456"},
        )
        session = client.get("/api/v1/portal/session")
        board = client.get("/api/v1/trackwick/board")
        communications_readiness = client.get("/api/v1/communications/readiness")
        manager_session = client.get("/api/v1/manager-session/status")
        logout = client.post("/api/v1/portal/auth/logout")
        signed_out = client.get("/api/v1/portal/session")

    assert portal_shell.status_code == 200 and "Talk to Fortune AgroCEO." in portal_shell.text
    assert portal_css.status_code == portal_js.status_code == 200
    assert bootstrap.json() == {
        "portal": {"slug": "fortune", "name": "Fortune Rice"},
        "phone_sign_in": {"enabled": True, "delivery_channel": "sms"},
        "phone_entry": {
            "default_country": "IN",
            "countries": [
                {"country": "IN", "name": "India", "dial_code": "+91", "example": "98765 43210"},
                {"country": "US", "name": "United States", "dial_code": "+1", "example": "609 297 5251"},
                {"country": "AE", "name": "United Arab Emirates", "dial_code": "+971", "example": "50 123 4567"},
                {"country": "GB", "name": "United Kingdom", "dial_code": "+44", "example": "7700 900123"},
                {"country": "SG", "name": "Singapore", "dial_code": "+65", "example": "8123 4567"},
                {"country": "AU", "name": "Australia", "dial_code": "+61", "example": "412 345 678"},
            ],
        },
        "language": {"default": "hi", "options": ["hi", "en"]},
        "whatsapp_start": {"enabled": False, "number": "", "prefill": dict(_WHATSAPP_START_PREFILL)},
    }
    assert anonymous.status_code == 401
    assert unknown.json() == known.json() == {"status": "code_requested"}
    assert provider.requested == ["+919876543210"]
    assert authenticated.json()["next_path"] == "/manager"
    assert session.json()["portal_role"] == "admin"
    assert board.status_code == 200
    assert communications_readiness.status_code == 200
    assert manager_session.json()["auth_method"] == "phone"
    assert logout.json() == {"status": "signed_out"}
    assert signed_out.status_code == 401


def test_phone_entry_uses_supported_edge_country_only_as_a_form_default(tmp_path):
    app, _provider, _portal = _portal_app(tmp_path)

    with TestClient(app, base_url="https://fortune.agroceo.com") as client:
        us = client.get("/api/v1/portal/bootstrap", headers={"x-vercel-ip-country": "US"})
        unsupported = client.get("/api/v1/portal/bootstrap", headers={"x-vercel-ip-country": "FR"})

    assert us.json()["phone_entry"]["default_country"] == "US"
    assert unsupported.json()["phone_entry"]["default_country"] == "IN"
    # India defaults the card to Hindi; a supported non-IN edge flips it to English.
    assert unsupported.json()["language"]["default"] == "hi"
    assert us.json()["language"]["default"] == "en"


def test_whatsapp_start_button_exposes_dialable_number_when_configured(tmp_path, monkeypatch):
    app, _provider, _portal = _portal_app(tmp_path)
    monkeypatch.setenv("FFL_LOOPMESSAGE_WHATSAPP_CONTACT_NUMBER", "+1 (917) 982-0675")

    with TestClient(app, base_url="https://fortune.agroceo.com") as client:
        start = client.get("/api/v1/portal/bootstrap").json()["whatsapp_start"]

    # Digits only, ready to drop straight into a wa.me link.
    assert start["enabled"] is True
    assert start["number"] == "19179820675"
    assert start["prefill"]["en"].startswith("Hi")
    assert "AgroCEO" in start["prefill"]["hi"]


def test_whatsapp_start_button_is_hidden_when_number_is_unset(tmp_path, monkeypatch):
    app, _provider, _portal = _portal_app(tmp_path)
    monkeypatch.delenv("FFL_LOOPMESSAGE_WHATSAPP_CONTACT_NUMBER", raising=False)

    with TestClient(app, base_url="https://fortune.agroceo.com") as client:
        start = client.get("/api/v1/portal/bootstrap").json()["whatsapp_start"]

    assert start == {"enabled": False, "number": "", "prefill": dict(_WHATSAPP_START_PREFILL)}


def test_phone_authenticated_field_worker_gets_only_the_personal_portal(tmp_path):
    app, provider, portal = _portal_app(tmp_path)
    app.state.conn.execute(
        "INSERT INTO people (id, name, role, created_at) VALUES (?, ?, ?, ?)",
        ("worker-person", "Test Field Worker", "field_operator", "2026-08-04T12:00:00+00:00"),
    )
    app.state.conn.execute(
        """INSERT INTO portal_memberships
           (id, portal_id, person_id, identity_id, portal_role, membership_status,
            invited_at, activated_at, created_at)
           VALUES (?, ?, ?, NULL, 'field_worker', 'identity_pending', NULL, NULL, ?)""",
        ("worker-membership", portal.id, "worker-person", "2026-08-04T12:00:00+00:00"),
    )
    app.state.conn.commit()
    invite_phone_identity(
        app.state.conn, portal_id=portal.id, person_id="worker-person", phone_e164="+15550100222",
        observed_at="2026-08-04T12:01:00+00:00",
    )

    with TestClient(app, base_url="https://fortune.agroceo.com") as client:
        requested = client.post("/api/v1/portal/auth/request-code", json={"phone": "+15550100222"})
        authenticated = client.post(
            "/api/v1/portal/auth/verify-code", json={"phone": "+15550100222", "code": "123456"},
        )
        session = client.get("/api/v1/portal/session")
        own = client.get("/api/v1/portal/my/overview")
        company_board = client.get("/api/v1/portfolio")
        communications_readiness = client.get("/api/v1/communications/readiness")

    assert requested.json() == {"status": "code_requested"}
    assert provider.requested == ["+15550100222"]
    assert authenticated.json()["next_path"] == "/portal"
    assert session.json()["portal_role"] == "field_worker"
    assert own.json() == {
        "person": {"name": "Test Field Worker", "role": "field_worker"},
        "work": [], "requests": [],
    }
    assert company_board.status_code == 401
    assert communications_readiness.status_code == 401


def test_phone_and_hostname_input_are_strict():
    assert normalise_phone_e164(" +91 98765 43210 ") == "+919876543210"
    assert portal_host_is_under_base("fortune.agroceo.com", "agroceo.com") is True
    assert portal_host_is_under_base("north.fortune.agroceo.com", "agroceo.com") is False
    assert portal_host_is_under_base("fortune.evil.example", "agroceo.com") is False


def test_supabase_phone_provider_uses_the_selected_delivery_channel(monkeypatch):
    calls = []

    class Response:
        status_code = 200

        def json(self):
            return {"user": {"id": "auth-user-1", "phone": "+919876543210"}}

    def fake_post(url, **kwargs):
        calls.append((url, kwargs))
        return Response()

    monkeypatch.setattr("ffl.portal_auth.httpx.post", fake_post)
    provider = SupabasePhoneOtpProvider(
        base_url="https://project.supabase.co", publishable_key="sb_publishable_test", delivery_channel="whatsapp",
    )

    provider.request_code("+919876543210")
    verified = provider.verify_code("+919876543210", "123456")

    assert calls[0][0].endswith("/auth/v1/otp")
    assert calls[0][1]["json"] == {
        "phone": "+919876543210", "create_user": True, "options": {"channel": "whatsapp"},
    }
    assert calls[1][0].endswith("/auth/v1/verify")
    assert calls[1][1]["json"] == {"phone": "+919876543210", "token": "123456", "type": "whatsapp"}
    assert verified == VerifiedPhone(auth_subject="auth-user-1", phone_e164="+919876543210")
