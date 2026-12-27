from __future__ import annotations

import hmac
import uuid
from datetime import datetime
from typing import Any

import uvicorn
from mcp.server.mcpserver import MCPServer
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app.core.calendar_anchor import get_now
from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.repositories.event_repo import EventRepository
from app.repositories.ledger_repo import LedgerRepository
from app.schemas.event import EventRead
from app.services.calendar_service import assemble_weekly_plan, get_sunday_week_bounds

mcp = MCPServer("calendar-ledger-mcp")


async def handle_get_weekly_plan(
    week_offset: int = 0,
    owner_username: str | None = None,
) -> dict[str, Any]:
    now = get_now()
    _, _, start_dt, end_dt = get_sunday_week_bounds(now, week_offset)
    target_owner = owner_username or "admin"
    async with AsyncSessionLocal() as session:
        repo = EventRepository(session)
        scheduled = await repo.list_events_in_range(
            start_dt, end_dt, owner_username=target_owner
        )
        unscheduled = await repo.list_unscheduled_active(
            limit=30, owner_username=target_owner
        )
    plan = assemble_weekly_plan(
        scheduled_events=[EventRead.model_validate(r) for r in scheduled],
        unscheduled_events=[EventRead.model_validate(r) for r in unscheduled],
        now=now,
        week_offset=week_offset,
    )
    return plan.model_dump(mode="json")


async def handle_check_time_conflicts(
    start_time_iso: str,
    end_time_iso: str,
    exclude_event_id: str | None = None,
    owner_username: str | None = None,
) -> dict[str, Any]:
    start_dt = datetime.fromisoformat(start_time_iso)
    end_dt = datetime.fromisoformat(end_time_iso)
    exclude_uuid = uuid.UUID(exclude_event_id) if exclude_event_id else None
    async with AsyncSessionLocal() as session:
        repo = EventRepository(session)
        overlaps = await repo.find_overlapping_events(
            start_dt,
            end_dt,
            exclude_event_id=exclude_uuid,
            owner_username=owner_username or settings.admin_username,
        )
    return {
        "conflict_count": len(overlaps),
        "conflicts": [EventRead.model_validate(r).model_dump(mode="json") for r in overlaps],
    }


async def handle_get_event_ledger(
    event_id: str,
    owner_username: str | None = None,
) -> dict[str, Any]:
    ev_uuid = uuid.UUID(event_id)
    async with AsyncSessionLocal() as session:
        if owner_username:
            ev = await EventRepository(session).get_by_id(ev_uuid, owner_username=owner_username)
            if ev is None:
                return {"event_id": event_id, "version_count": 0, "versions": []}
        ledger_repo = LedgerRepository(session)
        versions = await ledger_repo.list_versions(ev_uuid)
    return {
        "event_id": event_id,
        "version_count": len(versions),
        "versions": [
            {
                "version": v.version,
                "change_type": v.change_type,
                "diff": v.diff,
                "actor": v.actor,
                "source_text": v.source_text,
                "created_at": v.created_at.isoformat(),
            }
            for v in versions
        ],
    }


@mcp.tool()
async def get_weekly_plan(
    week_offset: int = 0,
    owner_username: str | None = None,
) -> dict[str, Any]:
    """获取指定周（周日~周六）完整周计划图谱及未排期灵活待办。"""
    return await handle_get_weekly_plan(week_offset=week_offset, owner_username=owner_username)


@mcp.tool()
async def check_time_conflicts(
    start_time_iso: str,
    end_time_iso: str,
    exclude_event_id: str | None = None,
) -> dict[str, Any]:
    """基于 PostgreSQL 确定性区间重叠 SQL 检查冲突日程。"""
    return await handle_check_time_conflicts(
        start_time_iso=start_time_iso,
        end_time_iso=end_time_iso,
        exclude_event_id=exclude_event_id,
    )


@mcp.tool()
async def get_event_ledger(event_id: str) -> dict[str, Any]:
    """查询指定事项的 Commitment Ledger 历史版本轨迹（v1 -> v2 -> v3）。"""
    return await handle_get_event_ledger(event_id=event_id)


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
    uvicorn.run(create_app(), host="127.0.0.1", port=8001)