from __future__ import annotations

import asyncio
import uuid
from typing import Any

from arq import create_pool
from arq.connections import RedisSettings

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.core.logging import get_logger
from app.core.notifier import notifier
from app.core.redis_lock import get_redis
from app.core.storage import storage_service
from app.repositories.knowledge_repo import VoiceJobRepository
from app.services.asr_service import transcribe_audio

logger = get_logger(__name__)

_BG_TASKS: set[asyncio.Task[Any]] = set()


async def process_voice_job(job_id_str: str) -> dict[str, Any]:
    """执行单条语音转写任务：从 MinIO 拉取音频 -> 云端 ASR 转写 -> 回写状态 -> 经 SSE 通知 PWA。"""
    job_uuid = uuid.UUID(job_id_str)
    async with AsyncSessionLocal() as session:
        repo = VoiceJobRepository(session)
        job = await repo.get_by_id(job_uuid)
        if job is None:
            return {"status": "missing", "job_id": job_id_str}

        job = await repo.mark_processing(job)
        try:
            audio_bytes = await storage_service.download_bytes(job.object_key)
            transcript = await transcribe_audio(
                audio_bytes=audio_bytes,
                filename=job.filename or "voice.webm",
                content_type=job.content_type,
            )
            job = await repo.mark_completed(job, transcript)
            await notifier.dispatch(
                event_type="voice_transcribed",
                title="语音转写完成",
                body=transcript[:120],
                payload={
                    "job_id": str(job.id),
                    "mode": job.mode,
                    "event_id": str(job.event_id) if job.event_id else None,
                    "status": "completed",
                    "transcript": transcript,
                },
                target_user=job.owner_username,
            )
            logger.info("voice_job_completed", job_id=job_id_str, chars=len(transcript))
            return {"status": "completed", "job_id": job_id_str, "transcript": transcript}
        except Exception as exc:
            err_msg = str(exc)
            await repo.mark_failed(job, err_msg)
            await notifier.dispatch(
                event_type="voice_transcribed",
                title="语音转写失败",
                body=err_msg[:180],
                payload={
                    "job_id": str(job.id),
                    "mode": job.mode,
                    "status": "failed",
                    "error_message": err_msg,
                },
                target_user=job.owner_username,
            )
            logger.warning("voice_job_failed", job_id=job_id_str, error=err_msg)
            return {"status": "failed", "job_id": job_id_str, "error": err_msg}


async def transcribe_voice_job(ctx: dict[str, Any], job_id_str: str) -> dict[str, Any]:
    """ARQ Worker 注册任务入口。"""
    _ = ctx
    return await process_voice_job(job_id_str)


async def enqueue_voice_job(job_id: uuid.UUID) -> str:
    """将语音任务投递至 ARQ Redis 队列；若本地未起独立 Worker 进程且开启兜底，则平滑降级为后台异步协程。"""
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

    task = asyncio.create_task(process_voice_job(job_id_str))
    _BG_TASKS.add(task)
    task.add_done_callback(_BG_TASKS.discard)
    return "inline-async-fallback"


class WorkerSettings:
    """运行 `make worker` 启动独立 ARQ 异步任务消费进程。"""

    functions = [transcribe_voice_job]
    redis_settings = RedisSettings.from_dsn(settings.redis_url)
    health_check_interval = 15
    job_timeout = 120