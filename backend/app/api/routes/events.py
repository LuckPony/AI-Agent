from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.logging import get_logger
from app.core.security import get_current_user
from app.core.storage import storage_service
from app.models.event import Event
from app.repositories.event_repo import EventRepository
from app.repositories.ledger_repo import LedgerRepository, build_event_snapshot
from app.schemas.event import EventListResponse, EventRead
from app.schemas.ledger import (
    EventUpdateRequest,
    LedgerHistoryResponse,
    LedgerVersionRead,
    UndoRequest,
    UndoResponse,
)

logger = get_logger(__name__)
router = APIRouter(prefix="/api/events", tags=["events"])


async def _to_event_read(row: Event) -> EventRead:
    item = EventRead.model_validate(row)
    if row.image_object_key:
        try:
            item.image_url = await storage_service.presign_get_url(row.image_object_key)
        except Exception as exc:
            logger.warning("event_presign_failed", event_id=str(row.id), error=str(exc))
    return item


@router.get("", response_model=EventListResponse)
async def list_events(
    limit: int = Query(default=50, ge=1, le=200),
    session: AsyncSession = Depends(get_db),
    _current_user: str = Depends(get_current_user),
) -> EventListResponse:
    repo = EventRepository(session)
    rows = await repo.list_events(limit=limit)
    items = [await _to_event_read(row) for row in rows]
    return EventListResponse(events=items)


@router.patch("/{event_id}", response_model=EventRead)
async def update_event(
    event_id: UUID,
    payload: EventUpdateRequest,
    session: AsyncSession = Depends(get_db),
    current_user: str = Depends(get_current_user),
) -> EventRead:
    event_repo = EventRepository(session)
    ledger_repo = LedgerRepository(session)

    event = await event_repo.get_by_id(event_id)
    if event is None:
        raise HTTPException(status_code=404, detail="未找到指定日程事件。")

    raw_updates = payload.model_dump(exclude_unset=True)
    source_text = raw_updates.pop("source_text", None)
    if not raw_updates:
        raise HTTPException(status_code=400, detail="未提供任何需要更新的字段。")

    # 枚举值规范化为字符串
    for k in ("status", "authority_level"):
        if k in raw_updates and raw_updates[k] is not None:
            raw_updates[k] = str(raw_updates[k].value)

    old_snapshot = build_event_snapshot(event)
    updated = await event_repo.update_event_fields(event, raw_updates)
    await ledger_repo.append_version(
        event=updated,
        change_type="update",
        old_snapshot=old_snapshot,
        source_text=source_text,
        source_object_key=updated.image_object_key,
        actor=current_user,
    )
    return await _to_event_read(updated)


@router.get("/{event_id}/ledger", response_model=LedgerHistoryResponse)
async def get_event_ledger(
    event_id: UUID,
    session: AsyncSession = Depends(get_db),
    _current_user: str = Depends(get_current_user),
) -> LedgerHistoryResponse:
    event_repo = EventRepository(session)
    ledger_repo = LedgerRepository(session)

    event = await event_repo.get_by_id(event_id)
    if event is None:
        raise HTTPException(status_code=404, detail="未找到指定日程事件。")

    versions = await ledger_repo.list_versions(event_id)
    items: list[LedgerVersionRead] = []
    for v in versions:
        item = LedgerVersionRead.model_validate(v)
        if v.source_object_key:
            try:
                item.source_image_url = await storage_service.presign_get_url(v.source_object_key)
            except Exception as exc:
                logger.warning("ledger_presign_failed", version_id=str(v.id), error=str(exc))
        items.append(item)

    return LedgerHistoryResponse(
        event_id=event.id,
        current_version=event.version,
        versions=items,
    )


@router.post("/{event_id}/undo", response_model=UndoResponse)
async def undo_event_version(
    event_id: UUID,
    payload: UndoRequest | None = None,
    session: AsyncSession = Depends(get_db),
    current_user: str = Depends(get_current_user),
) -> UndoResponse:
    """一键回滚至指定版本（默认上一版本），并以 Append-only 方式记为新版本保留完整审计链。"""
    event_repo = EventRepository(session)
    ledger_repo = LedgerRepository(session)

    event = await event_repo.get_by_id(event_id)
    if event is None:
        raise HTTPException(status_code=404, detail="未找到指定日程事件。")

    if event.version <= 1:
        raise HTTPException(status_code=400, detail="当前已是初始版本 v1，无可回滚历史。")

    target_version = (
        payload.target_version
        if (payload is not None and payload.target_version is not None)
        else event.version - 1
    )
    if target_version >= event.version:
        raise HTTPException(status_code=400, detail="目标版本号必须小于当前版本号。")

    target_entry = await ledger_repo.get_version(event_id, target_version)
    if target_entry is None:
        raise HTTPException(status_code=404, detail=f"未找到版本 v{target_version} 的历史快照。")

    old_snapshot = build_event_snapshot(event)
    snap = target_entry.snapshot
    restore_updates: dict[str, Any] = {
        "title": snap["title"],
        "start_time": datetime.fromisoformat(snap["start_time"]) if snap.get("start_time") else None,
        "end_time": datetime.fromisoformat(snap["end_time"]) if snap.get("end_time") else None,
        "location": snap.get("location"),
        "notes": snap.get("notes"),
        "status": snap.get("status", "pending"),
        "authority_level": snap.get("authority_level", "medium"),
        "is_hard_ddl": bool(snap.get("is_hard_ddl", False)),
        "estimated_minutes": int(snap.get("estimated_minutes", 60)),
        "actual_minutes": snap.get("actual_minutes"),
    }

    restored = await event_repo.update_event_fields(event, restore_updates)
    await ledger_repo.append_version(
        event=restored,
        change_type="undo",
        old_snapshot=old_snapshot,
        source_text=f"Undo回滚至 v{target_version}",
        source_object_key=target_entry.source_object_key,
        actor=current_user,
    )

    return UndoResponse(
        event=await _to_event_read(restored),
        restored_from_version=target_version,
        new_version=restored.version,
    )