"""Private, schedulable communications maintenance worker.

This module is deliberately a local command, not an HTTP route.  It consumes
sealed receipts, retains authenticated provider media as FFL evidence, and
reconciles ambiguous outbound sends without issuing a resend.
"""

import argparse
from datetime import datetime, timezone
import json
import os
import sys
from typing import Any, Callable, Dict, Optional
from urllib.parse import urlparse

import httpx

from ffl.communications.loopmessage import LoopMessageProvider
from ffl.communications.service import (
    dispatch_admin_query_replies,
    dispatch_interpretation_confirmations,
    process_pending_communication_media,
    process_pending_interpretations,
    process_pending_communications,
    reconcile_outbound_messages,
    refresh_provider_health,
)
from ffl.communications.outbox import dispatch_due_workflows
from ffl.communications.campaigns import (
    process_due_workflow_steps,
    schedule_due_weekly_workflows,
)
from ffl.config import FFL_DATABASE_PATH
from ffl.communications import persistence
from ffl.communications.gemini_communication_interpreter import GeminiCommunicationInterpreter
from ffl.persistence.database import database_target, open_connection
from ffl.persistence.schema import create_schema


AlertSender = Callable[[Dict[str, Any]], None]


def run_once(
    conn,
    provider,
    receipt_key: str,
    alert_sender: Optional[AlertSender] = None,
    now: Optional[datetime] = None,
    interpreter: Optional[Any] = None,
) -> Dict[str, int]:
    if not receipt_key:
        raise ValueError("FFL_COMMUNICATION_RECEIPT_KEY is required for the communications worker")
    context_token_key = os.environ.get("FFL_COMMUNICATION_CONTEXT_TOKEN_KEY")
    if not isinstance(context_token_key, str) or len(context_token_key.encode("utf-8")) < 32:
        raise ValueError("FFL_COMMUNICATION_CONTEXT_TOKEN_KEY is required with at least 32 bytes")
    # Receipt processing invokes the exact-interaction inbound router before
    # any allocation candidate can exist; the worker handles only the sealed
    # receipt and its redacted routing outcome.
    instant = now or datetime.now(timezone.utc)
    provider_health_refreshed = refresh_provider_health(conn, provider)
    receipts = process_pending_communications(conn, provider, receipt_key)
    admin_query_replies = dispatch_admin_query_replies(conn, provider)
    media = process_pending_communication_media(conn, provider, receipt_key)
    interpretation = process_pending_interpretations(
        conn, provider, receipt_key,
        GeminiCommunicationInterpreter() if interpreter is None else interpreter,
    )
    confirmations = dispatch_interpretation_confirmations(conn, provider)
    # The older daily helper remains available for focused review-flow tests,
    # but production automation is code-agent owned. V1 schedules only the
    # group-scoped weekly reflection agent below; no portal-wide daily bypass.
    daily_reflections = ()
    scheduled = schedule_due_weekly_workflows(conn, instant)
    dispatches = dispatch_due_workflows(conn, provider, instant)
    steps = process_due_workflow_steps(conn, provider, instant)
    reconciled = reconcile_outbound_messages(conn, provider)
    health = persistence.health(conn)
    result = {
        "receipts_processed": receipts,
        "admin_query_replies_sent": admin_query_replies["accepted"],
        "admin_query_replies_failed": admin_query_replies["failed"],
        "admin_query_replies_unknown": admin_query_replies["unknown"],
        "media_retained": media["retained"],
        "media_retryable": media["retryable"],
        "media_failed": media["failed"],
        "interpretations_drafted": interpretation["drafted"],
        "interpretations_review_required": interpretation["review_required"],
        "interpretations_waiting_for_evidence": interpretation["waiting_for_evidence"],
        "interpretation_confirmations_sent": confirmations["accepted"],
        "interpretation_confirmations_failed": confirmations["failed"],
        "interpretation_confirmations_unknown": confirmations["unknown"],
        "provider_health_refreshed": int(provider_health_refreshed),
        "workflows_scheduled": len(scheduled),
        "daily_reflections_scheduled": len(daily_reflections),
        "workflows_dispatched": sum(1 for dispatch in dispatches if dispatch.status == "dispatched"),
        "workflows_suppressed": sum(1 for dispatch in dispatches if dispatch.status == "suppressed"),
        "workflow_reminders_dispatched": sum(
            1 for step in steps if step.kind == "reminder" and step.status == "dispatched"
        ),
        "workflow_reminders_suppressed": sum(
            1 for step in steps if step.kind == "reminder" and step.status == "suppressed"
        ),
        "workflow_escalations_opened": sum(
            1 for step in steps if step.kind == "escalation" and step.status == "open"
        ),
        "outbounds_reconciled": reconciled,
        "unknown_delivery_count": health["unknown_delivery_count"],
        "retryable_receipt_count": health["retryable_receipt_count"],
        "failed_media_count": health["failed_media_count"],
        "identity_review_count": health["identity_review_count"],
        "context_review_count": health["context_review_count"],
    }
    if _needs_alert(result) and alert_sender is not None:
        # Intentionally no contact, message, URL, or error text is emitted.
        alert_sender({"service": "ffl-communications-worker", "state": "attention", **result})
    return result


def _needs_alert(result: Dict[str, int]) -> bool:
    return any(result[key] > 0 for key in ("unknown_delivery_count", "retryable_receipt_count", "failed_media_count"))


def _configured_alert_sender() -> Optional[AlertSender]:
    url = os.environ.get("FFL_COMMUNICATION_ALERT_WEBHOOK_URL")
    if not url:
        return None
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("FFL_COMMUNICATION_ALERT_WEBHOOK_URL must be an HTTPS URL without credentials")
    authorization = os.environ.get("FFL_COMMUNICATION_ALERT_AUTHORIZATION")

    def send(payload: Dict[str, Any]) -> None:
        headers = {"Authorization": authorization} if authorization else None
        response = httpx.post(url, json=payload, headers=headers, timeout=10.0)
        response.raise_for_status()

    return send


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Run one private FFL communications maintenance cycle")
    parser.add_argument("--once", action="store_true", help="Run one bounded cycle (the only supported mode)")
    parser.parse_args(argv)
    # Use the same explicit target resolver as the API; production PostgreSQL
    # already carries the reviewed schema, while SQLite needs its local setup.
    target = database_target(sqlite_path=os.environ.get("FFL_DATABASE_PATH", FFL_DATABASE_PATH))
    conn = open_connection(target)
    try:
        if target.dialect == "sqlite":
            create_schema(conn)
            persistence.create_communications_schema(conn)
        result = run_once(
            conn,
            LoopMessageProvider.from_environment(),
            os.environ.get("FFL_COMMUNICATION_RECEIPT_KEY", ""),
            _configured_alert_sender(),
        )
    except Exception:
        # Avoid putting any protected provider material into systemd/journal logs.
        print("ffl communications worker failed", file=sys.stderr)
        return 1
    finally:
        conn.close()
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
