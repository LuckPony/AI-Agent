from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import desc, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.event import Event


class EventRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_id(self, event_id: uuid.UUID) -> Event | None:
        return await self._session.get(Event, event_id)

    async def find_latest_by_title(self, title: str) -> Event | None:
        stmt = (
            select(Event)
            .where(Event.title.ilike(f"%{title.strip()}%"))
            .order_by(desc(Event.updated_at))
            .limit(1)
        )
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def create_event(
        self,
        *,
        title: str,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
        location: str | None = None,
        source_type: str = "text",
        source_text: str | None = None,
        image_object_key: str | None = None,
        notes: str | None = None,
        authority_level: str = "medium",
        is_hard_ddl: bool = False,
        estimated_minutes: int = 60,
    ) -> Event:
        event = Event(
            title=title,
            start_time=start_time,
            end_time=end_time,
            location=location,
            source_type=source_type,
            source_text=source_text,
            image_object_key=image_object_key,
            notes=notes,
            authority_level=authority_level,
            is_hard_ddl=is_hard_ddl,
            estimated_minutes=estimated_minutes,
        )
        self._session.add(event)
        await self._session.commit()
        await self._session.refresh(event)
        return event

    async def update_event_fields(
        self,
        event: Event,
        updates: dict[str, Any],
    ) -> Event:
        for field, value in updates.items():
            if hasattr(event, field):
                setattr(event, field, value)
        event.version += 1
        await self._session.commit()
        await self._session.refresh(event)
        return event

    async def list_events(self, limit: int = 50) -> list[Event]:
        stmt = select(Event).order_by(desc(Event.created_at)).limit(limit)
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def truncate_events(self) -> None:
        await self._session.execute(
            text(
                "TRUNCATE TABLE agent_traces, content_hashes, "
                "commitment_ledger_versions, event_dependencies, events CASCADE"
            )
        )
        await self._session.commit()