from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.logging import get_logger
from app.core.security import get_current_user
from app.core.storage import storage_service
from app.repositories.event_repo import EventRepository
from app.schemas.event import EventListResponse, EventRead

logger = get_logger(__name__)
router = APIRouter(prefix="/api/events", tags=["events"])


@router.get("", response_model=EventListResponse)
async def list_events(
    limit: int = Query(default=50, ge=1, le=200),
    session: AsyncSession = Depends(get_db),
    _current_user: str = Depends(get_current_user),
) -> EventListResponse:
    repo = EventRepository(session)
    rows = await repo.list_events(limit=limit)

    items: list[EventRead] = []
    for row in rows:
        item = EventRead.model_validate(row)
        if row.image_object_key:
            try:
                item.image_url = await storage_service.presign_get_url(row.image_object_key)
            except Exception as exc:
                logger.warning(
                    "event_presign_failed",
                    event_id=str(row.id),
                    error=str(exc),
                )
        items.append(item)

    return EventListResponse(events=items)