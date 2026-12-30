from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import get_current_user
from app.core.storage import storage_service
from app.models.knowledge import VoiceJob
from app.repositories.event_repo import EventRepository
from app.repositories.knowledge_repo import ReflectionRepository, VoiceJobRepository
from app.schemas.knowledge import (
    KnowledgeRecallItem,
    KnowledgeSearchRequest,
    KnowledgeSearchResponse,
    ReflectionCreateRequest,
    ReflectionListResponse,
    ReflectionRead,
    VoiceJobRead,
)
from app.services.asr_service import normalize_audio_meta
from app.services.mcp_client import mcp_client
from app.workers.arq_worker import enqueue_voice_job

router = APIRouter(prefix="/api", tags=["knowledge-voice-v3a"])


@router.post("/events/{event_id}/reflections", response_model=ReflectionRead)
async def create_event_reflection(
    event_id: UUID,
    payload: ReflectionCreateRequest,
    session: AsyncSession = Depends(get_db),
    current_user: str = Depends(get_current_user),
) -> ReflectionRead:
    """记录事件后感悟复盘与实际耗时：通过 knowledge-mcp 向量化写入 pgvector 并回填日程状态。"""
    if await EventRepository(session).get_by_id(event_id, owner_username=current_user) is None:
        raise HTTPException(status_code=404, detail="未找到指定日程事件。")
    if payload.audio_object_key:
        owned_voice = await session.scalar(
            select(VoiceJob.id).where(
                VoiceJob.object_key == payload.audio_object_key,
                VoiceJob.owner_username == current_user,
            )
        )
        if owned_voice is None:
            raise HTTPException(
                status_code=403,
                detail="无权关联该语音附件（仅可关联当前账号上传的语音文件）。",
            )
    try:
        result, _ = await mcp_client.save_reflection(
            event_id=str(event_id),
            summary=payload.summary,
            open_issues=payload.open_issues,
            actual_minutes=payload.actual_minutes,
            category=payload.category,
            audio_object_key=payload.audio_object_key,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    repo = ReflectionRepository(session)
    rows = await repo.list_by_event(event_id)
    for row in rows:
        if str(row.id) == str(result.get("reflection_id")):
            return ReflectionRead.model_validate(row)
    if rows:
        return ReflectionRead.model_validate(rows[0])
    raise HTTPException(status_code=500, detail="复盘保存成功但读取记录失败。")


@router.get("/events/{event_id}/reflections", response_model=ReflectionListResponse)
async def list_event_reflections(
    event_id: UUID,
    session: AsyncSession = Depends(get_db),
    current_user: str = Depends(get_current_user),
) -> ReflectionListResponse:
    if await EventRepository(session).get_by_id(event_id, owner_username=current_user) is None:
        raise HTTPException(status_code=404, detail="未找到指定日程事件。")
    repo = ReflectionRepository(session)
    rows = await repo.list_by_event(event_id)
    return ReflectionListResponse(
        event_id=event_id,
        reflections=[ReflectionRead.model_validate(r) for r in rows],
    )


@router.post("/knowledge/search", response_model=KnowledgeSearchResponse)
async def search_knowledge_reflections(
    payload: KnowledgeSearchRequest,
    current_user: str = Depends(get_current_user),
) -> KnowledgeSearchResponse:
    """经 knowledge-mcp 执行 pgvector 语义检索（SQL 层已按 Event.owner_username 严格隔离）。"""
    items, trace_entry = await mcp_client.search_reflections(
        query=payload.query,
        event_id=str(payload.event_id) if payload.event_id else None,
        category=payload.category,
        days_back=payload.days_back,
        top_k=payload.top_k,
        owner_username=current_user,
    )
    return KnowledgeSearchResponse(
        query=payload.query,
        items=[KnowledgeRecallItem.model_validate(item) for item in items[: payload.top_k]],
        mcp_call=trace_entry,
    )


@router.post("/voice/upload", response_model=VoiceJobRead)
async def upload_voice_note(
    audio: UploadFile = File(...),
    mode: str = Form(default="chat"),
    event_id: UUID | None = Form(default=None),
    session: AsyncSession = Depends(get_db),
    current_user: str = Depends(get_current_user),
) -> VoiceJobRead:
    """上传语音文件至 MinIO 并投递至 ARQ 异步队列执行 ASR 转写（零阻塞主 SSE 流）。"""
    if event_id is not None:
        if await EventRepository(session).get_by_id(event_id, owner_username=current_user) is None:
            raise HTTPException(status_code=404, detail="未找到指定日程事件。")
    audio_bytes = await audio.read()
    if not audio_bytes:
        raise HTTPException(status_code=400, detail="上传的语音文件为空。")
    if len(audio_bytes) > 25 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="语音文件不能超过 25MB。")

    filename, content_type = normalize_audio_meta(audio.filename, audio.content_type)
    object_key = await storage_service.upload_bytes(
        data=audio_bytes,
        content_type=content_type,
        filename=filename,
        prefix="voice-notes",
    )

    repo = VoiceJobRepository(session)
    job = await repo.create_job(
        object_key=object_key,
        filename=filename,
        content_type=content_type,
        mode=mode,
        event_id=event_id,
        owner_username=current_user,
    )
    dispatch_mode = await enqueue_voice_job(job.id, preloaded_audio=audio_bytes)
    read_model = VoiceJobRead.model_validate(job)
    read_model.dispatch_mode = dispatch_mode
    return read_model


@router.get("/voice/jobs/{job_id}", response_model=VoiceJobRead)
async def get_voice_job_status(
    job_id: UUID,
    session: AsyncSession = Depends(get_db),
    current_user: str = Depends(get_current_user),
) -> VoiceJobRead:
    repo = VoiceJobRepository(session)
    job = await repo.get_by_id(job_id, owner_username=current_user)
    if job is None:
        raise HTTPException(status_code=404, detail="未找到指定的语音转写任务。")
    return VoiceJobRead.model_validate(job)