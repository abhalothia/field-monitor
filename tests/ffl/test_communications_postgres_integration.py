"""Disposable PostgreSQL probes; skipped unless an isolated DSN is supplied."""

import os
import uuid

import pytest

from ffl.communications.database_preflight import (
    collect_preflight_evidence,
    validate_preflight_evidence,
)
from ffl.communications.persistence import record_event_with_receipt
from ffl.persistence.database import database_target, open_connection


_DISPOSABLE_URL = os.environ.get("FFL_TEST_POSTGRES_URL")
pytestmark = pytest.mark.skipif(
    not _DISPOSABLE_URL,
    reason="FFL_TEST_POSTGRES_URL is required for disposable PostgreSQL probes",
)


def _connection():
    return open_connection(database_target(database_url=_DISPOSABLE_URL))


def test_disposable_postgres_duplicate_webhook_is_one_event_not_an_aborted_transaction():
    conn = _connection()
    try:
        opaque_id = str(uuid.uuid4())
        arguments = (
            "loopmessage",
            opaque_id,
            opaque_id,
            "message_inbound",
            "+15550000001",
            None,
            {"message_type": "text"},
            "protected-receipt",
        )

        first, first_created = record_event_with_receipt(conn, *arguments)
        replay, replay_created = record_event_with_receipt(conn, *arguments)

        assert first_created is True
        assert replay_created is False
        assert replay["id"] == first["id"]
    finally:
        conn.close()


def test_disposable_postgres_worker_login_satisfies_exact_role_preflight():
    conn = _connection()
    try:
        assert validate_preflight_evidence(collect_preflight_evidence(conn)) is True
    finally:
        conn.close()
