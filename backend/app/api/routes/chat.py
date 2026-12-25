from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status
from fastapi.responses import StreamingResponse

from app.core.redis_lock import ApprovalIdempotencyError, approval_guard
from app.core.security import get_current_user
from app.schemas.approval import ApprovalResumeRequest
from app.services.chat_service import format_sse, stream_approval_resume, stream_chat_turn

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
    async def event_generator() -> AsyncGenerator[str, None]:
        yield format_sse(
            "connected",
            {
                "channel": "notifications",
                "user": current_user,
                "timestamp": datetime.now(UTC).isoformat(),
            },
        )
        while True:
            if await request.is_disconnected():
                break
            yield format_sse(
                "heartbeat",
                {"timestamp": datetime.now(UTC).isoformat()},
            )
            await asyncio.sleep(25)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers=SSE_HEADERS,
    )