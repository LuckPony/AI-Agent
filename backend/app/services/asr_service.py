from __future__ import annotations

import asyncio
import time
from pathlib import Path

import httpx

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)

_MIME_EXT_MAP: dict[str, str] = {
    "audio/mp4": ".m4a",
    "audio/x-m4a": ".m4a",
    "audio/m4a": ".m4a",
    "audio/aac": ".m4a",
    "audio/webm": ".webm",
    "video/webm": ".webm",
    "audio/ogg": ".ogg",
    "audio/opus": ".ogg",
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
    "audio/mpeg": ".mp3",
    "audio/mp3": ".mp3",
}

_EXT_MIME_MAP: dict[str, str] = {
    ".m4a": "audio/mp4",
    ".mp4": "audio/mp4",
    ".aac": "audio/aac",
    ".webm": "audio/webm",
    ".ogg": "audio/ogg",
    ".wav": "audio/wav",
    ".mp3": "audio/mpeg",
}

_RETRYABLE_STATUS_CODES = {429, 502, 503, 504}
_ASR_TIMEOUT = httpx.Timeout(20.0, connect=6.0)
_ASR_LIMITS = httpx.Limits(max_keepalive_connections=8, max_connections=16, keepalive_expiry=60.0)

_asr_client: httpx.AsyncClient | None = None
_asr_client_loop: asyncio.AbstractEventLoop | None = None


def normalize_audio_meta(filename: str | None, content_type: str | None) -> tuple[str, str]:
    """剥离 ; codecs=... 参数并按真实 MIME 修正扩展名，避免 iOS audio/mp4 被误标为 .webm。"""
    raw_mime = (content_type or "").split(";", maxsplit=1)[0].strip().lower()
    raw_name = Path((filename or "").strip() or "voice").name
    stem = Path(raw_name).stem or "voice"
    current_ext = Path(raw_name).suffix.lower()

    if raw_mime in _MIME_EXT_MAP:
        clean_mime = "audio/mp4" if raw_mime in {"audio/x-m4a", "audio/m4a"} else raw_mime
        if clean_mime == "video/webm":
            clean_mime = "audio/webm"
        return f"{stem}{_MIME_EXT_MAP[raw_mime]}", clean_mime

    if current_ext in _EXT_MIME_MAP:
        return f"{stem}{current_ext}", _EXT_MIME_MAP[current_ext]

    return f"{stem}.webm", "audio/webm"


def _get_asr_client() -> httpx.AsyncClient:
    """复用持久 HTTP 连接池，省去每次语音转写的 TCP/TLS 握手开销（兼容测试多事件循环）。"""
    global _asr_client, _asr_client_loop
    loop = asyncio.get_running_loop()
    if _asr_client is None or _asr_client.is_closed or _asr_client_loop is not loop:
        _asr_client = httpx.AsyncClient(timeout=_ASR_TIMEOUT, limits=_ASR_LIMITS)
        _asr_client_loop = loop
    return _asr_client


async def close_asr_client() -> None:
    global _asr_client, _asr_client_loop
    if _asr_client is not None and not _asr_client.is_closed:
        await _asr_client.aclose()
    _asr_client = None
    _asr_client_loop = None


def _friendly_asr_http_error(status_code: int, detail: str) -> str:
    if status_code == 401:
        return "语音识别密钥无效或已过期，请联系管理员检查配置。"
    if status_code == 402:
        return "语音识别账户余额不足，请充值后再试。"
    if status_code == 429:
        return "语音识别服务当前较繁忙，请稍后再试或改用文字输入。"
    if status_code in {502, 503, 504}:
        return "语音识别服务暂时波动，请稍后重试。"
    _ = detail
    return f"语音转写服务返回异常（HTTP {status_code}），请重试。"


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
    clean_filename, clean_mime = normalize_audio_meta(filename, content_type)
    form_data: dict[str, str] = {"model": model}
    language = settings.asr_language.strip()
    if language:
        form_data["language"] = language

    client = _get_asr_client()
    max_attempts = 2
    resp: httpx.Response | None = None
    last_exc: Exception | None = None

    for attempt in range(1, max_attempts + 1):
        t0 = time.perf_counter()
        try:
            resp = await client.post(
                endpoint_url,
                headers={"Authorization": f"Bearer {api_key}"},
                data=form_data,
                files={"file": (clean_filename, audio_bytes, clean_mime)},
            )
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            last_exc = exc
            asr_ms = round((time.perf_counter() - t0) * 1000, 1)
            logger.warning(
                "asr_request_error",
                attempt=attempt,
                asr_ms=asr_ms,
                error=str(exc),
                audio_bytes=len(audio_bytes),
                content_type=clean_mime,
            )
            if attempt < max_attempts:
                await asyncio.sleep(0.35)
                continue
            if isinstance(exc, httpx.TimeoutException):
                raise RuntimeError("语音识别服务响应超时，请重试或改用文字输入。") from exc
            raise RuntimeError("连接语音识别服务失败，请稍后再试。") from exc

        asr_ms = round((time.perf_counter() - t0) * 1000, 1)
        if resp.status_code == 200:
            logger.info(
                "asr_completed",
                model=model,
                attempt=attempt,
                asr_ms=asr_ms,
                audio_bytes=len(audio_bytes),
                filename=clean_filename,
                content_type=clean_mime,
            )
            break

        detail = resp.text[:300]
        logger.warning(
            "asr_request_failed",
            attempt=attempt,
            status_code=resp.status_code,
            asr_ms=asr_ms,
            detail=detail,
        )
        if resp.status_code in _RETRYABLE_STATUS_CODES and attempt < max_attempts:
            await asyncio.sleep(0.4)
            continue
        raise RuntimeError(_friendly_asr_http_error(resp.status_code, detail))

    if resp is None:
        raise RuntimeError("语音识别请求未完成，请稍后重试。") from last_exc

    data = resp.json()
    transcript = str(data.get("text") or "").strip()
    if not transcript:
        raise RuntimeError("语音转写结果为空，请重试并靠近麦克风清晰说话。")
    return transcript