from __future__ import annotations

import json
import time
from typing import Any

import httpx2
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from app.core.config import settings
from app.core.logging import get_logger
from app.mcp_servers.calendar_ledger_mcp import handle_get_weekly_plan
from app.mcp_servers.knowledge_mcp import (
    handle_save_event_reflection,
    handle_search_reflections,
)

logger = get_logger(__name__)


def _parse_mcp_tool_content(call_result: Any) -> Any:
    content_items = getattr(call_result, "content", None) or []
    texts: list[str] = []
    for item in content_items:
        text_val = getattr(item, "text", None)
        if isinstance(text_val, str):
            texts.append(text_val)
    merged = "\n".join(texts).strip()
    if not merged:
        return {}
    try:
        return json.loads(merged)
    except json.JSONDecodeError:
        return {"raw_text": merged}


class MCPToolClient:
    """统一 FastMCP Streamable HTTP 客户端：优先跨进程调用独立 MCP Server 并完整记录调用 Trace。"""

    async def _call_remote(
        self,
        *,
        server_url: str,
        tool_name: str,
        arguments: dict[str, Any],
    ) -> Any:
        headers = {"Authorization": f"Bearer {settings.mcp_auth_token}"}
        timeout = httpx2.Timeout(5.0, read=15.0)
        async with (
            httpx2.AsyncClient(headers=headers, timeout=timeout) as http_client,
            streamable_http_client(
                url=server_url,
                http_client=http_client,
            ) as (read_stream, write_stream),
            ClientSession(read_stream, write_stream) as session,
        ):
            await session.initialize()
            result = await session.call_tool(tool_name, arguments=arguments)
            if getattr(result, "isError", False):
                raise RuntimeError(f"MCP 工具 {tool_name} 返回错误：{result}")
            return _parse_mcp_tool_content(result)

    async def get_weekly_plan(
        self,
        *,
        week_offset: int = 0,
    ) -> tuple[dict[str, Any] | None, dict[str, Any]]:
        t0 = time.perf_counter()
        args = {"week_offset": week_offset}
        transport = "streamable-http"
        status = "ok"
        data: dict[str, Any] | None = None

        try:
            remote = await self._call_remote(
                server_url=settings.mcp_calendar_url,
                tool_name="get_weekly_plan",
                arguments=args,
            )
            data = remote if isinstance(remote, dict) else None
        except Exception as exc:
            if not settings.mcp_auto_fallback_local:
                status = f"error:{exc}"
                logger.warning("mcp_calendar_remote_failed", error=str(exc))
            else:
                transport = "inprocess-fallback"
                try:
                    data = await handle_get_weekly_plan(week_offset=week_offset)
                except Exception as inner_exc:
                    status = f"error:{inner_exc}"
                    logger.warning("mcp_calendar_fallback_failed", error=str(inner_exc))

        duration_ms = round((time.perf_counter() - t0) * 1000, 1)
        trace_entry = {
            "server": "calendar-ledger-mcp",
            "tool": "get_weekly_plan",
            "transport": transport,
            "status": status,
            "duration_ms": duration_ms,
            "args": args,
            "result_count": int(data.get("total_events", 0)) if isinstance(data, dict) else 0,
        }
        return data, trace_entry

    async def search_reflections(
        self,
        *,
        query: str,
        event_id: str | None = None,
        category: str | None = None,
        days_back: int = 90,
        top_k: int = 3,
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        t0 = time.perf_counter()
        args: dict[str, Any] = {
            "query": query,
            "days_back": days_back,
            "top_k": top_k,
        }
        if event_id:
            args["event_id"] = event_id
        if category:
            args["category"] = category

        transport = "streamable-http"
        status = "ok"
        items: list[dict[str, Any]] = []

        try:
            remote = await self._call_remote(
                server_url=settings.mcp_knowledge_url,
                tool_name="search_reflections",
                arguments=args,
            )
            if isinstance(remote, dict) and isinstance(remote.get("items"), list):
                items = remote["items"]
            elif isinstance(remote, list):
                items = remote
        except Exception as exc:
            if not settings.mcp_auto_fallback_local:
                status = f"error:{exc}"
                logger.warning("mcp_knowledge_remote_failed", error=str(exc))
            else:
                transport = "inprocess-fallback"
                try:
                    local_res = await handle_search_reflections(
                        query=query,
                        event_id=event_id,
                        category=category,
                        days_back=days_back,
                        top_k=top_k,
                    )
                    items = list(local_res.get("items") or [])
                except Exception as inner_exc:
                    status = f"error:{inner_exc}"
                    logger.warning("mcp_knowledge_fallback_failed", error=str(inner_exc))

        duration_ms = round((time.perf_counter() - t0) * 1000, 1)
        trace_entry = {
            "server": "knowledge-mcp",
            "tool": "search_reflections",
            "transport": transport,
            "status": status,
            "duration_ms": duration_ms,
            "args": {"query": query[:80], "top_k": top_k, "days_back": days_back},
            "result_count": len(items),
        }
        return items, trace_entry

    async def save_reflection(
        self,
        *,
        event_id: str,
        summary: str,
        open_issues: list[str] | None = None,
        actual_minutes: int | None = None,
        category: str = "general",
        audio_object_key: str | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        t0 = time.perf_counter()
        args: dict[str, Any] = {
            "event_id": event_id,
            "summary": summary,
            "open_issues": open_issues or [],
            "actual_minutes": actual_minutes,
            "category": category,
            "audio_object_key": audio_object_key,
        }
        transport = "streamable-http"
        status = "ok"
        result: dict[str, Any] = {}

        try:
            remote = await self._call_remote(
                server_url=settings.mcp_knowledge_url,
                tool_name="save_event_reflection",
                arguments=args,
            )
            result = remote if isinstance(remote, dict) else {"result": remote}
        except Exception as exc:
            if not settings.mcp_auto_fallback_local:
                status = f"error:{exc}"
                raise
            transport = "inprocess-fallback"
            result = await handle_save_event_reflection(
                event_id=event_id,
                summary=summary,
                open_issues=open_issues or [],
                actual_minutes=actual_minutes,
                category=category,
                audio_object_key=audio_object_key,
            )

        duration_ms = round((time.perf_counter() - t0) * 1000, 1)
        trace_entry = {
            "server": "knowledge-mcp",
            "tool": "save_event_reflection",
            "transport": transport,
            "status": status,
            "duration_ms": duration_ms,
            "args": {"event_id": event_id, "category": category, "actual_minutes": actual_minutes},
            "result_count": 1 if result else 0,
        }
        return result, trace_entry


mcp_client = MCPToolClient()