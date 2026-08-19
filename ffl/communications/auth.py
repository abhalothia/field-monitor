"""Fail-closed identity seam for privileged communications operations."""

import hmac
import os
from typing import Optional

from fastapi import HTTPException, Request, status

from ffl.manager_session_auth import active_manager_session
from ffl.password_identity import active_password_principal
from ffl.launch_auth import SESSION_FLAG
from ffl.portal import (
    hostname_from_host_header,
    portal_host_is_under_base,
    portal_principal_for_membership,
    resolve_portal,
)
from ffl.portal_auth import active_portal_session, end_portal_session


MANAGER_ROLES = {"farm_manager", "operations_lead", "agronomist"}


def require_operating_read(request: Request) -> str:
    """Allow the already-authenticated pilot workspace to read its own record.

    Writes still require a named manager identity.  The launch session is the
    single read gate for the internal Fortune workspace, avoiding a second
    browser unlock that strands the UI behind empty screens.
    """
    try:
        return require_manager(request)
    except HTTPException:
        # A phone (portal) session that no longer resolves to a live principal
        # — its membership was suspended or removed — must lose the shell read
        # immediately.  Clear the stale flag instead of falling through to the
        # launch-password fallback, which would otherwise keep granting reads
        # until the 12h session expiry.
        if active_portal_session(request.app, request.session) is not None and active_portal_principal(request) is None:
            request.session.pop(SESSION_FLAG, None)
            end_portal_session(request.session)
            raise
        portal_host = portal_host_is_under_base(
            hostname_from_host_header(request.headers.get("host")),
            getattr(request.app.state, "portal_base_domain", "agroceo.com"),
        )
        if portal_host or request.session.get(SESSION_FLAG) is not True:
            raise
        manager_id = request.app.state.manager_person_id
        connection = getattr(request.state, "conn", request.app.state.conn)
        person = connection.execute("SELECT role FROM people WHERE id = ?", (manager_id,)).fetchone()
        if not manager_id or person is None or person["role"] not in MANAGER_ROLES:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="operating record is unavailable")
        return manager_id


def active_portal_principal(request: Request):
    """Resolve a customer phone session and re-check its private membership.

    The signed cookie alone is insufficient: a suspended customer portal,
    membership, or identity immediately loses authority on the next request.
    """

    hostname = hostname_from_host_header(request.headers.get("host"))
    state = request.app.state
    connection = getattr(request.state, "conn", state.conn)
    portal = resolve_portal(
        connection, hostname,
        base_domain=getattr(state, "portal_base_domain", "agroceo.com"),
        primary_hosts=getattr(state, "portal_primary_hosts", frozenset()),
        default_slug=getattr(state, "portal_default_slug", "fortune"),
    )
    session = active_portal_session(request.app, request.session)
    if portal is None or session is None or session["portal_id"] != portal.id:
        return None
    return portal_principal_for_membership(
        connection, portal_id=portal.id, membership_id=session["membership_id"],
    )


def require_manager(request: Request) -> str:
    # A verified phone owner/admin is a manager on any host that resolves a
    # portal (a customer subdomain, or a primary manager host such as the app's
    # own domain).  This is the primary sign-in path for everyone.
    portal_principal = active_portal_principal(request)
    if portal_principal is not None and portal_principal.is_manager:
        return portal_principal.person_id
    portal_hostname = hostname_from_host_header(request.headers.get("host"))
    if portal_host_is_under_base(
        portal_hostname, getattr(request.app.state, "portal_base_domain", "agroceo.com"),
    ):
        # A customer subdomain has exactly one manager path: a verified phone
        # session for an owner/admin of that tenant.  No password fallback here.
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="manager authorization is required")
    # Primary manager hosts and internal hosts keep password identity and the
    # short-lived manager session as the backup path behind phone sign-in.
    expected = request.app.state.manager_api_token
    manager_id = request.app.state.manager_person_id
    presented = request.headers.get("x-ffl-manager-token")
    session = active_manager_session(request.app, request.session)
    password_principal = active_password_principal(request)
    if password_principal is not None and password_principal.is_manager:
        # The private password-identity row is re-checked on this request.
        # A signed cookie alone, browser-provided role, or ordinary farmer /
        # field-worker account can never pass this manager boundary.
        return password_principal.person_id
    legacy_header_matches = bool(expected and presented and hmac.compare_digest(expected, presented))
    # The legacy header is retained solely for existing server-to-server and
    # test callers.  The manager browser never receives, stores, or sends it;
    # its authority comes from the signed short-lived session above.
    if not manager_id or (session is None and not legacy_header_matches):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="manager authorization is required")
    connection = getattr(request.state, "conn", request.app.state.conn)
    person = connection.execute("SELECT role FROM people WHERE id = ?", (manager_id,)).fetchone()
    if person is None or person["role"] not in MANAGER_ROLES:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="manager authorization is not valid")
    return manager_id


def configured_manager_token() -> Optional[str]:
    return os.environ.get("FFL_MANAGER_API_TOKEN")


def configured_manager_person_id() -> Optional[str]:
    return os.environ.get("FFL_MANAGER_PERSON_ID")
