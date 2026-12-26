from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.event import Event
from app.models.ledger import AgentTrace, CommitmentLedgerVersion, ContentHashRecord

TRACKED_SNAPSHOT_FIELDS = (
    "title",
    "start_time",
    "end_time",
    "location",
    "notes",
    "status",
    "authority_level",
    "is_hard_ddl",
    "estimated_minutes",
    "actual_minutes",
)


def build_event_snapshot(event: Event) -> dict[str, Any]:
    """将 Event ORM 实体序列化为可写入 JSONB 的不可变快照。"""
    return {
        "title": event.title,
        "start_time": event.start_time.isoformat() if event.start_time else None,
        "end_time": event.end_time.isoformat() if event.end_time else None,
        "location": event.location,
        "notes": event.notes,
        "status": event.status,
        "authority_level": event.authority_level,
        "is_hard_ddl": event.is_hard_ddl,
        "estimated_minutes": event.estimated_minutes,
        "actual_minutes": event.actual_minutes,
    }


def compute_snapshot_diff(
    old_snapshot: dict[str, Any] | None,
    new_snapshot: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    """计算两个版本快照之间的确定性字段级 Diff。"""
    diff: dict[str, dict[str, Any]] = {}
    if old_snapshot is None:
        for key in TRACKED_SNAPSHOT_FIELDS:
            if new_snapshot.get(key) is not None:
                diff[key] = {"old": None, "new": new_snapshot.get(key)}
        return diff

    for key in TRACKED_SNAPSHOT_FIELDS:
        old_val = old_snapshot.get(key)
        new_val = new_snapshot.get(key)
        if old_val != new_val:
            diff[key] = {"old": old_val, "new": new_val}
    return diff


class ContentHashRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def find_and_touch(
        self,
        content_hash: str,
        *,
        owner_username: str = "admin",
    ) -> tuple[ContentHashRecord, Event] | None:
        stmt = select(ContentHashRecord).where(
            ContentHashRecord.owner_username == owner_username,
            ContentHashRecord.content_hash == content_hash,
        )
        record = (await self._session.execute(stmt)).scalar_one_or_none()
        if record is None or record.event_id is None:
            return None

        event = await self._session.get(Event, record.event_id)
        if event is None or event.owner_username != owner_username:
            return None

        record.hit_count += 1
        record.last_seen_at = datetime.now(UTC)
        await self._session.commit()
        await self._session.refresh(record)
        return record, event

    async def register_hash(
        self,
        *,
        content_hash: str,
        source_type: str,
        event_id: uuid.UUID,
        raw_preview: str,
        owner_username: str = "admin",
    ) -> ContentHashRecord:
        stmt = select(ContentHashRecord).where(
            ContentHashRecord.owner_username == owner_username,
            ContentHashRecord.content_hash == content_hash,
        )
        existing = (await self._session.execute(stmt)).scalar_one_or_none()
        if existing is not None:
            existing.event_id = event_id
            existing.hit_count += 1
            existing.last_seen_at = datetime.now(UTC)
            await self._session.commit()
            await self._session.refresh(existing)
            return existing

        record = ContentHashRecord(
            owner_username=owner_username,
            content_hash=content_hash,
            source_type=source_type,
            event_id=event_id,
            raw_preview=raw_preview[:200],
        )
        self._session.add(record)
        await self._session.commit()
        await self._session.refresh(record)
        return record


class LedgerRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def append_version(
        self,
        *,
        event: Event,
        change_type: str,
        old_snapshot: dict[str, Any] | None,
        source_text: str | None = None,
        source_object_key: str | None = None,
        actor: str = "agent",
    ) -> CommitmentLedgerVersion:
        new_snapshot = build_event_snapshot(event)
        diff = compute_snapshot_diff(old_snapshot, new_snapshot)

        entry = CommitmentLedgerVersion(
            event_id=event.id,
            version=event.version,
            change_type=change_type,
            snapshot=new_snapshot,
            diff=diff,
            source_text=source_text,
            source_object_key=source_object_key,
            actor=actor,
        )
        self._session.add(entry)
        await self._session.commit()
        await self._session.refresh(entry)
        return entry

    async def list_versions(self, event_id: uuid.UUID) -> list[CommitmentLedgerVersion]:
        stmt = (
            select(CommitmentLedgerVersion)
            .where(CommitmentLedgerVersion.event_id == event_id)
            .order_by(CommitmentLedgerVersion.version.asc())
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def get_version(
        self, event_id: uuid.UUID, version: int
    ) -> CommitmentLedgerVersion | None:
        stmt = select(CommitmentLedgerVersion).where(
            CommitmentLedgerVersion.event_id == event_id,
            CommitmentLedgerVersion.version == version,
        )
        return (await self._session.execute(stmt)).scalar_one_or_none()


class TraceRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create_trace(
        self,
        *,
        request_id: str,
        user_input_preview: str,
        content_hash: str | None,
        dedup_hit: bool,
        executed_nodes: list[str],
        node_timings_ms: dict[str, float],
        mcp_calls: list[dict[str, Any]],
        retry_count: int,
        validation_error_history: list[dict[str, Any]],
        prompt_tokens: int,
        completion_tokens: int,
        total_tokens: int,
        context_watermark_ratio: float,
        final_action: str,
        event_id: uuid.UUID | None,
        duration_ms: float,
        owner_username: str = "admin",
    ) -> AgentTrace:
        trace = AgentTrace(
            owner_username=owner_username,
            request_id=request_id,
            user_input_preview=user_input_preview[:300],
            content_hash=content_hash,
            dedup_hit=dedup_hit,
            executed_nodes=executed_nodes,
            node_timings_ms=node_timings_ms,
            mcp_calls=mcp_calls,
            retry_count=retry_count,
            validation_error_history=validation_error_history,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            context_watermark_ratio=context_watermark_ratio,
            final_action=final_action,
            event_id=event_id,
            duration_ms=duration_ms,
        )
        self._session.add(trace)
        await self._session.commit()
        await self._session.refresh(trace)
        return trace

    async def list_recent(
        self,
        limit: int = 30,
        *,
        owner_username: str | None = None,
    ) -> list[AgentTrace]:
        stmt = select(AgentTrace)
        if owner_username is not None:
            stmt = stmt.where(AgentTrace.owner_username == owner_username)
        stmt = stmt.order_by(desc(AgentTrace.created_at)).limit(limit)
        result = await self._session.execute(stmt)
        return list(result.scalars().all())