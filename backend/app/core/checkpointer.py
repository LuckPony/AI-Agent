from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Sequence
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import Checkpoint, CheckpointMetadata, CheckpointTuple
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)


def get_sync_postgres_dsn() -> str:
    """将 SQLAlchemy 的 postgresql+asyncpg:// 转换为 psycopg 标准 postgresql:// 连接串。"""
    url = settings.database_url
    if url.startswith("postgresql+asyncpg://"):
        return url.replace("postgresql+asyncpg://", "postgresql://", 1)
    if url.startswith("postgresql+psycopg://"):
        return url.replace("postgresql+psycopg://", "postgresql://", 1)
    return url


class AsyncThreadPostgresSaver(PostgresSaver):
    """官方 langgraph-checkpoint-postgres 的全平台异步适配层。

    为什么这么设计：Windows 默认 ProactorEventLoop 与 psycopg3 原生异步模式不兼容，
    通过 asyncio.to_thread 包装官方 PostgresSaver 的同步池调用，既使用 100% 官方表结构与序列化，
    又确保在 Windows 本地开发与 Linux Docker 生产环境中零报错、非阻塞运行。
    """

    async def aget_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        return await asyncio.to_thread(self.get_tuple, config)

    async def alist(
        self,
        config: RunnableConfig | None,
        *,
        filter: dict[str, Any] | None = None,
        before: RunnableConfig | None = None,
        limit: int | None = None,
    ) -> AsyncIterator[CheckpointTuple]:
        items = await asyncio.to_thread(
            lambda: list(self.list(config, filter=filter, before=before, limit=limit))
        )
        for item in items:
            yield item

    async def aput(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: Any,
    ) -> RunnableConfig:
        return await asyncio.to_thread(
            self.put,
            config,
            checkpoint,
            metadata,
            new_versions,
        )

    async def aput_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        await asyncio.to_thread(self.put_writes, config, writes, task_id, task_path)


_pool: ConnectionPool[Any] | None = None
_saver: AsyncThreadPostgresSaver | None = None


def _init_sync() -> tuple[ConnectionPool[Any], AsyncThreadPostgresSaver]:
    dsn = get_sync_postgres_dsn()
    pool: ConnectionPool[Any] = ConnectionPool(
        conninfo=dsn,
        max_size=10,
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
        open=True,
    )
    saver = AsyncThreadPostgresSaver(pool)
    saver.setup()
    return pool, saver


async def init_checkpointer() -> AsyncThreadPostgresSaver:
    global _pool, _saver
    if _saver is not None:
        return _saver
    _pool, _saver = await asyncio.to_thread(_init_sync)
    logger.info("postgres_checkpointer_ready")
    return _saver


def get_checkpointer() -> AsyncThreadPostgresSaver | None:
    return _saver


async def close_checkpointer() -> None:
    global _pool, _saver
    if _pool is not None:
        pool_to_close = _pool
        _pool = None
        _saver = None
        await asyncio.to_thread(pool_to_close.close)
        logger.info("postgres_checkpointer_closed")