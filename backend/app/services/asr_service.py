from __future__ import annotations

import httpx

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)


def resolve_asr_connection() -> tuple[str, str, str]:
    """优先读取 .env 中独立的 ASR_* 配置；指定 ASR_BASE_URL 时严禁回退泄露 LLM_API_KEY。"""
    asr_base = settings.asr_base_url.strip()
    asr_key = settings.asr_api_key.strip()
    model = settings.asr_model.strip() or "whisper-1"

    if asr_base:
        if not asr_key:
            raise RuntimeError("已在 .env 配置 ASR_BASE_URL，请同时配置对应的 ASR_API_KEY。")
        base_url = asr_base.rstrip("/")
        api_key = asr_key
    else:
        base_url = settings.llm_base_url.strip().rstrip("/")
        api_key = asr_key or settings.llm_api_key.strip()
        if not api_key or not base_url:
            raise RuntimeError("未配置 ASR_API_KEY（或 LLM_API_KEY），无法调用云端语音转写服务。")

    endpoint_url = (
        base_url if base_url.endswith("/audio/transcriptions") else f"{base_url}/audio/transcriptions"
    )
    return endpoint_url, api_key, model


async def transcribe_audio(
    *,
    audio_bytes: bytes,
    filename: str = "voice.webm",
    content_type: str = "audio/webm",
) -> str:
    """调用 OpenAI 兼容 /audio/transcriptions（Whisper / SenseVoice 等）执行语音转写。"""
    endpoint_url, api_key, model = resolve_asr_connection()
    form_data: dict[str, str] = {"model": model}
    language = settings.asr_language.strip()
    if language:
        form_data["language"] = language

    async with httpx.AsyncClient(timeout=45.0) as client:
        resp = await client.post(
            endpoint_url,
            headers={"Authorization": f"Bearer {api_key}"},
            data=form_data,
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