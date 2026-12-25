from __future__ import annotations

from datetime import datetime

from sqlalchemy import desc, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.event import Event


class EventRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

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

    async def list_events(self, limit: int = 50) -> list[Event]:
        stmt = select(Event).order_by(desc(Event.created_at)).limit(limit)
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def truncate_events(self) -> None:
        await self._session.execute(text("TRUNCATE TABLE event_dependencies, events CASCADE"))
        await self._session.commit()