"""Read-only admin visibility for code-defined operating agents."""

from fastapi import APIRouter, Depends, Request

from ffl.communications.auth import require_operating_read
from ffl.services import agent_notifications


router = APIRouter(prefix="/api/v1/agents")


def _connection(request: Request):
    return getattr(request.state, "conn", request.app.state.conn)


@router.get("")
def get_agents(request: Request, _manager_id: str = Depends(require_operating_read)) -> dict:
    return agent_notifications.board(_connection(request))
