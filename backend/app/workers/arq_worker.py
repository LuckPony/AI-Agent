from __future__ import annotations

import asyncio
import time
import uuid
from typing import Any

from arq import create_pool
from arq.connections import RedisSettings

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.core.logging import get_logger
from app.core.notifier import RedisSSENotifier, WebPushNotifier
from app.core.redis_lock import get_redis
from app.core.storage import storage_service
from app.repositories.knowledge_repo import VoiceJobRepository
from app.services.asr_service import transcribe_audio

logger = get_logger(__name__)

_BG_TASKS: set[asyncio.Task[Any]] = set()
_sse_notifier = RedisSSENotifier()
_web_push_notifier = WebPushNotifier()


def _track_bg_task(coro: Any) -> asyncio.Task[Any]:
    task = asyncio.create_task(coro)
    _BG_TASKS.add(task)
    task.add_done_callback(_BG_TASKS.discard)
    return task


async def _send_voice_web_push(
    *,
    job_id: str,
    title: str,
    body: str,
    payload: dict[str, Any],
    target_user: str,
) -> None:
    try:
        delivered = await _web_push_notifier.send(
            event_type="voice_transcribed",
            title=title,
            body=body,
            payload=payload,
            target_user=target_user,
        )
        logger.info(
            "voice_web_push_dispatched",
            job_id=job_id,
            target_user=target_user,
            delivered=delivered,
        )
    except Exception as exc:
        logger.warning("voice_web_push_failed", job_id=job_id, error=str(exc))


async def _dispatch_voice_event(
    *,
    job_id: str,
    title: str,
    body: str,
    payload: dict[str, Any],
    target_user: str,
) -> dict[str, bool]:
    """先同步发 SSE 保证前台零延迟响应，再异步投递 Web Push 避免 APNs 耗时阻塞任务完成。"""
    sse_ok = await _sse_notifier.send(
        event_type="voice_transcribed",
        title=title,
        body=body,
        payload=payload,
        target_user=target_user,
    )
    _track_bg_task(
        _send_voice_web_push(
            job_id=job_id,
            title=title,
            body=body,
            payload=payload,
            target_user=target_user,
        )
    )
    return {"RedisSSENotifier": sse_ok, "WebPushQueued": True}


async def process_voice_job(
    job_id_str: str,
    *,
    preloaded_audio: bytes | None = None,
) -> dict[str, Any]:
    """执行单条语音转写任务：短事务标记状态 -> 释放连接调用 ASR -> 回写结果 -> 先 SSE 后异步 Web Push。"""
    t_total = time.perf_counter()
    job_uuid = uuid.UUID(job_id_str)

    # 阶段 1：短事务标记 processing，立刻释放数据库连接，避免 ASR 等待期间 idle in transaction
    async with AsyncSessionLocal() as session:
        repo = VoiceJobRepository(session)
        job = await repo.get_by_id(job_uuid)
        if job is None:
            return {"status": "missing", "job_id": job_id_str}
        job = await repo.mark_processing(job)
        object_key = job.object_key
        filename = job.filename or "voice.webm"
        content_type = job.content_type
        mode = job.mode
        event_id = str(job.event_id) if job.event_id else None
        owner_username = job.owner_username

    try:
        if preloaded_audio is not None:
            audio_bytes = preloaded_audio
            audio_source = "memory"
            download_ms = 0.0
        else:
            t_dl = time.perf_counter()
            audio_bytes = await storage_service.download_bytes(object_key)
            download_ms = round((time.perf_counter() - t_dl) * 1000, 1)
            audio_source = "minio"

        t_asr = time.perf_counter()
        transcript = await transcribe_audio(
            audio_bytes=audio_bytes,
            filename=filename,
            content_type=content_type,
        )
        asr_ms = round((time.perf_counter() - t_asr) * 1000, 1)

        # 阶段 2：新开短事务回写 completed，使 PostgreSQL updated_at 精确反映真实完成时间
        async with AsyncSessionLocal() as session:
            repo = VoiceJobRepository(session)
            job = await repo.get_by_id(job_uuid)
            if job is not None:
                await repo.mark_completed(job, transcript)

        payload: dict[str, Any] = {
            "job_id": job_id_str,
            "mode": mode,
            "event_id": event_id,
            "status": "completed",
            "transcript": transcript,
        }
        await _dispatch_voice_event(
            job_id=job_id_str,
            title="语音转写完成",
            body=transcript[:120],
            payload=payload,
            target_user=owner_username,
        )
        total_ms = round((time.perf_counter() - t_total) * 1000, 1)
        logger.info(
            "voice_job_completed",
            job_id=job_id_str,
            chars=len(transcript),
            audio_bytes=len(audio_bytes),
            audio_source=audio_source,
            download_ms=download_ms,
            asr_ms=asr_ms,
            total_ms=total_ms,
        )
        return {"status": "completed", "job_id": job_id_str, "transcript": transcript}
    except Exception as exc:
        err_msg = str(exc)
        async with AsyncSessionLocal() as session:
            repo = VoiceJobRepository(session)
            job = await repo.get_by_id(job_uuid)
            if job is not None:
                await repo.mark_failed(job, err_msg)

        await _dispatch_voice_event(
            job_id=job_id_str,
            title="语音转写失败",
            body=err_msg[:180],
            payload={
                "job_id": job_id_str,
                "mode": mode,
                "status": "failed",
                "error_message": err_msg,
            },
            target_user=owner_username,
        )
        total_ms = round((time.perf_counter() - t_total) * 1000, 1)
        logger.warning("voice_job_failed", job_id=job_id_str, total_ms=total_ms, error=err_msg)
        return {"status": "failed", "job_id": job_id_str, "error": err_msg}


async def transcribe_voice_job(ctx: dict[str, Any], job_id_str: str) -> dict[str, Any]:
    """ARQ Worker 注册任务入口。"""
    _ = ctx
    return await process_voice_job(job_id_str)


async def enqueue_voice_job(
    job_id: uuid.UUID,
    *,
    preloaded_audio: bytes | None = None,
) -> str:
    """将语音任务投递至 ARQ Redis 队列；本地/单容器未起独立 Worker 时直接复用内存音频并发起异步任务。"""
    job_id_str = str(job_id)
    try:
        redis_client = get_redis()
        worker_alive = bool(await redis_client.exists("arq:health-check"))
        if worker_alive or not settings.voice_inline_fallback:
            pool = await create_pool(RedisSettings.from_dsn(settings.redis_url))
            try:
                await pool.enqueue_job("transcribe_voice_job", job_id_str)
            finally:
                await pool.aclose()
            return "arq-redis"
    except Exception as exc:
        logger.warning("arq_enqueue_fallback_inline", job_id=job_id_str, error=str(exc))

    _track_bg_task(process_voice_job(job_id_str, preloaded_audio=preloaded_audio))
    return "inline-async-fallback"


class WorkerSettings:
    """运行 `make worker` 启动独立 ARQ 异步任务消费进程。"""

    functions = [transcribe_voice_job]
    redis_settings = RedisSettings.from_dsn(settings.redis_url)
    health_check_interval = 15
    job_timeout = 120