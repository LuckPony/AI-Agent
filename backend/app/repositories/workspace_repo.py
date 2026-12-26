from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.calendar_anchor import get_now
from app.models.event import Event
from app.models.workspace import EventWorkspaceLink


class WorkspaceLinkRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def link_evidence(
        self,
        *,
        event_id: uuid.UUID,
        source: str,
        ref_id: str,
        title: str,
        summary: str = "",
        url: str | None = None,
        updated_at: datetime | None = None,
    ) -> EventWorkspaceLink:
        existing = (
            await self._session.execute(
                select(EventWorkspaceLink).where(
                    EventWorkspaceLink.event_id == event_id,
                    EventWorkspaceLink.source == source,
                    EventWorkspaceLink.ref_id == ref_id,
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            existing.title = title
            existing.summary = summary
            existing.url = url
            if updated_at is not None:
                existing.updated_at = updated_at
            await self._session.commit()
            await self._session.refresh(existing)
            return existing

        link = EventWorkspaceLink(
            event_id=event_id,
            source=source,
            ref_id=ref_id,
            title=title,
            summary=summary,
            url=url,
            updated_at=updated_at or get_now(),
        )
        self._session.add(link)
        await self._session.commit()
        await self._session.refresh(link)
        return link

    async def list_by_event(self, event_id: uuid.UUID) -> list[EventWorkspaceLink]:
        stmt = (
            select(EventWorkspaceLink)
            .where(EventWorkspaceLink.event_id == event_id)
            .order_by(desc(EventWorkspaceLink.updated_at))
        )
        return list((await self._session.execute(stmt)).scalars().all())

    async def list_recent(
        self,
        limit: int = 30,
        *,
        owner_username: str | None = None,
    ) -> list[EventWorkspaceLink]:
        stmt = select(EventWorkspaceLink)
        if owner_username is not None:
            stmt = stmt.join(Event, Event.id == EventWorkspaceLink.event_id).where(
                Event.owner_username == owner_username
            )
        stmt = stmt.order_by(desc(EventWorkspaceLink.updated_at)).limit(limit)
        return list((await self._session.execute(stmt)).scalars().all())