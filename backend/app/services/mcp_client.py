from __future__ import annotations

import json
import time
from collections.abc import Awaitable, Callable
from typing import Any

import httpx2
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from app.core.config import settings
from app.core.logging import get_logger
from app.mcp_servers.calendar_ledger_mcp import (
    handle_get_event_ledger,
    handle_get_weekly_plan,
)
from app.mcp_servers.device_probe_mcp import (
    handle_launch_whitelisted_app,
    handle_probe_device_status,
    handle_tail_experiment_log,
)
from app.mcp_servers.knowledge_mcp import (
    handle_save_event_reflection,
    handle_search_reflections,
)
from app.mcp_servers.workspace_mcp import (
    handle_fetch_github_commits,
    handle_fetch_notion_pages,
    handle_scan_local_docs,
    handle_scan_local_git_commits,
)
from app.services.tenant_integrations import resolve_user_device_config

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
    """统一 MCP 2.x Streamable HTTP 客户端：跨进程调用 4 组独立 MCP Server 并完整记录 Trace。"""

    async def _call_remote(
        self,
        *,
        server_url: str,
        tool_name: str,
        arguments: dict[str, Any],
        auth_token: str | None = None,
    ) -> Any:
        token = settings.mcp_auth_token if auth_token is None else auth_token
        headers = {"Authorization": f"Bearer {token}"} if token else {}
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

    async def _invoke_with_fallback(
        self,
        *,
        server_name: str,
        server_url: str,
        tool_name: str,
        arguments: dict[str, Any],
        fallback_fn: Callable[[], Awaitable[dict[str, Any]]],
        count_key: str = "items",
        auth_token: str | None = None,
        allow_local_fallback: bool | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        t0 = time.perf_counter()
        transport = "streamable-http"
        status = "ok"
        data: dict[str, Any] = {}
        use_fallback = (
            settings.mcp_auto_fallback_local
            if allow_local_fallback is None
            else allow_local_fallback
        )

        try:
            remote = await self._call_remote(
                server_url=server_url,
                tool_name=tool_name,
                arguments=arguments,
                auth_token=auth_token,
            )
            data = remote if isinstance(remote, dict) else {"items": remote}
        except Exception as exc:
            if not use_fallback:
                status = f"error:{exc}"
                logger.warning("mcp_remote_failed", server=server_name, tool=tool_name, error=str(exc))
            else:
                transport = "inprocess-fallback"
                try:
                    data = await fallback_fn()
                except Exception as inner_exc:
                    status = f"error:{inner_exc}"
                    logger.warning(
                        "mcp_fallback_failed",
                        server=server_name,
                        tool=tool_name,
                        error=str(inner_exc),
                    )

        duration_ms = round((time.perf_counter() - t0) * 1000, 1)
        val = data.get(count_key)
        result_count = len(val) if isinstance(val, list) else int(val or 0) if isinstance(val, int) else 0
        trace_entry = {
            "server": server_name,
            "tool": tool_name,
            "transport": transport,
            "status": status,
            "duration_ms": duration_ms,
            "args": arguments,
            "result_count": result_count,
        }
        return data, trace_entry

    async def get_weekly_plan(
        self,
        *,
        week_offset: int = 0,
        owner_username: str | None = None,
    ) -> tuple[dict[str, Any] | None, dict[str, Any]]:
        args: dict[str, Any] = {"week_offset": week_offset}
        if owner_username is not None:
            args["owner_username"] = owner_username
        data, trace = await self._invoke_with_fallback(
            server_name="calendar-ledger-mcp",
            server_url=settings.mcp_calendar_url,
            tool_name="get_weekly_plan",
            arguments=args,
            fallback_fn=lambda: handle_get_weekly_plan(
                week_offset=week_offset, owner_username=owner_username
            ),
            count_key="total_events",
        )
        return (data if data else None), trace

    async def get_event_ledger(
        self,
        *,
        event_id: str,
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        data, trace = await self._invoke_with_fallback(
            server_name="calendar-ledger-mcp",
            server_url=settings.mcp_calendar_url,
            tool_name="get_event_ledger",
            arguments={"event_id": event_id},
            fallback_fn=lambda: handle_get_event_ledger(event_id=event_id),
            count_key="versions",
        )
        return list(data.get("versions") or []), trace

    async def search_reflections(
        self,
        *,
        query: str,
        event_id: str | None = None,
        category: str | None = None,
        days_back: int = 90,
        top_k: int = 3,
        owner_username: str | None = None,
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        args: dict[str, Any] = {
            "query": query,
            "days_back": days_back,
            "top_k": top_k,
        }
        if event_id:
            args["event_id"] = event_id
        if category:
            args["category"] = category
        if owner_username is not None:
            args["owner_username"] = owner_username

        data, trace = await self._invoke_with_fallback(
            server_name="knowledge-mcp",
            server_url=settings.mcp_knowledge_url,
            tool_name="search_reflections",
            arguments=args,
            fallback_fn=lambda: handle_search_reflections(
                query=query,
                event_id=event_id,
                category=category,
                days_back=days_back,
                top_k=top_k,
                owner_username=owner_username,
            ),
            count_key="items",
        )
        return list(data.get("items") or []), trace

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

    async def fetch_github_commits(
        self,
        *,
        repo: str = "",
        since_days: int = 7,
        max_items: int = 15,
        owner_username: str = "",
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        return await self._invoke_with_fallback(
            server_name="workspace-mcp",
            server_url=settings.mcp_workspace_url,
            tool_name="fetch_github_commits",
            arguments={
                "repo": repo,
                "since_days": since_days,
                "max_items": max_items,
                "owner_username": owner_username,
            },
            fallback_fn=lambda: handle_fetch_github_commits(
                repo=repo,
                since_days=since_days,
                max_items=max_items,
                owner_username=owner_username,
            ),
            count_key="items",
        )

    async def scan_local_git_commits(
        self,
        *,
        since_days: int = 7,
        max_items: int = 15,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        return await self._invoke_with_fallback(
            server_name="workspace-mcp",
            server_url=settings.mcp_workspace_url,
            tool_name="scan_local_git_commits",
            arguments={"since_days": since_days, "max_items": max_items},
            fallback_fn=lambda: handle_scan_local_git_commits(
                since_days=since_days, max_items=max_items
            ),
            count_key="items",
        )

    async def fetch_notion_pages(
        self,
        *,
        query: str = "",
        max_items: int = 10,
        owner_username: str = "",
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        return await self._invoke_with_fallback(
            server_name="workspace-mcp",
            server_url=settings.mcp_workspace_url,
            tool_name="fetch_notion_pages",
            arguments={"query": query, "max_items": max_items, "owner_username": owner_username},
            fallback_fn=lambda: handle_fetch_notion_pages(
                query=query, max_items=max_items, owner_username=owner_username
            ),
            count_key="items",
        )

    async def scan_local_docs(
        self,
        *,
        since_days: int = 7,
        max_items: int = 10,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        return await self._invoke_with_fallback(
            server_name="workspace-mcp",
            server_url=settings.mcp_workspace_url,
            tool_name="scan_local_docs",
            arguments={"since_days": since_days, "max_items": max_items},
            fallback_fn=lambda: handle_scan_local_docs(since_days=since_days, max_items=max_items),
            count_key="items",
        )

    async def probe_device_status(
        self,
        *,
        owner_username: str = "",
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        cfg = await resolve_user_device_config(owner_username)
        if not cfg.get("configured"):
            err_msg = str(cfg.get("error") or "尚未绑定对端电脑。")
            return (
                {"error": err_msg, "unconfigured": True},
                {
                    "server": "device-probe-mcp",
                    "tool": "probe_device_status",
                    "transport": "unconfigured",
                    "status": f"error:{err_msg}",
                    "duration_ms": 0.0,
                    "args": {},
                    "result_count": 0,
                },
            )
        return await self._invoke_with_fallback(
            server_name="device-probe-mcp",
            server_url=str(cfg["mcp_url"]),
            tool_name="probe_device_status",
            arguments={},
            fallback_fn=handle_probe_device_status,
            count_key="active_processes",
            auth_token=str(cfg.get("auth_token") or ""),
            allow_local_fallback=bool(cfg.get("allow_local_fallback")),
        )

    async def tail_experiment_log(
        self,
        *,
        log_alias: str,
        tail_lines: int = 40,
        owner_username: str = "",
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        cfg = await resolve_user_device_config(owner_username)
        if not cfg.get("configured"):
            err_msg = str(cfg.get("error") or "尚未绑定对端电脑。")
            return (
                {"error": err_msg, "unconfigured": True},
                {
                    "server": "device-probe-mcp",
                    "tool": "tail_experiment_log",
                    "transport": "unconfigured",
                    "status": f"error:{err_msg}",
                    "duration_ms": 0.0,
                    "args": {"log_alias": log_alias, "tail_lines": tail_lines},
                    "result_count": 0,
                },
            )
        return await self._invoke_with_fallback(
            server_name="device-probe-mcp",
            server_url=str(cfg["mcp_url"]),
            tool_name="tail_experiment_log",
            arguments={"log_alias": log_alias, "tail_lines": tail_lines},
            fallback_fn=lambda: handle_tail_experiment_log(
                log_alias=log_alias, tail_lines=tail_lines
            ),
            count_key="line_count",
            auth_token=str(cfg.get("auth_token") or ""),
            allow_local_fallback=bool(cfg.get("allow_local_fallback")),
        )

    async def launch_whitelisted_app(
        self,
        *,
        app: str,
        reason: str,
        owner_username: str = "",
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        t0 = time.perf_counter()
        args = {"app": app, "reason": reason}
        cfg = await resolve_user_device_config(owner_username)
        if not cfg.get("configured"):
            err_msg = str(cfg.get("error") or "尚未绑定对端电脑。")
            return (
                {"app": app, "launched": False, "message": err_msg, "unconfigured": True},
                {
                    "server": "device-probe-mcp",
                    "tool": "launch_whitelisted_app",
                    "transport": "unconfigured",
                    "status": f"error:{err_msg}",
                    "duration_ms": 0.0,
                    "args": args,
                    "result_count": 0,
                },
            )

        transport = "streamable-http"
        status = "ok"
        use_fallback = bool(cfg.get("allow_local_fallback"))
        try:
            remote = await self._call_remote(
                server_url=str(cfg["mcp_url"]),
                tool_name="launch_whitelisted_app",
                arguments=args,
                auth_token=str(cfg.get("auth_token") or ""),
            )
            data = remote if isinstance(remote, dict) else {"result": remote}
        except ValueError:
            raise
        except Exception as exc:
            if not use_fallback:
                status = f"error:{exc}"
                target_label = str(cfg.get("device_name") or cfg.get("mcp_url"))
                data = {
                    "app": app,
                    "launched": False,
                    "message": (
                        f"未能连上你的对端电脑（{target_label}），"
                        "请检查对端电脑网络与 make mcp-device 服务是否在线。"
                    ),
                }
                logger.warning(
                    "device_launch_remote_failed",
                    owner=owner_username,
                    error=str(exc),
                )
            else:
                transport = "inprocess-fallback"
                data = await handle_launch_whitelisted_app(app=app, reason=reason)

        duration_ms = round((time.perf_counter() - t0) * 1000, 1)
        trace_entry = {
            "server": "device-probe-mcp",
            "tool": "launch_whitelisted_app",
            "transport": transport,
            "status": status,
            "duration_ms": duration_ms,
            "args": args,
            "result_count": 1 if data.get("launched") else 0,
        }
        return data, trace_entry


mcp_client = MCPToolClient()