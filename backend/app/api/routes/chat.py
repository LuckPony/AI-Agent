from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncGenerator
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status
from fastapi.responses import StreamingResponse

from app.core.logging import get_logger
from app.core.notifier import SSE_NOTIFICATION_CHANNEL
from app.core.redis_lock import ApprovalIdempotencyError, approval_guard, get_redis
from app.core.security import get_current_user
from app.schemas.approval import ApprovalResumeRequest
from app.services.chat_service import format_sse, stream_approval_resume, stream_chat_turn

logger = get_logger(__name__)

router = APIRouter(prefix="/api", tags=["chat"])

SSE_HEADERS = {
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}


@router.post("/chat/stream")
async def chat_stream(
    text: str = Form(default=""),
    thread_id: str | None = Form(default=None),
    image: UploadFile | None = File(default=None),
    _current_user: str = Depends(get_current_user),
) -> StreamingResponse:
    if not text.strip() and image is None:
        raise HTTPException(status_code=400, detail="请至少输入文字或上传一张图片。")

    image_bytes: bytes | None = None
    image_filename: str | None = None
    image_content_type: str | None = None

    if image is not None:
        image_bytes = await image.read()
        if not image_bytes:
            raise HTTPException(status_code=400, detail="上传的图片为空。")
        image_filename = image.filename
        image_content_type = image.content_type

    return StreamingResponse(
        stream_chat_turn(
            text=text,
            image_bytes=image_bytes,
            image_filename=image_filename,
            image_content_type=image_content_type,
            thread_id=thread_id,
        ),
        media_type="text/event-stream",
        headers=SSE_HEADERS,
    )


@router.post("/chat/approvals/resume")
async def resume_approval(
    payload: ApprovalResumeRequest,
    _current_user: str = Depends(get_current_user),
) -> StreamingResponse:
    """人工审批恢复接口：严格校验 Redis 分布式幂等锁，防止弱网连点并发重复写入。"""
    if await approval_guard.is_already_processed(payload.thread_id, payload.checkpoint_id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="该审批单已处理完成，请勿重复提交。",
        )

    async def locked_generator() -> AsyncGenerator[str, None]:
        try:
            async with approval_guard.acquire(payload.thread_id, payload.checkpoint_id):
                async for frame in stream_approval_resume(
                    thread_id=payload.thread_id,
                    decision=payload.decision.value,
                    new_start_time_iso=(
                        payload.new_start_time.isoformat() if payload.new_start_time else None
                    ),
                ):
                    yield frame
                await approval_guard.mark_processed(payload.thread_id, payload.checkpoint_id)
        except ApprovalIdempotencyError as exc:
            yield format_sse("error", {"message": str(exc)})

    return StreamingResponse(
        locked_generator(),
        media_type="text/event-stream",
        headers=SSE_HEADERS,
    )


@router.get("/notifications/stream")
async def notifications_stream(
    request: Request,
    current_user: str = Depends(get_current_user),
) -> StreamingResponse:
    """主动推送长连接：订阅 Redis PubSub，将提前 10 分钟提醒与晚间结转卡片实时推至 PWA。"""

    async def event_generator() -> AsyncGenerator[str, None]:
        yield format_sse(
            "connected",
            {
                "channel": "notifications",
                "user": current_user,
                "timestamp": datetime.now(UTC).isoformat(),
            },
        )

        pubsub = None
        try:
            client = get_redis()
            pubsub = client.pubsub()
            await pubsub.subscribe(SSE_NOTIFICATION_CHANNEL)
        except Exception as exc:
            logger.warning("notifications_pubsub_fallback", error=str(exc))
            pubsub = None

        idle_seconds = 0
        try:
            while True:
                if await request.is_disconnected():
                    break

                if pubsub is not None:
                    msg = await pubsub.get_message(
                        ignore_subscribe_messages=True,
                        timeout=1.0,
                    )
                    if msg and msg.get("type") == "message":
                        raw_data = msg.get("data")
                        try:
                            parsed = json.loads(str(raw_data))
                            event_name = str(parsed.get("event_type") or "notification")
                            yield format_sse(event_name, parsed)
                            idle_seconds = 0
                            continue
                        except Exception as exc:
                            logger.warning("notifications_parse_error", error=str(exc))
                    idle_seconds += 1
                else:
                    await asyncio.sleep(1.0)
                    idle_seconds += 1

                if idle_seconds >= 25:
                    yield format_sse(
                        "heartbeat",
                        {"timestamp": datetime.now(UTC).isoformat()},
                    )
                    idle_seconds = 0
        finally:
            if pubsub is not None:
                try:
                    await pubsub.unsubscribe(SSE_NOTIFICATION_CHANNEL)
                    await pubsub.aclose()
                except Exception as exc:
                    logger.warning("notifications_pubsub_close_error", error=str(exc))

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers=SSE_HEADERS,
    )