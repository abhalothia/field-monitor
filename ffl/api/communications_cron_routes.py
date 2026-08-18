"""Authenticated Vercel scheduler entrypoint for one bounded worker cycle."""

import hmac
import os

from fastapi import APIRouter, HTTPException, Request, status

from ffl.communications.runtime import communication_connection
from ffl.communications.worker import configured_alert_sender, run_once


router = APIRouter(prefix="/api/v1/communications")


@router.api_route("/cron", methods=["GET", "POST"])
def run_communications_cycle(request: Request) -> dict:
    """Run the idempotent communications worker from Vercel Cron only."""

    expected = os.environ.get("CRON_SECRET")
    presented = request.headers.get("authorization", "")
    if not expected or not hmac.compare_digest(presented, "Bearer " + expected):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="cron authorization is required",
        )
    if not (
        os.environ.get("VERCEL") == "1"
        and os.environ.get("FFL_VERCEL_COMMUNICATIONS_WORKER_ENABLED") == "true"
        and request.app.state.communication_database_is_dedicated
    ):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="communications worker is disabled",
        )

    with communication_connection(request) as connection:
        result = run_once(
            connection,
            request.app.state.communication_provider,
            request.app.state.communication_receipt_key,
            configured_alert_sender(),
        )
    return {"status": "processed", **result}
