from __future__ import annotations

import httpx

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)


async def transcribe_audio(
    *,
    audio_bytes: bytes,
    filename: str = "voice.webm",
    content_type: str = "audio/webm",
) -> str:
    """调用 OpenAI 兼容 /audio/transcriptions（Whisper / 讯飞 / 阿里云兼容端点）执行语音转写。"""
    api_key = (settings.asr_api_key or settings.llm_api_key).strip()
    base_url = (settings.asr_base_url or settings.llm_base_url).rstrip("/")

    if not api_key or not base_url:
        raise RuntimeError("未配置 ASR_API_KEY 或 LLM_API_KEY，无法调用云端语音转写服务。")

    async with httpx.AsyncClient(timeout=45.0) as client:
        resp = await client.post(
            f"{base_url}/audio/transcriptions",
            headers={"Authorization": f"Bearer {api_key}"},
            data={
                "model": settings.asr_model,
                "language": "zh",
            },
            files={
                "file": (filename or "voice.webm", audio_bytes, content_type or "audio/webm"),
            },
        )

    if resp.status_code != 200:
        detail = resp.text[:300]
        logger.warning("asr_request_failed", status_code=resp.status_code, detail=detail)
        raise RuntimeError(f"语音转写服务返回 HTTP {resp.status_code}：{detail}")

    data = resp.json()
    transcript = str(data.get("text") or "").strip()
    if not transcript:
        raise RuntimeError("语音转写结果为空，请重试并靠近麦克风清晰说话。")
    return transcript