from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.calendar_anchor import get_now
from app.core.database import get_db
from app.core.security import get_current_user
from app.repositories.event_repo import EventRepository
from app.schemas.device import (
    DeviceLaunchRequest,
    DeviceLaunchResponse,
    DeviceProbeResponse,
    EventProbeBindingRequest,
)
from app.schemas.event import EventRead
from app.services.mcp_client import mcp_client
from app.services.tenant_integrations import resolve_user_device_config

router = APIRouter(prefix="/api", tags=["device-probe-v3c"])


@router.get("/device/probe", response_model=DeviceProbeResponse)
async def probe_device(
    log_alias: str | None = Query(default=None, max_length=64),
    tail_lines: int = Query(default=40, ge=5, le=120),
    current_user: str = Depends(get_current_user),
) -> DeviceProbeResponse:
    """经当前租户绑定的 device-probe-mcp 只读拉取 GPU/进程状态及可选注册别名的实验日志末尾。"""
    dev_cfg = await resolve_user_device_config(current_user)
    if not dev_cfg.get("configured"):
        raise HTTPException(
            status_code=400,
            detail=str(dev_cfg.get("error") or "你还没有绑定对端电脑。"),
        )

    mcp_calls: list[dict[str, Any]] = []
    status_data, status_trace = await mcp_client.probe_device_status(owner_username=current_user)
    mcp_calls.append(status_trace)

    if str(status_trace.get("status", "")).startswith("error:") and not status_data.get(
        "gpu_summary"
    ):
        target_label = str(dev_cfg.get("device_name") or dev_cfg.get("mcp_url"))
        raise HTTPException(
            status_code=502,
            detail=(
                f"未能连上你的对端电脑（{target_label}），"
                "请确认专网（Tailscale / 反向隧道）与 make mcp-device 服务在线。"
            ),
        )

    chosen_alias = (log_alias or str(dev_cfg.get("default_log_alias") or "")).strip() or None
    log_tail = ""
    has_error = False
    error_summary = ""

    if chosen_alias:
        log_data, log_trace = await mcp_client.tail_experiment_log(
            log_alias=chosen_alias,
            tail_lines=tail_lines,
            owner_username=current_user,
        )
        mcp_calls.append(log_trace)
        if log_data and not log_data.get("error"):
            log_tail = str(log_data.get("log_tail") or "")
            has_error = bool(log_data.get("has_error"))
            error_summary = str(log_data.get("error_summary") or "")
        elif str(log_trace.get("status", "")).startswith("error:"):
            error_summary = str(log_trace["status"]).removeprefix("error:")

    raw_checked = status_data.get("checked_at")
    try:
        checked_at = datetime.fromisoformat(str(raw_checked)) if raw_checked else get_now()
    except ValueError:
        checked_at = get_now()

    return DeviceProbeResponse(
        gpu_summary=str(status_data.get("gpu_summary") or "未获取到 GPU 信息"),
        active_processes=list(status_data.get("active_processes") or []),
        log_alias=chosen_alias,
        log_tail=log_tail,
        has_error=has_error,
        error_summary=error_summary,
        registered_log_aliases=list(status_data.get("registered_log_aliases") or []),
        checked_at=checked_at,
        mcp_calls=mcp_calls,
    )


@router.post("/device/launch", response_model=DeviceLaunchResponse)
async def launch_device_app(
    payload: DeviceLaunchRequest,
    current_user: str = Depends(get_current_user),
) -> DeviceLaunchResponse:
    """严格受限于 AllowedLaunchApp 枚举白名单的安全应用唤起接口（绝不执行任意 Shell）。"""
    try:
        data, trace = await mcp_client.launch_whitelisted_app(
            app=payload.app.value,
            reason=payload.reason,
            owner_username=current_user,
        )
    except ValueError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc

    if data.get("unconfigured"):
        raise HTTPException(
            status_code=400,
            detail=str(data.get("message") or "你还没有绑定对端电脑。"),
        )

    return DeviceLaunchResponse(
        app=str(data.get("app") or payload.app.value),
        launched=bool(data.get("launched")),
        message=str(data.get("message") or ""),
        mcp_call=trace,
    )


@router.patch("/events/{event_id}/probe-binding", response_model=EventRead)
async def bind_event_probe_alias(
    event_id: UUID,
    payload: EventProbeBindingRequest,
    session: AsyncSession = Depends(get_db),
    current_user: str = Depends(get_current_user),
) -> EventRead:
    """为科研/实验类事件绑定或解绑只读日志检查器别名（提醒前自动附带巡检摘要）。"""
    repo = EventRepository(session)
    ev = await repo.get_by_id(event_id, owner_username=current_user)
    if ev is None:
        raise HTTPException(status_code=404, detail="未找到指定日程。")

    alias = payload.probe_log_alias.strip() if payload.probe_log_alias else None
    updated = await repo.update_event_fields(ev, {"probe_log_alias": alias})
    return EventRead.model_validate(updated)