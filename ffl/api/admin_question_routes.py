"""Manager-only browser questions over the typed operating read model."""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, ConfigDict, Field, field_validator

from ffl.communications.auth import active_portal_principal, require_manager
from ffl.services.admin_questions import ask_admin_question, recent_admin_questions


router = APIRouter(prefix="/api/v1/admin/questions")


class AdminQuestionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=1, max_length=500)
    portal_id: Optional[str] = Field(default=None, min_length=1, max_length=128)

    @field_validator("question")
    @classmethod
    def nonempty_question(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("question must not be blank")
        return value.strip()


def _connection(request: Request):
    return getattr(request.state, "conn", request.app.state.conn)


def _portal_id(request: Request, actor_person_id: str, requested: Optional[str]) -> str:
    principal = active_portal_principal(request)
    if principal is not None:
        if requested is not None and requested != principal.portal_id:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="portal authorization is required")
        return principal.portal_id
    rows = _connection(request).execute(
        """SELECT portal.id
           FROM customer_portals portal
           JOIN portal_memberships membership ON membership.portal_id = portal.id
           WHERE portal.status = 'active' AND membership.person_id = ?
             AND membership.membership_status = 'active'
             AND membership.portal_role IN ('owner', 'admin')
             AND (? IS NULL OR portal.id = ?)
           ORDER BY portal.id LIMIT 2""",
        (actor_person_id, requested, requested),
    ).fetchall()
    if len(rows) != 1:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="one active portal owner or admin membership is required",
        )
    return str(rows[0]["id"])


@router.post("")
def ask_question(
    payload: AdminQuestionRequest,
    request: Request,
    manager_id: str = Depends(require_manager),
) -> dict:
    portal_id = _portal_id(request, manager_id, payload.portal_id)
    try:
        return ask_admin_question(
            _connection(request), actor_person_id=manager_id,
            portal_id=portal_id, question=payload.question,
        )
    except PermissionError as error:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)) from error


@router.get("/recent")
def recent_questions(
    request: Request,
    portal_id: Optional[str] = None,
    limit: int = Query(default=10, ge=1, le=25),
    manager_id: str = Depends(require_manager),
) -> dict:
    selected_portal_id = _portal_id(request, manager_id, portal_id)
    return {"items": list(recent_admin_questions(
        _connection(request), actor_person_id=manager_id,
        portal_id=selected_portal_id, limit=limit,
    ))}
