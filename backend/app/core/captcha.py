from __future__ import annotations

import base64
import hmac
import secrets
import time

from app.core.logging import get_logger
from app.core.redis_lock import get_redis

logger = get_logger(__name__)

CAPTCHA_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
CAPTCHA_LENGTH = 4
CAPTCHA_TTL_SECONDS = 180
_CAPTCHA_KEY_PREFIX = "auth:captcha:"
_RATE_KEY_PREFIX = "auth:reg_rate:"

_CHAR_COLORS = ("#1D4ED8", "#4338CA", "#0F766E", "#BE123C", "#6D28D9", "#0369A1")
_CURVE_COLORS = ("#93C5FD", "#A5B4FC", "#99F6E4", "#FECDD3")

# Redis 不可用时的进程内兜底存储（仅限单实例/离线测试）
_memory_captchas: dict[str, tuple[str, float]] = {}
_memory_rate_buckets: dict[str, tuple[int, float]] = {}


def _prune_memory_stores(now_ts: float) -> None:
    expired_captchas = [k for k, (_, exp) in _memory_captchas.items() if exp <= now_ts]
    for k in expired_captchas:
        _memory_captchas.pop(k, None)

    expired_rates = [k for k, (_, exp) in _memory_rate_buckets.items() if exp <= now_ts]
    for k in expired_rates:
        _memory_rate_buckets.pop(k, None)


def _render_svg_captcha(code: str) -> str:
    width, height = 128, 44
    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}">',
        "<defs>",
        '<linearGradient id="bg" x1="0%" y1="0%" x2="100%" y2="100%">',
        '<stop offset="0%" stop-color="#EFF6FF"/>',
        '<stop offset="100%" stop-color="#EEF2FF"/>',
        "</linearGradient>",
        "</defs>",
        f'<rect width="{width}" height="{height}" rx="10" fill="url(#bg)"/>',
    ]

    # 4 条柔和贝塞尔干扰曲线
    for i in range(4):
        x1 = secrets.randbelow(20)
        y1 = 6 + secrets.randbelow(height - 12)
        cx1 = 28 + secrets.randbelow(36)
        cy1 = 2 + secrets.randbelow(height - 4)
        cx2 = 66 + secrets.randbelow(36)
        cy2 = 2 + secrets.randbelow(height - 4)
        x2 = width - secrets.randbelow(20)
        y2 = 6 + secrets.randbelow(height - 12)
        stroke = _CURVE_COLORS[i % len(_CURVE_COLORS)]
        parts.append(
            f'<path d="M {x1} {y1} C {cx1} {cy1}, {cx2} {cy2}, {x2} {y2}" '
            f'fill="none" stroke="{stroke}" stroke-width="1.6" stroke-linecap="round" opacity="0.85"/>'
        )

    # 18 个随机干扰噪点
    for _ in range(18):
        cx = 4 + secrets.randbelow(width - 8)
        cy = 4 + secrets.randbelow(height - 8)
        r = 1 + (secrets.randbelow(2) * 0.5)
        color = _CHAR_COLORS[secrets.randbelow(len(_CHAR_COLORS))]
        parts.append(
            f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="{color}" opacity="0.22"/>'
        )

    # 4 个带随机旋转与微偏移的字符
    for idx, ch in enumerate(code):
        x = 20 + idx * 28 + (secrets.randbelow(7) - 3)
        y = 30 + (secrets.randbelow(7) - 3)
        angle = secrets.randbelow(37) - 18
        color = _CHAR_COLORS[secrets.randbelow(len(_CHAR_COLORS))]
        parts.append(
            f'<text x="{x}" y="{y}" fill="{color}" '
            f'font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" '
            f'font-size="23" font-weight="700" text-anchor="middle" '
            f'transform="rotate({angle} {x} {y})">{ch}</text>'
        )

    parts.append("</svg>")
    svg_bytes = "".join(parts).encode("utf-8")
    b64 = base64.b64encode(svg_bytes).decode("ascii")
    return f"data:image/svg+xml;base64,{b64}"


async def create_captcha() -> tuple[str, str, int, str]:
    """生成一次性图形验证码，返回 (captcha_id, image_data_url, ttl_seconds, raw_code)。"""
    code = "".join(secrets.choice(CAPTCHA_ALPHABET) for _ in range(CAPTCHA_LENGTH))
    captcha_id = secrets.token_urlsafe(16)
    image_data_url = _render_svg_captcha(code)
    key = f"{_CAPTCHA_KEY_PREFIX}{captcha_id}"

    try:
        client = get_redis()
        await client.set(key, code, ex=CAPTCHA_TTL_SECONDS)
    except Exception as exc:
        logger.warning("captcha_redis_set_fallback", error=str(exc))
        now_ts = time.monotonic()
        _prune_memory_stores(now_ts)
        _memory_captchas[captcha_id] = (code, now_ts + CAPTCHA_TTL_SECONDS)

    return captcha_id, image_data_url, CAPTCHA_TTL_SECONDS, code


async def verify_and_consume_captcha(captcha_id: str, user_code: str) -> bool:
    """一次性校验并立即销毁图形验证码（无论对错均销毁，防止重放爆破）。"""
    cid = captcha_id.strip()
    supplied = user_code.strip().upper()
    if not cid or not supplied:
        return False

    key = f"{_CAPTCHA_KEY_PREFIX}{cid}"
    expected: str | None = None

    try:
        client = get_redis()
        expected_val = await client.get(key)
        await client.delete(key)
        if expected_val is not None:
            expected = str(expected_val).strip().upper()
    except Exception as exc:
        logger.warning("captcha_redis_verify_fallback", error=str(exc))
        now_ts = time.monotonic()
        _prune_memory_stores(now_ts)
        entry = _memory_captchas.pop(cid, None)
        if entry is not None and entry[1] > now_ts:
            expected = entry[0].strip().upper()

    # 若 Redis 未命中，也检查进程内兜底字典并立即弹出
    if expected is None:
        now_ts = time.monotonic()
        entry = _memory_captchas.pop(cid, None)
        if entry is not None and entry[1] > now_ts:
            expected = entry[0].strip().upper()

    if not expected:
        return False
    return hmac.compare_digest(expected, supplied)


async def check_register_rate_limit(
    client_ip: str,
    limit: int = 10,
    window_seconds: int = 600,
) -> bool:
    """同 IP 注册频率限制：返回 True 表示允许继续，False 表示触发限流。"""
    ip_key = (client_ip or "unknown").strip() or "unknown"
    redis_key = f"{_RATE_KEY_PREFIX}{ip_key}"

    try:
        client = get_redis()
        count = int(await client.incr(redis_key))
        if count == 1:
            await client.expire(redis_key, window_seconds)
        return count <= limit
    except Exception as exc:
        logger.warning("register_rate_limit_redis_fallback", error=str(exc))
        now_ts = time.monotonic()
        _prune_memory_stores(now_ts)
        entry = _memory_rate_buckets.get(ip_key)
        if entry is None or entry[1] <= now_ts:
            _memory_rate_buckets[ip_key] = (1, now_ts + window_seconds)
            return True
        new_count = entry[0] + 1
        _memory_rate_buckets[ip_key] = (new_count, entry[1])
        return new_count <= limit
