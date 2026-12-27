from __future__ import annotations

import hmac
import uuid
from typing import Any

import uvicorn
from mcp.server.mcpserver import MCPServer
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.repositories.knowledge_repo import ReflectionRepository
from app.services.embedding_service import embed_text

mcp = MCPServer("knowledge-mcp")


async def handle_save_event_reflection(
    *,
    event_id: str,
    summary: str,
    open_issues: list[str] | None = None,
    actual_minutes: int | None = None,
    category: str = "general",
    audio_object_key: str | None = None,
) -> dict[str, Any]:
    ev_uuid = uuid.UUID(event_id)
    issues = open_issues or []
    embed_source = f"{summary}\n遗留问题：{'；'.join(issues)}\n分类：{category}"
    embedding, embed_provider = await embed_text(embed_source)

    async with AsyncSessionLocal() as session:
        repo = ReflectionRepository(session)
        reflection, event = await repo.create_reflection(
            event_id=ev_uuid,
            summary=summary,
            open_issues=issues,
            actual_minutes=actual_minutes,
            category=category,
            embedding=embedding,
            audio_object_key=audio_object_key,
        )

    return {
        "reflection_id": str(reflection.id),
        "event_id": str(event.id),
        "event_title": event.title,
        "summary": reflection.summary,
        "open_issues": reflection.open_issues,
        "actual_minutes": reflection.actual_minutes,
        "category": reflection.category,
        "embedding_provider": embed_provider,
        "created_at": reflection.created_at.isoformat(),
    }


async def handle_search_reflections(
    *,
    query: str,
    event_id: str | None = None,
    category: str | None = None,
    days_back: int = 90,
    top_k: int = 3,
    owner_username: str | None = None,
) -> dict[str, Any]:
    query_vec, embed_provider = await embed_text(query)
    ev_uuid = uuid.UUID(event_id) if event_id else None

    async with AsyncSessionLocal() as session:
        repo = ReflectionRepository(session)
        items = await repo.search_semantic(
            query_embedding=query_vec,
            query_text=query,
            event_id=ev_uuid,
            category=category,
            days_back=days_back,
            top_k=top_k,
            owner_username=owner_username,
        )

    return {
        "query": query,
        "embedding_provider": embed_provider,
        "items": items,
    }


@mcp.tool()
async def save_event_reflection(
    event_id: str,
    summary: str,
    open_issues: list[str] | None = None,
    actual_minutes: int | None = None,
    category: str = "general",
    audio_object_key: str | None = None,
) -> dict[str, Any]:
    """写入事件后感悟复盘、遗留问题与实际耗时，自动向量化存入 pgvector 并核销日程。"""
    return await handle_save_event_reflection(
        event_id=event_id,
        summary=summary,
        open_issues=open_issues,
        actual_minutes=actual_minutes,
        category=category,
        audio_object_key=audio_object_key,
    )


@mcp.tool()
async def search_reflections(
    query: str,
    event_id: str | None = None,
    category: str | None = None,
    days_back: int = 90,
    top_k: int = 3,
    owner_username: str | None = None,
) -> dict[str, Any]:
    """按语义与元数据过滤，从 pgvector 复盘知识库中精准召回 Top-K 历史感悟与遗留问题。"""
    return await handle_search_reflections(
        query=query,
        event_id=event_id,
        category=category,
        days_back=days_back,
        top_k=top_k,
        owner_username=owner_username,
    )


class _BearerAuthMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        auth = request.headers.get("Authorization", "")
        expected = f"Bearer {settings.mcp_auth_token}"
        if not hmac.compare_digest(auth, expected):
            return JSONResponse({"detail": "Invalid MCP Bearer token"}, status_code=401)
        return await call_next(request)


def create_app():
    app = mcp.streamable_http_app(stateless_http=True)
    app.add_middleware(_BearerAuthMiddleware)
    return app


if __name__ == "__main__":
    uvicorn.run(create_app(), host="127.0.0.1", port=8002)