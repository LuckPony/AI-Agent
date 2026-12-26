from __future__ import annotations

import re
import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.calendar_anchor import get_now
from app.models.event import Event
from app.models.knowledge import EventReflection, VoiceJob
from app.repositories.event_repo import EventRepository
from app.repositories.ledger_repo import LedgerRepository, build_event_snapshot

_TOKEN_SPLIT = re.compile(r"[\w\u4e00-\u9fff]+")


def _extract_keywords(text: str) -> list[str]:
    tokens: list[str] = []
    for part in _TOKEN_SPLIT.findall(text.lower()):
        if len(part) >= 2:
            tokens.append(part)
            if len(part) >= 4:
                for idx in range(len(part) - 1):
                    tokens.append(part[idx : idx + 2])
    return list(dict.fromkeys(tokens))[:24]


class ReflectionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create_reflection(
        self,
        *,
        event_id: uuid.UUID,
        summary: str,
        open_issues: list[str],
        actual_minutes: int | None,
        category: str,
        embedding: list[float],
        audio_object_key: str | None = None,
        actor: str = "user",
    ) -> tuple[EventReflection, Event]:
        event_repo = EventRepository(self._session)
        ledger_repo = LedgerRepository(self._session)

        event = await event_repo.get_by_id(event_id)
        if event is None:
            raise ValueError(f"未找到事件 ID: {event_id}")

        cleaned_issues = [item.strip() for item in open_issues if item.strip()]
        reflection = EventReflection(
            event_id=event.id,
            summary=summary.strip(),
            open_issues=cleaned_issues,
            actual_minutes=actual_minutes,
            category=category.strip() or "general",
            audio_object_key=audio_object_key,
            embedding=embedding,
        )
        self._session.add(reflection)
        await self._session.commit()
        await self._session.refresh(reflection)

        # 顺手回填实际耗时并自动核销已完成状态，同时记入承诺账本
        updates: dict[str, Any] = {}
        if actual_minutes is not None:
            updates["actual_minutes"] = actual_minutes
        if event.status in {"pending", "in_progress", "blocked"}:
            updates["status"] = "done"

        if updates:
            old_snap = build_event_snapshot(event)
            event = await event_repo.update_event_fields(event, updates)
            await ledger_repo.append_version(
                event=event,
                change_type="reflect",
                old_snapshot=old_snap,
                source_text=f"记录复盘：{summary.strip()[:120]}",
                source_object_key=audio_object_key or event.image_object_key,
                actor=actor,
            )

        return reflection, event

    async def list_by_event(self, event_id: uuid.UUID) -> list[EventReflection]:
        stmt = (
            select(EventReflection)
            .where(EventReflection.event_id == event_id)
            .order_by(desc(EventReflection.created_at))
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def search_semantic(
        self,
        *,
        query_embedding: list[float],
        query_text: str,
        event_id: uuid.UUID | None = None,
        category: str | None = None,
        days_back: int = 90,
        top_k: int = 3,
        owner_username: str | None = None,
    ) -> list[dict[str, Any]]:
        """pgvector 余弦相似度 + 元数据硬过滤 + 关键词混合加权检索。"""
        cutoff = get_now() - timedelta(days=days_back)
        distance_col = EventReflection.embedding.cosine_distance(query_embedding).label("distance")

        stmt = (
            select(EventReflection, Event, distance_col)
            .join(Event, Event.id == EventReflection.event_id)
            .where(
                EventReflection.embedding.is_not(None),
                EventReflection.created_at >= cutoff,
            )
        )
        if owner_username is not None:
            stmt = stmt.where(Event.owner_username == owner_username)
        if event_id is not None:
            stmt = stmt.where(EventReflection.event_id == event_id)
        if category:
            stmt = stmt.where(EventReflection.category == category)

        stmt = stmt.order_by(distance_col).limit(max(top_k * 3, 10))
        rows = (await self._session.execute(stmt)).all()

        keywords = _extract_keywords(query_text)
        scored: list[dict[str, Any]] = []
        for reflection, event, dist in rows:
            cosine_sim = max(0.0, 1.0 - float(dist if dist is not None else 1.0))
            corpus = (
                f"{event.title} {reflection.summary} "
                f"{' '.join(reflection.open_issues)} {reflection.category}"
            ).lower()
            hits = sum(1 for kw in keywords if kw in corpus)
            kw_bonus = min(0.25, hits * 0.05)
            final_score = round(min(1.0, cosine_sim + kw_bonus), 4)

            scored.append(
                {
                    "reflection_id": str(reflection.id),
                    "event_id": str(reflection.event_id),
                    "event_title": event.title,
                    "summary": reflection.summary,
                    "open_issues": list(reflection.open_issues or []),
                    "actual_minutes": reflection.actual_minutes,
                    "estimated_minutes": event.estimated_minutes,
                    "category": reflection.category,
                    "score": final_score,
                    "created_at": reflection.created_at.isoformat(),
                }
            )

        scored.sort(key=lambda item: float(item["score"]), reverse=True)
        return scored[:top_k]


class VoiceJobRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create_job(
        self,
        *,
        object_key: str,
        filename: str | None,
        content_type: str,
        mode: str = "chat",
        event_id: uuid.UUID | None = None,
        owner_username: str = "admin",
    ) -> VoiceJob:
        job = VoiceJob(
            owner_username=owner_username,
            object_key=object_key,
            filename=filename,
            content_type=content_type,
            mode=mode,
            event_id=event_id,
            status="queued",
        )
        self._session.add(job)
        await self._session.commit()
        await self._session.refresh(job)
        return job

    async def get_by_id(
        self,
        job_id: uuid.UUID,
        *,
        owner_username: str | None = None,
    ) -> VoiceJob | None:
        job = await self._session.get(VoiceJob, job_id)
        if job is not None and owner_username is not None and job.owner_username != owner_username:
            return None
        return job

    async def mark_processing(self, job: VoiceJob) -> VoiceJob:
        job.status = "processing"
        await self._session.commit()
        await self._session.refresh(job)
        return job

    async def mark_completed(self, job: VoiceJob, transcript: str) -> VoiceJob:
        job.status = "completed"
        job.transcript = transcript
        job.error_message = None
        await self._session.commit()
        await self._session.refresh(job)
        return job

    async def mark_failed(self, job: VoiceJob, error_message: str) -> VoiceJob:
        job.status = "failed"
        job.error_message = error_message[:1000]
        await self._session.commit()
        await self._session.refresh(job)
        return job