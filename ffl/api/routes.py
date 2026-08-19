from dataclasses import asdict

import sqlite3
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel

from ffl.persistence import repository
from ffl.communications import persistence as communications_persistence
from ffl.communications import service as communications_service
from ffl.communications import auto_reply as communications_auto_reply
from ffl.communications import contact_profiles as communications_contact_profiles
from ffl.communications.readiness import WhatsAppReadinessConfig, whatsapp_readiness
from ffl.communications.loopmessage_ingress import decode_loopmessage_webhook
from ffl.communications.auth import active_portal_principal, require_manager
from ffl.communications.campaigns import (
    resolve_workflow_escalation,
    workflow_run_overview,
)
from ffl.communications.workflows import (
    pause_workflow_version,
    publish_weekly_farmer_workflow,
    workflow_version,
    workflow_versions_overview,
)
from ffl.communications.reflections import (
    publish_daily_reflection_workflow,
    reflection_detail,
    reflection_review_queue,
    review_reflection,
)
from ffl.communications.runtime import communication_connection
from ffl.services import imports, operations
from ffl.services.evidence_store import EvidenceStoreError


router = APIRouter(prefix="/api/v1")


class TransitionRequest(BaseModel):
    status: str
    actor_id: str
    reason: str


class ExceptionCreateRequest(BaseModel):
    allocation_id: str
    title: str
    severity: str
    owner_id: str
    fallback_owner_id: str
    observed_at: str
    idempotency_key: str


class CommunicationPromptRequest(BaseModel):
    endpoint_id: str
    template_id: str
    idempotency_key: str


class CommunicationEndpointRequest(BaseModel):
    person_id: str
    provider: str
    address: str
    locale: str


class CommunicationConsentRequest(BaseModel):
    purpose: str
    evidence: str


class CommunicationTemplateRequest(BaseModel):
    template_key: str
    version: int
    locale: str
    purpose: str
    body: str
    provider_template_id: Optional[str] = None
    provider_approval_state: str = "not_required"


class CandidateAcceptRequest(BaseModel):
    signal_template_id: Optional[str] = None
    signal_template_version: Optional[int] = None
    exception_owner_id: Optional[str] = None
    exception_fallback_owner_id: Optional[str] = None
    severity: str = "medium"
    signal_values: Optional[Dict[str, Any]] = None
    evidence_artifact_id: Optional[str] = None


class WeeklyWorkflowRequest(BaseModel):
    portal_id: str
    template_id: str
    day_of_week: int = 0


class DailyReflectionWorkflowRequest(BaseModel):
    portal_id: str
    template_id: str
    local_time: str = "09:00"


class ReflectionReviewRequest(BaseModel):
    crop_stage: str
    condition: str
    support_needed: str
    summary: str


class EscalationResolutionRequest(BaseModel):
    resolution_note: str


def _connection(request: Request):
    return getattr(request.state, "conn", request.app.state.conn)


def _communication_provider(request: Request):
    return request.app.state.communication_provider


def _communications_readiness(request: Request) -> dict:
    """Expose only safe configuration facts to an authenticated manager."""
    provider = _communication_provider(request)
    config = WhatsAppReadinessConfig.from_loopmessage_provider(
        provider,
        receipt_key_configured=bool(request.app.state.communication_receipt_key),
        context_token_key_configured=(
            isinstance(request.app.state.communication_context_token_key, str)
            and len(request.app.state.communication_context_token_key.encode("utf-8")) >= 32
        ),
        private_worker_attested=bool(request.app.state.private_communications_worker_attested),
    )
    snapshot = communications_persistence.provider_health(_connection(request), config.provider)
    return whatsapp_readiness(config, snapshot)


def _redact_endpoint(endpoint: dict) -> dict:
    return {"id": endpoint["id"], "person_id": endpoint["person_id"], "provider": endpoint["provider"], "address_last4": endpoint["address"][-4:], "locale": endpoint["locale"], "status": endpoint["status"]}


def _require_managed_portal(request: Request, portal_id: str) -> None:
    principal = active_portal_principal(request)
    if principal is not None and principal.portal_id != portal_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="workflow portal authorization is required",
        )


def _managed_portal(request: Request, portal_id: Optional[str] = None):
    """Resolve one authorized portal without guessing across tenants."""
    principal = active_portal_principal(request)
    if principal is not None:
        if portal_id is not None and portal_id != principal.portal_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="communication portal authorization is required",
            )
        portal_id = principal.portal_id
    if portal_id is None:
        portals = _connection(request).execute(
            """SELECT id, display_name FROM customer_portals
               WHERE status = 'active' ORDER BY id LIMIT 2""",
        ).fetchall()
        if len(portals) != 1:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="communication control requires an explicit portal_id",
            )
        return portals[0]
    portal = _connection(request).execute(
        """SELECT id, display_name FROM customer_portals
           WHERE id = ? AND status = 'active'""",
        (portal_id,),
    ).fetchone()
    if portal is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="customer portal not found")
    _require_managed_portal(request, str(portal["id"]))
    return portal


def _reflection_portal(conn, reflection_id: str) -> Optional[str]:
    row = conn.execute(
        """SELECT profile.portal_id
           FROM communication_farm_reflections reflection
           JOIN communication_profiles profile ON profile.id = reflection.profile_id
           WHERE reflection.id = ?""",
        (reflection_id,),
    ).fetchone()
    return None if row is None else str(row["portal_id"])


def _candidate_portal(conn, candidate_id: str) -> Optional[str]:
    """Return a candidate's proven portal, never deriving it from contact data."""
    row = conn.execute(
        """SELECT profile.portal_id
           FROM communication_candidates candidate
           JOIN communication_inbound_outcomes outcome ON outcome.candidate_id = candidate.id
           JOIN communication_interaction_runs interaction
             ON interaction.id = outcome.interaction_run_id
           JOIN communication_profiles profile ON profile.id = interaction.profile_id
           WHERE candidate.id = ?""",
        (candidate_id,),
    ).fetchone()
    return None if row is None else str(row["portal_id"])


def _prompt_portal(conn, prompt_id: str) -> Optional[str]:
    """Return a legacy prompt's portal only when its run captured that authority."""
    row = conn.execute(
        """SELECT profile.portal_id
           FROM communication_prompts prompt
           JOIN communication_interaction_runs interaction ON interaction.legacy_prompt_id = prompt.id
           JOIN communication_profiles profile ON profile.id = interaction.profile_id
           WHERE prompt.id = ?""",
        (prompt_id,),
    ).fetchone()
    return None if row is None else str(row["portal_id"])


def _require_communication_resource_portal(request: Request, portal_id: Optional[str]) -> None:
    """Fail closed for portal callers when an historic resource has no scope."""
    principal = active_portal_principal(request)
    if principal is not None and portal_id != principal.portal_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="communication resource not found")


def _require_internal_communication_configuration(request: Request) -> None:
    """Keep global legacy configuration out of a tenant-scoped browser.

    These compatibility routes predate portal ownership and their records have
    no portal key.  A portal manager uses the portal-scoped workflow/control
    APIs instead; only an internal manager may operate the legacy lane.
    """
    if active_portal_principal(request) is not None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="legacy communication configuration is unavailable",
        )


def _runtime_rows(conn, table: str, where: str = "", params: tuple = ()) -> list[dict]:
    query = "SELECT * FROM {0}".format(table)
    if where:
        query = "{0} WHERE {1}".format(query, where)
    query = "{0} ORDER BY created_at".format(query)
    return [dict(row) for row in conn.execute(query, params).fetchall()]


def _runtime_work_rows(conn, allocation_ids: list[str]) -> list[dict]:
    placeholders = ", ".join("?" for _ in allocation_ids)
    rows = conn.execute(
        """SELECT id, allocation_id, title, status
           FROM work_items
           WHERE allocation_id IN (""" + placeholders + ") ORDER BY id",
        tuple(allocation_ids),
    ).fetchall()
    return [dict(row) for row in rows]


def _person_operating_relationships_available(conn) -> bool:
    """Do not break the runtime while a reviewed Postgres migration is pending."""
    if getattr(conn, "dialect", "sqlite") == "postgres":
        row = conn.execute(
            "SELECT to_regclass(?) AS relation_name", ("agro_person_operating_relationships",)
        ).fetchone()
        return row is not None and row["relation_name"] is not None
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        ("person_operating_relationships",),
    ).fetchone()
    return row is not None


def _runtime_person_relationships(conn, operating_unit_id: str) -> dict:
    """Return a minimal active assignment view; management history stays private."""
    try:
        if not _person_operating_relationships_available(conn):
            return {"availability": "not_configured", "items": []}
        rows = conn.execute(
            """SELECT relationships.person_id, relationships.role, relationships.scope_type,
                      relationships.starts_on,
                      CASE relationships.scope_type
                        WHEN 'operating_unit' THEN direct_unit.name
                        WHEN 'land_parcel' THEN parcel.name
                        WHEN 'operational_block' THEN block.name
                        WHEN 'crop_allocation' THEN allocation_block.name
                      END AS scope_name
               FROM person_operating_relationships AS relationships
               LEFT JOIN operating_units AS direct_unit
                 ON direct_unit.id = relationships.operating_unit_id
               LEFT JOIN land_parcels AS parcel
                 ON parcel.id = relationships.land_parcel_id
               LEFT JOIN operational_blocks AS block
                 ON block.id = relationships.operational_block_id
               LEFT JOIN crop_allocations AS allocation
                 ON allocation.id = relationships.crop_allocation_id
               LEFT JOIN operational_blocks AS allocation_block
                 ON allocation_block.id = allocation.operational_block_id
               WHERE relationships.status = 'active'
                 AND relationships.reviewed_by_person_id IS NOT NULL AND (
                 relationships.operating_unit_id = ? OR parcel.operating_unit_id = ?
                 OR block.operating_unit_id = ? OR allocation.operating_unit_id = ?
               )
               ORDER BY relationships.person_id, relationships.starts_on, relationships.created_at""",
            (operating_unit_id, operating_unit_id, operating_unit_id, operating_unit_id),
        ).fetchall()
    except (sqlite3.Error, TypeError, ValueError):
        return {"availability": "unavailable", "items": []}
    return {"availability": "available", "items": [dict(row) for row in rows]}


@router.get("/runtime")
def get_runtime(request: Request) -> dict:
    conn = _connection(request)
    row = conn.execute("SELECT * FROM operating_units ORDER BY created_at LIMIT 1").fetchone()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="operating unit not found")

    operating_unit = dict(row)
    person_operating_relationships = _runtime_person_relationships(conn, operating_unit["id"])
    people = [
        dict(person) for person in conn.execute(
            "SELECT id, name, role FROM people ORDER BY name, created_at"
        ).fetchall()
    ]
    allocations = [
        dict(allocation) for allocation in conn.execute(
            """SELECT crop_allocations.*, operational_blocks.name AS operational_block_name
               FROM crop_allocations
               JOIN operational_blocks ON operational_blocks.id = crop_allocations.operational_block_id
               WHERE crop_allocations.operating_unit_id = ? AND crop_allocations.status = 'active'
               ORDER BY crop_allocations.created_at, crop_allocations.id""",
            (operating_unit["id"],),
        ).fetchall()
    ]
    reviewed_farms = [dict(block) for block in conn.execute(
        """SELECT id, name FROM operational_blocks
           WHERE operating_unit_id = ? ORDER BY name, id""", (operating_unit["id"],)
    ).fetchall()]
    allocation_ids = [allocation["id"] for allocation in allocations]
    if not allocation_ids:
        return {
            "operating_unit": operating_unit,
            "people": people,
            "allocations": [],
            "reviewed_farms": reviewed_farms,
            "work_items": [],
            "exceptions": [],
            "latest_field_update": None,
            "person_operating_relationships": person_operating_relationships,
        }

    placeholders = ", ".join("?" for _ in allocation_ids)
    work_items = _runtime_work_rows(conn, allocation_ids)
    exceptions = _runtime_rows(conn, "exception_records", "allocation_id IN ({0})".format(placeholders), tuple(allocation_ids))
    latest_field_update = conn.execute(
        """SELECT operational_blocks.name AS operational_block_name, crop_allocations.crop_name,
                  people.name AS submitted_by, field_signals.status, field_signals.observed_at,
                  field_signals.received_at
           FROM field_signals
           JOIN crop_allocations ON crop_allocations.id = field_signals.allocation_id
           JOIN operational_blocks ON operational_blocks.id = crop_allocations.operational_block_id
           JOIN people ON people.id = field_signals.actor_id
           WHERE crop_allocations.operating_unit_id = ? AND field_signals.status != 'draft'
           ORDER BY field_signals.received_at DESC, field_signals.created_at DESC LIMIT 1""",
        (operating_unit["id"],),
    ).fetchone()
    return {
        "operating_unit": operating_unit,
        "people": people,
        "allocations": allocations,
        "reviewed_farms": reviewed_farms,
        "work_items": work_items,
        "exceptions": exceptions,
        "latest_field_update": dict(latest_field_update) if latest_field_update is not None else None,
        "person_operating_relationships": person_operating_relationships,
    }


@router.get("/fortune-map")
def get_fortune_map(request: Request, manager_id: str = Depends(require_manager)) -> dict:
    """Return only the latest reviewed field geometry for the manager map.

    TrackOlap's published programme aggregates deliberately do not become map
    pins.  The map therefore consumes only the most recent published farm
    manifest with reviewed geometry, and omits source evidence identifiers and
    raw import metadata from the browser response.
    """

    del manager_id
    published = [
        batch for batch in repository.list_import_batches(_connection(request), purpose="farm_manifest")
        if batch.status == "published"
    ]
    if not published:
        return {"type": "FeatureCollection", "features": []}
    feature_collection = imports.farm_manifest_map_features(_connection(request), published[-1].id)
    features = []
    for feature in feature_collection["features"]:
        properties = feature.get("properties", {})
        features.append({
            "type": "Feature",
            "geometry": feature.get("geometry"),
            "properties": {
                "plot_label": properties.get("plot_label"),
                "crop_name": properties.get("crop_name"),
                "cultivar": properties.get("cultivar"),
                "area_hectares": properties.get("area_hectares"),
                "location_precision": properties.get("location_precision"),
            },
        })
    return {"type": "FeatureCollection", "features": features}


@router.post("/work-items/{work_item_id}/transitions")
def transition_work_item(work_item_id: str, payload: TransitionRequest, request: Request) -> dict:
    try:
        work_item = operations.transition_work_item(
            _connection(request), work_item_id, payload.status, payload.actor_id, payload.reason
        )
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error))
    return asdict(work_item)


@router.post("/exceptions", status_code=status.HTTP_201_CREATED)
def create_exception(payload: ExceptionCreateRequest, request: Request, response: Response) -> dict:
    conn = _connection(request)
    existing = repository.get_exception_by_idempotency_key(conn, payload.idempotency_key)
    if existing is not None:
        response.status_code = status.HTTP_200_OK
        return asdict(existing)

    try:
        exception = operations.report_exception(
            conn,
            payload.allocation_id,
            payload.title,
            payload.severity,
            payload.owner_id,
            payload.fallback_owner_id,
            payload.observed_at,
            payload.idempotency_key,
        )
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error))
    return asdict(exception)


@router.get("/exceptions/{exception_id}")
def get_exception(exception_id: str, request: Request) -> dict:
    conn = _connection(request)
    exception = repository.get_exception_record(conn, exception_id)
    if exception is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="exception not found")
    return {
        **asdict(exception),
        "audit_events": [
            asdict(event) for event in operations.list_audit_events(conn, "exception_record", exception_id)
        ],
    }


@router.post("/exceptions/{exception_id}/transitions")
def transition_exception(exception_id: str, payload: TransitionRequest, request: Request) -> dict:
    try:
        exception = operations.transition_exception(
            _connection(request), exception_id, payload.status, payload.actor_id, payload.reason
        )
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error))
    return asdict(exception)


@router.post("/work-items/{work_item_id}/communication-prompts", status_code=status.HTTP_201_CREATED)
def create_communication_prompt(work_item_id: str, payload: CommunicationPromptRequest, request: Request, manager_id: str = Depends(require_manager)) -> dict:
    _require_internal_communication_configuration(request)
    try:
        return communications_service.send_work_prompt(
            _connection(request), _communication_provider(request), work_item_id, payload.endpoint_id,
            payload.template_id, manager_id, payload.idempotency_key,
        )
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error))


@router.post("/communication-endpoints", status_code=status.HTTP_201_CREATED)
def create_communication_endpoint(payload: CommunicationEndpointRequest, request: Request, manager_id: str = Depends(require_manager)) -> dict:
    _require_internal_communication_configuration(request)
    try:
        return _redact_endpoint(communications_persistence.create_endpoint(_connection(request), payload.person_id, payload.provider, payload.address, payload.locale))
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error))


@router.post("/communication-endpoints/{endpoint_id}/consents")
def grant_communication_consent(endpoint_id: str, payload: CommunicationConsentRequest, request: Request, manager_id: str = Depends(require_manager)) -> dict:
    _require_internal_communication_configuration(request)
    try:
        consent = communications_persistence.set_consent(_connection(request), endpoint_id, payload.purpose, True, payload.evidence, manager_id)
        return {key: consent[key] for key in ("id", "endpoint_id", "purpose", "status", "granted_at", "revoked_at")}
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error))


@router.post("/communication-endpoints/{endpoint_id}/consents/{purpose}/revoke")
def revoke_communication_consent(endpoint_id: str, purpose: str, payload: CommunicationConsentRequest, request: Request, manager_id: str = Depends(require_manager)) -> dict:
    _require_internal_communication_configuration(request)
    try:
        consent = communications_persistence.set_consent(_connection(request), endpoint_id, purpose, False, payload.evidence, manager_id)
        return {key: consent[key] for key in ("id", "endpoint_id", "purpose", "status", "granted_at", "revoked_at")}
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error))


@router.post("/communication-templates", status_code=status.HTTP_201_CREATED)
def create_communication_template(payload: CommunicationTemplateRequest, request: Request, manager_id: str = Depends(require_manager)) -> dict:
    _require_internal_communication_configuration(request)
    try:
        return communications_persistence.create_template(_connection(request), payload.template_key, payload.version, payload.locale, payload.purpose, payload.body, manager_id, payload.provider_template_id, payload.provider_approval_state)
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error))


@router.post("/communication-templates/{template_id}/publish")
def publish_communication_template(template_id: str, request: Request, manager_id: str = Depends(require_manager)) -> dict:
    _require_internal_communication_configuration(request)
    try:
        return communications_persistence.publish_template(_connection(request), template_id, manager_id)
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error))


@router.post("/communications/loopmessage/webhook")
async def loopmessage_webhook(request: Request) -> dict:
    provider = _communication_provider(request)
    if not provider.verify_webhook(request.headers.get("authorization")):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid LoopMessage webhook authorization")
    try:
        raw_body = await request.body()
        payload = decode_loopmessage_webhook(raw_body)
        with communication_connection(request) as connection:
            event, created = communications_service.receive_webhook(
                connection, provider, payload, request.app.state.communication_receipt_key,
            )
            # Best-effort rule-based auto-reply. It never raises, and only sends
            # when a first receipt matches an admin-configured rule and the
            # WhatsApp transport is enabled.
            auto_reply = communications_auto_reply.maybe_auto_reply(
                connection, provider, payload, created,
            )
    except ValueError as error:
        with communication_connection(request) as connection:
            communications_persistence.quarantine(
                connection, provider.name, str(error),
                raw_body if "raw_body" in locals() else b"",
            )
        return {"status": "quarantined"}
    return {
        "status": "accepted" if created else "duplicate",
        "event_id": event["id"],
        "candidate_id": event.get("candidate_id"),
        "auto_replied": bool(auto_reply),
    }


class AutoReplyRuleCreateRequest(BaseModel):
    match_type: str
    reply_text: str
    pattern: Optional[str] = None


class AutoReplyRuleUpdateRequest(BaseModel):
    match_type: Optional[str] = None
    reply_text: Optional[str] = None
    pattern: Optional[str] = None
    is_enabled: Optional[bool] = None


@router.get("/communications/auto-reply/rules")
def list_auto_reply_rules(request: Request, manager_id: str = Depends(require_manager)) -> dict:
    del manager_id
    _require_internal_communication_configuration(request)
    return {"rules": communications_auto_reply.list_rules(_connection(request))}


@router.post("/communications/auto-reply/rules", status_code=status.HTTP_201_CREATED)
def create_auto_reply_rule(
    payload: AutoReplyRuleCreateRequest, request: Request,
    manager_id: str = Depends(require_manager),
) -> dict:
    _require_internal_communication_configuration(request)
    try:
        return communications_auto_reply.create_rule(
            _connection(request), match_type=payload.match_type, pattern=payload.pattern,
            reply_text=payload.reply_text, created_by_person_id=manager_id,
        )
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error))


@router.patch("/communications/auto-reply/rules/{rule_id}")
def update_auto_reply_rule(
    rule_id: str, payload: AutoReplyRuleUpdateRequest, request: Request,
    manager_id: str = Depends(require_manager),
) -> dict:
    del manager_id
    _require_internal_communication_configuration(request)
    fields = payload.model_dump(exclude_unset=True)
    kwargs: Dict[str, Any] = {}
    for key in ("match_type", "reply_text", "is_enabled"):
        if key in fields:
            kwargs[key] = fields[key]
    if "pattern" in fields:
        kwargs["pattern"] = fields["pattern"]
    try:
        return communications_auto_reply.update_rule(_connection(request), rule_id, **kwargs)
    except ValueError as error:
        detail = str(error)
        code = status.HTTP_404_NOT_FOUND if detail == "auto-reply rule not found" else status.HTTP_422_UNPROCESSABLE_CONTENT
        raise HTTPException(status_code=code, detail=detail)


@router.delete("/communications/auto-reply/rules/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_auto_reply_rule(
    rule_id: str, request: Request, manager_id: str = Depends(require_manager),
) -> Response:
    del manager_id
    _require_internal_communication_configuration(request)
    try:
        communications_auto_reply.delete_rule(_connection(request), rule_id)
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


class ContactProfileRequest(BaseModel):
    phone: str
    display_name: Optional[str] = None
    core_info: Optional[str] = None
    custom_prompt: Optional[str] = None


@router.get("/communications/contact-profiles")
def list_contact_profiles(request: Request, manager_id: str = Depends(require_manager)) -> dict:
    del manager_id
    _require_internal_communication_configuration(request)
    return {"profiles": communications_contact_profiles.list_profiles(_connection(request))}


@router.put("/communications/contact-profiles")
def upsert_contact_profile(
    payload: ContactProfileRequest, request: Request,
    manager_id: str = Depends(require_manager),
) -> dict:
    _require_internal_communication_configuration(request)
    try:
        return communications_contact_profiles.upsert(
            _connection(request), phone=payload.phone, display_name=payload.display_name,
            core_info=payload.core_info, custom_prompt=payload.custom_prompt,
            created_by_person_id=manager_id,
        )
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error))


@router.delete("/communications/contact-profiles/{profile_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_contact_profile(
    profile_id: str, request: Request, manager_id: str = Depends(require_manager),
) -> Response:
    del manager_id
    _require_internal_communication_configuration(request)
    try:
        communications_contact_profiles.delete(_connection(request), profile_id)
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/communications/inbox")
def communications_inbox(request: Request, manager_id: str = Depends(require_manager)) -> dict:
    del manager_id
    principal = active_portal_principal(request)
    return {"candidates": communications_persistence.inbox(
        _connection(request), portal_id=None if principal is None else principal.portal_id,
    )}


@router.get("/communications/candidates/{candidate_id}")
def communication_candidate_detail(candidate_id: str, request: Request, manager_id: str = Depends(require_manager)) -> dict:
    del manager_id
    _require_communication_resource_portal(
        request, _candidate_portal(_connection(request), candidate_id),
    )
    try:
        return communications_service.candidate_review_detail(_connection(request), candidate_id)
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error))


@router.get("/communications/health")
def communications_health(request: Request, manager_id: str = Depends(require_manager)) -> dict:
    del manager_id
    principal = active_portal_principal(request)
    return communications_persistence.health(
        _connection(request), portal_id=None if principal is None else principal.portal_id,
    )


@router.get("/communications/readiness")
def communications_readiness(request: Request, manager_id: str = Depends(require_manager)) -> dict:
    """Show a non-secret, fail-closed WhatsApp readiness report; never enable it."""
    return _communications_readiness(request)


@router.get("/communications/control")
def communications_control(
    request: Request,
    portal_id: Optional[str] = None,
    manager_id: str = Depends(require_manager),
) -> dict:
    """Return the contact-free manager control plane in one consistent read."""
    del manager_id
    portal = _managed_portal(request, portal_id)
    selected_portal_id = str(portal["id"])
    try:
        return {
            "portal": {"id": selected_portal_id, "name": str(portal["display_name"])},
            "readiness": _communications_readiness(request),
            "health": communications_persistence.health(_connection(request), portal_id=selected_portal_id),
            "reflection_queue": list(reflection_review_queue(
                _connection(request), portal_id=selected_portal_id,
            )),
            "workflows": list(workflow_versions_overview(
                _connection(request), portal_id=selected_portal_id,
            )),
            "runs": list(workflow_run_overview(
                _connection(request), portal_id=selected_portal_id, limit=50,
            )),
        }
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error))


@router.post("/communications/workflows/weekly", status_code=status.HTTP_201_CREATED)
def create_weekly_communication_workflow(
    payload: WeeklyWorkflowRequest,
    request: Request,
    manager_id: str = Depends(require_manager),
) -> dict:
    """Publish the one bounded weekly farmer workflow for an exact portal."""
    _require_managed_portal(request, payload.portal_id)
    try:
        version = publish_weekly_farmer_workflow(
            _connection(request),
            owner_id=manager_id,
            portal_id=payload.portal_id,
            template_id=payload.template_id,
            day_of_week=payload.day_of_week,
        )
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error))
    return asdict(version)


@router.post("/communications/workflows/daily-reflection", status_code=status.HTTP_201_CREATED)
def create_daily_reflection_communication_workflow(
    payload: DailyReflectionWorkflowRequest,
    request: Request,
    manager_id: str = Depends(require_manager),
) -> dict:
    """Publish the typed once-per-local-day photo/voice reflection workflow."""
    _require_managed_portal(request, payload.portal_id)
    try:
        return asdict(publish_daily_reflection_workflow(
            _connection(request), owner_id=manager_id, portal_id=payload.portal_id,
            template_id=payload.template_id, local_time=payload.local_time,
        ))
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error))


@router.get("/communications/admins")
def communication_admin_roster(
    request: Request,
    portal_id: Optional[str] = None,
    manager_id: str = Depends(require_manager),
) -> dict:
    """Show the approved two-admin pilot roster without exposing phone numbers."""
    del manager_id
    portal_id = str(_managed_portal(request, portal_id)["id"])
    rows = _connection(request).execute(
        """SELECT person.id, person.name, membership.portal_role,
                  membership.membership_status, identity.identity_status,
                  identity.phone_e164
           FROM portal_memberships membership
           JOIN people person ON person.id = membership.person_id
           LEFT JOIN portal_identities identity ON identity.id = membership.identity_id
           WHERE membership.portal_id = ? AND membership.portal_role IN ('owner', 'admin')
             AND membership.membership_status != 'suspended'
           ORDER BY CASE membership.portal_role WHEN 'owner' THEN 0 ELSE 1 END,
                    person.name, person.id""",
        (portal_id,),
    ).fetchall()
    admins = [{
        "id": row["id"], "name": row["name"], "role": row["portal_role"],
        "approval_status": "approved",
        "login_status": row["identity_status"] or row["membership_status"],
        "phone_last4": row["phone_e164"][-4:] if row["phone_e164"] else None,
    } for row in rows]
    return {
        "capacity": 2, "approved_count": len(admins),
        "over_capacity": len(admins) > 2, "admins": admins,
    }


@router.get("/communications/reflections/{reflection_id}")
def get_farm_reflection(
    reflection_id: str,
    request: Request,
    manager_id: str = Depends(require_manager),
) -> dict:
    del manager_id
    portal_id = _reflection_portal(_connection(request), reflection_id)
    if portal_id is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="farm reflection does not exist")
    _require_managed_portal(request, portal_id)
    try:
        return reflection_detail(_connection(request), reflection_id)
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error))


@router.post("/communications/reflections/{reflection_id}/review")
def review_farm_reflection(
    reflection_id: str,
    payload: ReflectionReviewRequest,
    request: Request,
    manager_id: str = Depends(require_manager),
) -> dict:
    portal_id = _reflection_portal(_connection(request), reflection_id)
    if portal_id is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="farm reflection does not exist")
    _require_managed_portal(request, portal_id)
    try:
        return review_reflection(
            _connection(request), reflection_id, reviewer_id=manager_id,
            crop_stage=payload.crop_stage, condition=payload.condition,
            support_needed=payload.support_needed, summary=payload.summary,
        )
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error))


@router.get("/communications/reflections/media/{evidence_artifact_id}")
def farm_reflection_media(
    evidence_artifact_id: str,
    request: Request,
    manager_id: str = Depends(require_manager),
) -> Response:
    """Stream manager-authorized retained media; never redirect to storage."""
    del manager_id
    artifact = _connection(request).execute(
        """SELECT artifact.content_hash, artifact.storage_reference, artifact.media_type,
                  profile.portal_id
           FROM evidence_artifacts artifact
           JOIN communication_evidence_links link ON link.evidence_artifact_id = artifact.id
           JOIN communication_attachments attachment ON attachment.id = link.attachment_id
           JOIN communication_farm_reflection_events reflection_event
             ON reflection_event.event_id = attachment.event_id
           JOIN communication_farm_reflections reflection
             ON reflection.id = reflection_event.reflection_id
           JOIN communication_profiles profile ON profile.id = reflection.profile_id
           WHERE artifact.id = ? AND attachment.status = 'retained'
           LIMIT 1""",
        (evidence_artifact_id,),
    ).fetchone()
    if artifact is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="reflection media not found")
    _require_managed_portal(request, artifact["portal_id"])
    try:
        content = request.app.state.evidence_store.get_content_addressed(
            artifact["storage_reference"], artifact["content_hash"],
        )
    except EvidenceStoreError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="private reflection media is unavailable",
        ) from error
    return Response(
        content=content, media_type=artifact["media_type"],
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )


@router.post("/communications/workflows/{workflow_version_id}/pause")
def pause_communication_workflow(
    workflow_version_id: str,
    request: Request,
    manager_id: str = Depends(require_manager),
) -> dict:
    del manager_id
    try:
        version = workflow_version(_connection(request), workflow_version_id)
        _require_managed_portal(request, str(version.audience["portal_id"]))
        return asdict(pause_workflow_version(_connection(request), version.id))
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error))


@router.get("/communications/workflow-runs")
def communication_workflow_runs(
    request: Request,
    portal_id: Optional[str] = None,
    limit: int = 200,
    manager_id: str = Depends(require_manager),
) -> dict:
    del manager_id
    principal = active_portal_principal(request)
    if principal is not None:
        if portal_id is not None and portal_id != principal.portal_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="workflow portal authorization is required",
            )
        portal_id = principal.portal_id
    try:
        return {"runs": list(workflow_run_overview(
            _connection(request), portal_id=portal_id, limit=limit,
        ))}
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error))


@router.post("/communications/workflow-escalations/{step_id}/resolve")
def resolve_communication_workflow_escalation(
    step_id: str,
    payload: EscalationResolutionRequest,
    request: Request,
    manager_id: str = Depends(require_manager),
) -> dict:
    conn = _connection(request)
    scope = conn.execute(
        """SELECT profile.portal_id
           FROM communication_workflow_run_steps step
           JOIN communication_workflow_runs run ON run.id = step.workflow_run_id
           JOIN communication_profiles profile ON profile.id = run.profile_id
           WHERE step.id = ?""",
        (step_id,),
    ).fetchone()
    if scope is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="workflow escalation not found")
    _require_managed_portal(request, scope["portal_id"])
    try:
        return resolve_workflow_escalation(
            conn, step_id, manager_id, payload.resolution_note,
        )
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error))


@router.post("/communications/prompts/{prompt_id}/no-response")
def mark_communication_no_response(prompt_id: str, request: Request, manager_id: str = Depends(require_manager)) -> dict:
    _require_communication_resource_portal(request, _prompt_portal(_connection(request), prompt_id))
    try:
        return communications_service.mark_no_response(_connection(request), prompt_id, manager_id)
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error))


@router.post("/communications/candidates/{candidate_id}/accept")
def accept_communication_candidate(candidate_id: str, payload: CandidateAcceptRequest, request: Request, manager_id: str = Depends(require_manager)) -> dict:
    _require_communication_resource_portal(
        request, _candidate_portal(_connection(request), candidate_id),
    )
    try:
        return communications_service.accept_candidate(
            _connection(request), candidate_id, manager_id, payload.signal_template_id,
            payload.signal_template_version, payload.exception_owner_id, payload.exception_fallback_owner_id,
            payload.severity, payload.signal_values, payload.evidence_artifact_id,
        )
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error))


@router.post("/communications/candidates/{candidate_id}/reject")
def reject_communication_candidate(candidate_id: str, request: Request, manager_id: str = Depends(require_manager)) -> dict:
    _require_communication_resource_portal(
        request, _candidate_portal(_connection(request), candidate_id),
    )
    try:
        return communications_service.reject_candidate(_connection(request), candidate_id, manager_id)
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error))
