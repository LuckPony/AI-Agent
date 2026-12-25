from __future__ import annotations

import hashlib
import re

import tiktoken

from app.core.config import settings

_WHITESPACE_RE = re.compile(r"\s+")


def normalize_text_for_hash(text: str) -> str:
    """标准化文本空白符，避免因首尾空格或换行差异绕过防重。"""
    return _WHITESPACE_RE.sub(" ", (text or "").strip())


def compute_content_hash(user_text: str, image_bytes: bytes | None = None) -> str:
    """计算入口内容的确定性 SHA-256 哈希（同时覆盖纯文本、纯图片与图文混合）。"""
    hasher = hashlib.sha256()
    normalized = normalize_text_for_hash(user_text)
    hasher.update(b"text:")
    hasher.update(normalized.encode("utf-8"))
    if image_bytes:
        hasher.update(b"|image:")
        hasher.update(hashlib.sha256(image_bytes).digest())
    return hasher.hexdigest()


def count_tokens(text: str) -> int:
    try:
        enc = tiktoken.get_encoding("cl100k_base")
        return len(enc.encode(text or ""))
    except Exception:
        return max(1, len(text or "") // 2)


def compute_watermark_ratio(total_tokens: int) -> float:
    window = max(1, settings.llm_context_window)
    return round(total_tokens / window, 4)