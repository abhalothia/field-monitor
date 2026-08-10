import json

from ffl.communications import persistence
from ffl.communications.commands import parse_admin_command
from ffl.communications.service import dispatch_admin_query_replies, process_pending_communications

from tests.ffl.test_communications import _setup


def _inbound(client, provider, *, contact: str, text: str, webhook_id: str) -> None:
    response = client.post(
        "/api/v1/communications/loopmessage/webhook",
        json={
            "event": "message_inbound", "contact": contact, "text": text,
            "message_type": "text", "message_id": "message-" + webhook_id,
            "webhook_id": webhook_id, "api_version": "1.0", "sender": "fake-whatsapp-sender",
        },
        headers={"Authorization": provider.webhook_authorization},
    )
    assert response.status_code == 200
    assert process_pending_communications(client.app.state.conn, provider, "test-receipt-key") == 1


def test_parser_accepts_natural_language_and_uses_prepared_operating_intents():
    assert parse_admin_command("summary").intent == "operating.summary.read"
    assert parse_admin_command("who needs a visit").intent == "visit.coverage.read"
    assert parse_admin_command("Does Fortune North have disease still?").intent == "farm.disease.read"
    assert parse_admin_command("Which fields are overdue for follow-up?").intent == "visit.coverage.read"
    assert parse_admin_command("How did the operation look last week?").intent == "operating.summary.read"
    # Write language is recognized as a question until the proposal executor
    # is added; it never turns into an unreviewed mutation.
    assert parse_admin_command("delete all farms").intent == "operating.summary.read"


def test_verified_admin_query_is_audited_without_raw_text_and_never_becomes_a_field_candidate(tmp_path):
    for client, conn, provider, seed, _work, _endpoint, _consent, _template in _setup(tmp_path):
        profile = persistence.create_communication_profile(
            conn, "legacy-prompt-portal", seed["manager_id"], "en-IN", "Asia/Kolkata",
        )
        admin_endpoint = persistence.verify_endpoint(
            conn, profile["id"], "loopmessage", "+15550000003", "reviewed admin invitation", seed["manager_id"],
        )

        _inbound(client, provider, contact="+15550000003", text="what needs attention", webhook_id="admin-summary")

        query = persistence.get_admin_query_for_event(
            conn,
            conn.execute(
                "SELECT id FROM communication_events WHERE provider_event_id = 'admin-summary'",
            ).fetchone()[0],
        )
        assert query is not None
        assert query["person_id"] == seed["manager_id"]
        assert query["endpoint_id"] == admin_endpoint["id"]
        assert query["intent"] == "operating.summary.read"
        assert query["input_fingerprint"] != "what needs attention"
        assert "what needs attention" not in json.dumps(query)
        assert "reported visits" in query["reply_text"]
        assert query["reply_status"] == "pending"
        assert dispatch_admin_query_replies(conn, provider) == {"accepted": 1, "failed": 0, "unknown": 0}
        query = persistence.get_admin_query_for_event(conn, query["event_id"])
        assert query["reply_status"] == "accepted"
        assert query["provider_message_id"] == "fake-message-1"
        assert provider.sent[0]["contact"] == "+15550000003"
        assert "reported visits" in provider.sent[0]["text"]
        assert conn.execute("SELECT count(*) FROM communication_candidates").fetchone()[0] == 0
        assert conn.execute(
            "SELECT status FROM communication_events WHERE provider_event_id = 'admin-summary'",
        ).fetchone()[0] == "processed"


def test_identical_question_from_field_worker_remains_review_only(tmp_path):
    for client, conn, provider, _seed, _work, _endpoint, _consent, _template in _setup(tmp_path):
        _inbound(client, provider, contact="+15550000001", text="summary", webhook_id="worker-summary")

        assert conn.execute("SELECT count(*) FROM communication_admin_queries").fetchone()[0] == 0
        review = conn.execute(
            """SELECT review.state, review.reason
               FROM communication_inbound_reviews review
               JOIN communication_events event ON event.id = review.event_id
               WHERE event.provider_event_id = 'worker-summary'""",
        ).fetchone()
        assert tuple(review) == ("context_review", "interaction_unresolved")


def test_ambiguous_admin_reply_is_not_retried(tmp_path):
    for client, conn, provider, seed, _work, _endpoint, _consent, _template in _setup(tmp_path):
        profile = persistence.create_communication_profile(
            conn, "legacy-prompt-portal", seed["manager_id"], "en-IN", "Asia/Kolkata",
        )
        persistence.verify_endpoint(
            conn, profile["id"], "loopmessage", "+15550000004", "reviewed admin invitation", seed["manager_id"],
        )
        _inbound(client, provider, contact="+15550000004", text="summary", webhook_id="admin-ambiguous")

        provider.ambiguous_after_accept = True
        assert dispatch_admin_query_replies(conn, provider) == {"accepted": 0, "failed": 0, "unknown": 1}
        assert dispatch_admin_query_replies(conn, provider) == {"accepted": 0, "failed": 0, "unknown": 0}
        assert len(provider.sent) == 1
        assert conn.execute(
            "SELECT reply_status FROM communication_admin_queries",
        ).fetchone()[0] == "unknown"
