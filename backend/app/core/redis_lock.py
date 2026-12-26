from __future__ import annotations

import inspect
import uuid
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from redis.asyncio import Redis

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)

_RELEASE_LUA = """
if redis.call("get", KEYS[1]) == ARGV[1] then
    return redis.call("del", KEYS[1])
else
    return 0
end
"""

_redis_client: Redis | None = None


def get_redis() -> Redis:
    global _redis_client
    if _redis_client is None:
        _redis_client = Redis.from_url(settings.redis_url, decode_responses=True)
    return _redis_client


async def close_redis() -> None:
    global _redis_client
    if _redis_client is not None:
        await _redis_client.aclose()
        _redis_client = None


async def check_redis_connection() -> bool:
    client = get_redis()
    pong = await client.ping()
    return bool(pong)


class ApprovalIdempotencyError(Exception):
    """审批并发锁冲突或该 checkpoint 已完成处理。"""


class DistributedApprovalGuard:
    """基于 Redis 的 thread_id + checkpoint_id 分布式幂等恢复锁（防连点并发重复写入）。"""

    def __init__(self, redis_client: Redis | None = None) -> None:
        self._redis = redis_client

    @property
    def client(self) -> Redis:
        return self._redis if self._redis is not None else get_redis()

    @staticmethod
    def _lock_key(thread_id: str, checkpoint_id: str) -> str:
        return f"approval:lock:{thread_id}:{checkpoint_id}"

    @staticmethod
    def _done_key(thread_id: str, checkpoint_id: str) -> str:
        return f"approval:done:{thread_id}:{checkpoint_id}"

    async def is_already_processed(self, thread_id: str, checkpoint_id: str) -> bool:
        return bool(await self.client.exists(self._done_key(thread_id, checkpoint_id)))

    async def mark_processed(
        self, thread_id: str, checkpoint_id: str, ttl_seconds: int = 86400
    ) -> None:
        await self.client.set(self._done_key(thread_id, checkpoint_id), "1", ex=ttl_seconds)

    @asynccontextmanager
    async def acquire(
        self,
        thread_id: str,
        checkpoint_id: str,
        ttl_seconds: int = 30,
    ) -> AsyncGenerator[None, None]:
        if await self.is_already_processed(thread_id, checkpoint_id):
            raise ApprovalIdempotencyError("该审批单已处理完成，请勿重复提交。")

        lock_key = self._lock_key(thread_id, checkpoint_id)
        token = uuid.uuid4().hex
        acquired = await self.client.set(lock_key, token, nx=True, ex=ttl_seconds)
        if not acquired:
            raise ApprovalIdempotencyError("该审批正在处理中，请勿连点重复提交。")

        try:
            yield
        finally:
            try:
                release_res = self.client.eval(_RELEASE_LUA, 1, lock_key, token)
                if inspect.isawaitable(release_res):
                    await release_res
            except Exception as exc:
                logger.warning("redis_lock_release_failed", lock_key=lock_key, error=str(exc))


approval_guard = DistributedApprovalGuard()