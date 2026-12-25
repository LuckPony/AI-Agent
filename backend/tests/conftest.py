from __future__ import annotations

from collections.abc import AsyncGenerator

import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.core.database import dispose_engine
from app.main import app


@pytest_asyncio.fixture(autouse=True)
async def _dispose_db_pool_after_test() -> AsyncGenerator[None, None]:
    """每个用例结束前在当前事件循环内释放 asyncpg 连接池，防止跨事件循环复用已关闭连接。"""
    yield
    await dispose_engine()


@pytest_asyncio.fixture
async def client() -> AsyncGenerator[AsyncClient, None]:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
        yield ac