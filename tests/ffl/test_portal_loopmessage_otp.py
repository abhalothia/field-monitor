import pytest

from ffl.communications.fake import FakeLoopMessageProvider
from ffl.communications.persistence import create_communications_schema
from ffl.persistence.database import DatabaseTarget
from ffl.portal_auth import LoopMessagePhoneOtpProvider, PortalOtpError


PHONE = "+16092975251"
PEPPER = "test-pepper-at-least-16-chars-long"


@pytest.fixture
def sqlite_target(tmp_path):
    return DatabaseTarget(dialect="sqlite", sqlite_path=str(tmp_path / "otp.db"))


@pytest.fixture
def provider(sqlite_target):
    from ffl.persistence.database import open_connection

    from ffl.persistence.schema import create_schema

    conn = open_connection(sqlite_target, check_same_thread=False)
    create_schema(conn)
    create_communications_schema(conn)
    conn.close()
    loop = FakeLoopMessageProvider()
    return LoopMessagePhoneOtpProvider(loop_provider=loop, database_target=sqlite_target, pepper=PEPPER, ttl_seconds=300)


def _sent_code(provider):
    text = provider._loop.sent[-1]["text"]
    import re

    return re.search(r"\b(\d{6})\b", text).group(1)


def test_request_sends_code_over_whatsapp_and_verifies(provider):
    provider.request_code(PHONE)
    assert len(provider._loop.sent) == 1
    assert provider._loop.sent[0]["contact"] == PHONE
    code = _sent_code(provider)
    verified = provider.verify_code(PHONE, code)
    assert verified.phone_e164 == PHONE
    assert verified.auth_subject.startswith("loopmessage-phone:")


def test_wrong_code_is_rejected_and_consumed_after_max_attempts(provider):
    provider.request_code(PHONE)
    for _ in range(5):
        with pytest.raises(PortalOtpError):
            provider.verify_code(PHONE, "000000")
    # correct code no longer works once attempts are exhausted
    with pytest.raises(PortalOtpError):
        provider.verify_code(PHONE, _sent_code(provider))


def test_code_is_single_use(provider):
    provider.request_code(PHONE)
    code = _sent_code(provider)
    provider.verify_code(PHONE, code)
    with pytest.raises(PortalOtpError):
        provider.verify_code(PHONE, code)


def test_expired_code_is_rejected(sqlite_target):
    from ffl.persistence.database import open_connection

    from ffl.persistence.schema import create_schema

    conn = open_connection(sqlite_target, check_same_thread=False)
    create_schema(conn)
    create_communications_schema(conn)
    conn.close()
    loop = FakeLoopMessageProvider()
    prov = LoopMessagePhoneOtpProvider(loop_provider=loop, database_target=sqlite_target, pepper=PEPPER, ttl_seconds=-1)
    prov.request_code(PHONE)
    with pytest.raises(PortalOtpError):
        prov.verify_code(PHONE, _sent_code(prov))


def test_from_environment_requires_channel_and_transport(monkeypatch, sqlite_target):
    loop = FakeLoopMessageProvider()
    monkeypatch.delenv("FFL_PORTAL_OTP_CHANNEL", raising=False)
    monkeypatch.setenv("FFL_MANAGER_SESSION_SECRET", PEPPER)
    assert LoopMessagePhoneOtpProvider.from_environment(loop_provider=loop, database_target=sqlite_target) is None
    monkeypatch.setenv("FFL_PORTAL_OTP_CHANNEL", "loopmessage")
    prov = LoopMessagePhoneOtpProvider.from_environment(loop_provider=loop, database_target=sqlite_target)
    assert prov is not None and prov.configured and prov.delivery_channel == "whatsapp"
