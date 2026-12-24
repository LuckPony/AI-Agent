from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import StreamingResponse

from app.core.security import get_current_user
from app.services.chat_service import format_sse, stream_chat_turn

router = APIRouter(prefix="/api", tags=["chat"])

SSE_HEADERS = {
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}


@router.post("/chat/stream")
async def chat_stream(
    text: str = Form(default=""),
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
        ),
        media_type="text/event-stream",
        headers=SSE_HEADERS,
    )


@router.get("/notifications/stream")
async def notifications_stream(
    request: Request,
    current_user: str = Depends(get_current_user),
) -> StreamingResponse:
    """独立主动推送 SSE 频道（V0 阶段建立连接与心跳骨架，V2/V3 接入 Redis PubSub 推送简报/结转/审批卡）。"""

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