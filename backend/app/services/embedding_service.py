from __future__ import annotations

import hashlib
import math
import re

import httpx

from app.core.config import settings
from app.core.logging import get_logger
from app.models.knowledge import EMBEDDING_VECTOR_DIM

logger = get_logger(__name__)

_CLEAN_RE = re.compile(r"\s+")


def _l2_normalize(vec: list[float]) -> list[float]:
    norm = math.sqrt(sum(v * v for v in vec))
    if norm <= 1e-12:
        return vec
    return [v / norm for v in vec]


def _align_dimension(vec: list[float], target_dim: int = EMBEDDING_VECTOR_DIM) -> list[float]:
    """将不同供应商返回的不同维度（如 1024/1536/3072）统一对齐到 pgvector 列维度并做 L2 归一化。"""
    if len(vec) == target_dim:
        return _l2_normalize(vec)
    if len(vec) > target_dim:
        return _l2_normalize(vec[:target_dim])
    return _l2_normalize(vec + [0.0] * (target_dim - len(vec)))


def compute_deterministic_embedding(
    text: str,
    dim: int = EMBEDDING_VECTOR_DIM,
) -> list[float]:
    """离线/无 Embedding API 兜底：基于字符 n-gram（1-gram + 2-gram + 3-gram）的确定性局部语义哈希向量。"""
    normalized = _CLEAN_RE.sub("", text.strip().lower())
    vec = [0.0] * dim
    if not normalized:
        return vec

    features: list[tuple[str, float]] = []
    for ch in normalized:
        features.append((f"c1:{ch}", 0.6))
    for i in range(len(normalized) - 1):
        features.append((f"c2:{normalized[i : i + 2]}", 1.4))
    for i in range(len(normalized) - 2):
        features.append((f"c3:{normalized[i : i + 3]}", 1.8))

    for feat, weight in features:
        digest = hashlib.sha256(feat.encode("utf-8")).digest()
        bucket = int.from_bytes(digest[:4], "big") % dim
        sign = 1.0 if (digest[4] & 1) == 0 else -1.0
        vec[bucket] += sign * weight

    return _l2_normalize(vec)


async def embed_text(text: str) -> tuple[list[float], str]:
    """优先调用云端 OpenAI 兼容 /embeddings 接口；若未配置或供应商不支持则自动降级至确定性本地向量。"""
    cleaned = text.strip()
    if not cleaned:
        return [0.0] * EMBEDDING_VECTOR_DIM, "empty"

    embed_base = settings.embedding_base_url.strip()
    embed_key = settings.embedding_api_key.strip()
    if embed_base:
        if not embed_key:
            logger.warning("embedding_base_url_missing_api_key_fallback")
            return (
                compute_deterministic_embedding(cleaned, EMBEDDING_VECTOR_DIM),
                "local-ngram-hash",
            )
        base_url = embed_base.rstrip("/")
        api_key = embed_key
    else:
        base_url = settings.llm_base_url.strip().rstrip("/")
        api_key = embed_key or settings.llm_api_key.strip()

    endpoint_url = base_url if base_url.endswith("/embeddings") else f"{base_url}/embeddings"

    if api_key and base_url:
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(
                    endpoint_url,
                    headers={"Authorization": f"Bearer {api_key}"},
                    json={
                        "model": settings.embedding_model,
                        "input": cleaned[:6000],
                    },
                )
            if resp.status_code == 200:
                payload = resp.json()
                raw_vec = payload["data"][0]["embedding"]
                if isinstance(raw_vec, list) and raw_vec:
                    aligned = _align_dimension([float(x) for x in raw_vec], EMBEDDING_VECTOR_DIM)
                    return aligned, f"cloud:{settings.embedding_model}"
            logger.warning(
                "cloud_embedding_fallback",
                status_code=resp.status_code,
                model=settings.embedding_model,
            )
        except Exception as exc:
            logger.warning("cloud_embedding_exception_fallback", error=str(exc))

    return compute_deterministic_embedding(cleaned, EMBEDDING_VECTOR_DIM), "local-ngram-hash"