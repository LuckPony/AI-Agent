from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import get_current_user
from app.repositories.ledger_repo import TraceRepository
from app.schemas.ledger import AgentTraceListResponse, AgentTraceRead

router = APIRouter(prefix="/api/traces", tags=["traces"])


@router.get("", response_model=AgentTraceListResponse)
async def list_traces(
    limit: int = Query(default=30, ge=1, le=100),
    session: AsyncSession = Depends(get_db),
    current_user: str = Depends(get_current_user),
) -> AgentTraceListResponse:
    repo = TraceRepository(session)
    rows = await repo.list_recent(limit=limit, owner_username=current_user)
    return AgentTraceListResponse(
        traces=[AgentTraceRead.model_validate(row) for row in rows]
    )