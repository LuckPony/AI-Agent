from __future__ import annotations

import uuid
from collections import deque
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import asc, desc, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.event import Event, EventDependency


def compute_downstream_cascade_from_edges(
    *,
    root_event_id: str,
    new_upstream_end: datetime,
    edges: list[tuple[str, str]],
    events_by_id: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """纯函数 BFS 因果拓扑遍历（防环）：输入 (event_id, depends_on_event_id) 边集，返回所有被阻塞下游。"""
    children_map: dict[str, list[str]] = {}
    for child_id, parent_id in edges:
        children_map.setdefault(parent_id, []).append(child_id)

    visited: set[str] = {root_event_id}
    queue: deque[tuple[str, datetime]] = deque([(root_event_id, new_upstream_end)])
    blocked: list[dict[str, Any]] = []

    while queue:
        curr_id, curr_end = queue.popleft()
        for child_id in children_map.get(curr_id, []):
            if child_id in visited:
                continue
            visited.add(child_id)
            child = events_by_id.get(child_id)
            if child is None:
                continue
            child_start: datetime | None = child.get("start_time")
            child_end: datetime | None = child.get("end_time")
            est_mins = int(child.get("estimated_minutes") or 60)

            if child_start is not None and child_start < curr_end:
                suggested_start = curr_end
                suggested_end = curr_end + timedelta(minutes=est_mins)
                blocked.append(
                    {
                        "id": child_id,
                        "title": child["title"],
                        "start_time": child_start.isoformat(),
                        "suggested_start_time": suggested_start.isoformat(),
                        "suggested_end_time": suggested_end.isoformat(),
                    }
                )
                queue.append((child_id, suggested_end))
            else:
                effective_end = child_end or (
                    child_start + timedelta(minutes=est_mins)
                    if child_start is not None
                    else curr_end
                )
                queue.append((child_id, effective_end))

    return blocked


class EventRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_id(
        self,
        event_id: uuid.UUID,
        *,
        owner_username: str | None = None,
    ) -> Event | None:
        ev = await self._session.get(Event, event_id)
        if ev is not None and owner_username is not None and ev.owner_username != owner_username:
            return None
        return ev

    async def find_latest_by_title(
        self,
        title: str,
        *,
        owner_username: str = "admin",
    ) -> Event | None:
        stmt = (
            select(Event)
            .where(
                Event.owner_username == owner_username,
                Event.title.ilike(f"%{title.strip()}%"),
                Event.status != "cancelled",
            )
            .order_by(desc(Event.updated_at))
            .limit(1)
        )
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def create_event(
        self,
        *,
        title: str,
        owner_username: str = "admin",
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
            owner_username=owner_username,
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

    async def list_events(
        self,
        limit: int = 50,
        *,
        owner_username: str | None = None,
    ) -> list[Event]:
        stmt = select(Event)
        if owner_username is not None:
            stmt = stmt.where(Event.owner_username == owner_username)
        stmt = stmt.order_by(desc(Event.created_at)).limit(limit)
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def list_events_in_range(
        self,
        start_dt: datetime,
        end_dt: datetime,
        *,
        owner_username: str = "admin",
    ) -> list[Event]:
        stmt = (
            select(Event)
            .where(
                Event.owner_username == owner_username,
                Event.status != "cancelled",
                Event.start_time.is_not(None),
                Event.start_time >= start_dt,
                Event.start_time < end_dt,
            )
            .order_by(asc(Event.start_time))
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def find_overlapping_events(
        self,
        start_dt: datetime,
        end_dt: datetime,
        exclude_event_id: uuid.UUID | None = None,
        *,
        owner_username: str = "admin",
    ) -> list[Event]:
        """确定性 SQL 时间区间重叠检测：start_a < end_b AND end_a > start_b。"""
        effective_end = func.coalesce(
            Event.end_time,
            Event.start_time + func.make_interval(0, 0, 0, 0, 0, Event.estimated_minutes, 0),
        )
        stmt = select(Event).where(
            Event.owner_username == owner_username,
            Event.status.notin_(["cancelled", "done"]),
            Event.start_time.is_not(None),
            Event.start_time < end_dt,
            effective_end > start_dt,
        )
        if exclude_event_id is not None:
            stmt = stmt.where(Event.id != exclude_event_id)
        stmt = stmt.order_by(asc(Event.start_time))
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def suggest_next_free_slot(
        self,
        desired_start: datetime,
        duration_minutes: int,
        *,
        owner_username: str = "admin",
    ) -> datetime:
        """从目标时间往后按 30 分钟步长探测第一个无冲突空闲时段（最多向后探 24 小时）。"""
        candidate = desired_start + timedelta(minutes=30)
        for _ in range(48):
            cand_end = candidate + timedelta(minutes=duration_minutes)
            overlaps = await self.find_overlapping_events(
                candidate, cand_end, owner_username=owner_username
            )
            if not overlaps:
                return candidate
            candidate += timedelta(minutes=30)
        return desired_start + timedelta(hours=2)

    async def add_dependency(
        self,
        event_id: uuid.UUID,
        depends_on_event_id: uuid.UUID,
    ) -> EventDependency | None:
        if event_id == depends_on_event_id:
            return None
        existing = (
            await self._session.execute(
                select(EventDependency).where(
                    EventDependency.event_id == event_id,
                    EventDependency.depends_on_event_id == depends_on_event_id,
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            return existing

        dep = EventDependency(
            event_id=event_id,
            depends_on_event_id=depends_on_event_id,
        )
        self._session.add(dep)
        await self._session.commit()
        await self._session.refresh(dep)
        return dep

    async def list_dependencies(self, event_id: uuid.UUID) -> list[tuple[EventDependency, Event]]:
        stmt = (
            select(EventDependency, Event)
            .join(Event, Event.id == EventDependency.depends_on_event_id)
            .where(EventDependency.event_id == event_id)
        )
        result = await self._session.execute(stmt)
        return [(row[0], row[1]) for row in result.all()]

    async def find_blocked_downstream(
        self,
        root_event_id: uuid.UUID,
        new_upstream_end: datetime,
        *,
        owner_username: str = "admin",
    ) -> list[dict[str, Any]]:
        deps = list((await self._session.execute(select(EventDependency))).scalars().all())
        if not deps:
            return []
        edges = [(str(d.event_id), str(d.depends_on_event_id)) for d in deps]
        active_events = list(
            (
                await self._session.execute(
                    select(Event).where(
                        Event.owner_username == owner_username,
                        Event.status.notin_(["cancelled", "done"]),
                    )
                )
            )
            .scalars()
            .all()
        )
        events_map: dict[str, dict[str, Any]] = {
            str(e.id): {
                "id": str(e.id),
                "title": e.title,
                "start_time": e.start_time,
                "end_time": e.end_time,
                "estimated_minutes": e.estimated_minutes,
            }
            for e in active_events
        }
        return compute_downstream_cascade_from_edges(
            root_event_id=str(root_event_id),
            new_upstream_end=new_upstream_end,
            edges=edges,
            events_by_id=events_map,
        )

    async def list_unscheduled_active(
        self,
        limit: int = 30,
        *,
        owner_username: str = "admin",
    ) -> list[Event]:
        stmt = (
            select(Event)
            .where(
                Event.owner_username == owner_username,
                Event.status.notin_(["cancelled", "done"]),
                Event.start_time.is_(None),
            )
            .order_by(desc(Event.created_at))
            .limit(limit)
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def list_upcoming_for_reminder(
        self,
        now: datetime,
        window_end: datetime,
    ) -> list[Event]:
        stmt = (
            select(Event)
            .where(
                Event.status.notin_(["cancelled", "done"]),
                Event.start_time.is_not(None),
                Event.start_time >= now,
                Event.start_time <= window_end,
                Event.reminder_sent_at.is_(None),
            )
            .order_by(asc(Event.start_time))
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def mark_reminder_sent(self, event: Event, sent_at: datetime) -> None:
        event.reminder_sent_at = sent_at
        await self._session.commit()

    async def list_upcoming_for_briefing(
        self,
        window_start: datetime,
        window_end: datetime,
    ) -> list[Event]:
        """筛选未来 30~60 分钟内即将开始的重要日程（高权威或硬 DDL），且尚未发送会前作战简报。"""
        stmt = (
            select(Event)
            .where(
                Event.status.notin_(["cancelled", "done"]),
                Event.start_time.is_not(None),
                Event.start_time >= window_start,
                Event.start_time <= window_end,
                Event.briefing_sent_at.is_(None),
                or_(Event.authority_level == "high", Event.is_hard_ddl.is_(True)),
            )
            .order_by(asc(Event.start_time))
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def mark_briefing_sent(self, event: Event, sent_at: datetime) -> None:
        event.briefing_sent_at = sent_at
        await self._session.commit()

    async def list_today_unfinished(
        self,
        day_start: datetime,
        day_end: datetime,
        *,
        owner_username: str | None = "admin",
    ) -> list[Event]:
        stmt = select(Event).where(
            Event.status.in_(["pending", "in_progress", "blocked"]),
            Event.start_time.is_not(None),
            Event.start_time >= day_start,
            Event.start_time < day_end,
        )
        if owner_username is not None:
            stmt = stmt.where(Event.owner_username == owner_username)
        stmt = stmt.order_by(asc(Event.start_time))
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