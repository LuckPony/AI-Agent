from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Any
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, WebSocket, WebSocketDisconnect, status
from fastapi.responses import FileResponse, RedirectResponse, Response, StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.calendar_anchor import get_now
from app.core.config import settings
from app.core.database import AsyncSessionLocal, get_db
from app.core.security import get_current_user
from app.core.storage import storage_service
from app.repositories.device_repo import DeviceRepository
from app.repositories.event_repo import EventRepository
from app.repositories.ledger_repo import LedgerRepository, build_event_snapshot
from app.repositories.user_repo import IntegrationRepository, UserRepository
from app.schemas.device import (
    DeviceLaunchRequest,
    DeviceLaunchResponse,
    DeviceProbeResponse,
    EventProbeBindingRequest,
)
from app.schemas.device_relay import (
    DesktopAgentReleaseResponse,
    DeviceListResponse,
    DeviceRenameRequest,
    DeviceRpcRequest,
    DeviceRpcResponse,
    DeviceUpdateResponse,
    PairApproveRequest,
    PairApproveResponse,
    PairInfoResponse,
    PairInitRequest,
    PairInitResponse,
    PairPollRequest,
    PairPollResponse,
    UserDeviceRead,
)
from app.schemas.event import EventRead
from app.services.desktop_release_service import (
    ensure_cached_release_exe,
    get_cached_release_exe,
    get_latest_desktop_release,
    stream_and_cache_release_exe,
)
from app.services.device_agent_service import (
    enrich_device_transfer_result,
    parse_temp_file_download_token,
)
from app.services.device_relay import DeviceOfflineError, device_relay
from app.services.mcp_client import mcp_client
from app.services.tenant_integrations import resolve_user_device_config

router = APIRouter(prefix="/api", tags=["device-relay-and-probe"])


# ===================== 1. Tailscale 式 2 步设备配对 =====================


@router.post("/devices/pair/init", response_model=PairInitResponse)
async def init_device_pair(
    payload: PairInitRequest,
    session: AsyncSession = Depends(get_db),
) -> PairInitResponse:
    """电脑端客户端启动时调用：生成 6 位配对短码与网页一键确认链接（5 分钟有效）。"""
    repo = DeviceRepository(session)
    req, poll_secret = await repo.create_pair_request(
        device_name=payload.device_name,
        hostname=payload.hostname,
        os_info=payload.os_info,
        ttl_minutes=5,
    )
    base = settings.frontend_base_url.rstrip("/")
    return PairInitResponse(
        code=req.code,
        poll_secret=poll_secret,
        verify_url=f"{base}/pair?code={req.code}",
        expires_at=req.expires_at,
    )


@router.get("/devices/pair/{code}", response_model=PairInfoResponse)
async def get_device_pair_info(
    code: str,
    _current_user: str = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> PairInfoResponse:
    """用户在手机/浏览器打开 /pair?code=XXXX 时查询待绑定电脑的基本信息。"""
    repo = DeviceRepository(session)
    pair = await repo.get_pair_by_code(code)
    if pair is None:
        raise HTTPException(status_code=404, detail="未找到该配对码，请核对电脑端提示。")
    return PairInfoResponse(
        code=pair.code,
        device_name=pair.device_name,
        hostname=pair.hostname,
        os_info=pair.os_info,
        status=pair.status,
        expires_at=pair.expires_at,
    )


@router.post("/devices/pair/approve", response_model=PairApproveResponse)
async def approve_device_pair(
    payload: PairApproveRequest,
    current_user: str = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> PairApproveResponse:
    """已登录用户在网页/手机点「确认绑定这台电脑」后签发单设备独立令牌。"""
    repo = DeviceRepository(session)
    try:
        device = await repo.approve_pair_request(
            code=payload.code,
            owner_username=current_user,
            custom_device_name=payload.device_name,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return PairApproveResponse(
        device_id=device.id,
        device_name=device.device_name,
        owner_username=current_user,
    )


@router.post("/devices/pair/poll", response_model=PairPollResponse)
async def poll_device_pair(
    payload: PairPollRequest,
    session: AsyncSession = Depends(get_db),
) -> PairPollResponse:
    """电脑端轮询配对结果：用户同意后一次性领取独立 device_token（领走即焚）。"""
    repo = DeviceRepository(session)
    try:
        pair_status, device, raw_token = await repo.poll_and_claim_pair(
            code=payload.code,
            poll_secret=payload.poll_secret,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc

    if pair_status == "approved" and device is not None and raw_token is not None:
        return PairPollResponse(
            status="approved",
            device_id=device.id,
            device_name=device.device_name,
            device_token=raw_token,
            owner_username=device.owner_username,
        )
    return PairPollResponse(status=pair_status)


# ===================== 2. 多设备列表 / 改名 / 吊销 / RPC =====================


@router.get("/devices", response_model=DeviceListResponse)
async def list_my_devices(
    current_user: str = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> DeviceListResponse:
    """查看当前用户绑定的全部电脑及其实时在线状态与本地白名单目录。"""
    repo = DeviceRepository(session)
    rows = await repo.list_devices(current_user)
    items: list[UserDeviceRead] = []
    for row in rows:
        live = device_relay.get_session(str(row.id))
        items.append(
            UserDeviceRead(
                id=row.id,
                device_name=row.device_name,
                hostname=row.hostname,
                os_info=row.os_info,
                is_online=live is not None,
                capabilities=live.capabilities if live else list(row.capabilities_json or []),
                allowed_dirs=live.allowed_dirs if live else list(row.allowed_dirs_json or []),
                agent_version=live.agent_version if live else None,
                last_seen_at=live.last_heartbeat_at if live else row.last_seen_at,
                created_at=row.created_at,
            )
        )
    return DeviceListResponse(devices=items)


@router.patch("/devices/{device_id}", response_model=UserDeviceRead)
async def rename_my_device(
    device_id: UUID,
    payload: DeviceRenameRequest,
    current_user: str = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> UserDeviceRead:
    repo = DeviceRepository(session)
    updated = await repo.rename_device(
        device_id,
        owner_username=current_user,
        device_name=payload.device_name,
    )
    if updated is None:
        raise HTTPException(status_code=404, detail="未找到该设备。")
    device_relay.update_session_meta(str(updated.id), device_name=updated.device_name)
    live = device_relay.get_session(str(updated.id))
    return UserDeviceRead(
        id=updated.id,
        device_name=updated.device_name,
        hostname=updated.hostname,
        os_info=updated.os_info,
        is_online=live is not None,
        capabilities=live.capabilities if live else list(updated.capabilities_json or []),
        allowed_dirs=live.allowed_dirs if live else list(updated.allowed_dirs_json or []),
        agent_version=live.agent_version if live else None,
        last_seen_at=live.last_heartbeat_at if live else updated.last_seen_at,
        created_at=updated.created_at,
    )


@router.delete("/devices/{device_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_my_device(
    device_id: UUID,
    current_user: str = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> None:
    """一键吊销设备并立即踢断其 WebSocket 长连接。"""
    repo = DeviceRepository(session)
    revoked = await repo.revoke_device(device_id, owner_username=current_user)
    if not revoked:
        raise HTTPException(status_code=404, detail="未找到该设备。")
    await device_relay.disconnect_device(str(device_id), reason="Device revoked by owner")


@router.post("/devices/{device_id}/rpc", response_model=DeviceRpcResponse)
async def call_my_device_rpc(
    device_id: UUID,
    payload: DeviceRpcRequest,
    current_user: str = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> DeviceRpcResponse:
    """向当前用户指定的在线电脑下发白名单结构化 RPC 指令。"""
    repo = DeviceRepository(session)
    dev = await repo.get_device(device_id, owner_username=current_user)
    if dev is None:
        raise HTTPException(status_code=404, detail="未找到该设备或无访问权限。")

    try:
        res = await device_relay.invoke_rpc(
            owner_username=current_user,
            device_id=str(device_id),
            tool=payload.tool.value,
            args=payload.args,
            timeout_seconds=payload.timeout_seconds,
        )
    except DeviceOfflineError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except TimeoutError as exc:
        raise HTTPException(status_code=504, detail=str(exc)) from exc

    res = await enrich_device_transfer_result(owner_username=current_user, res=res)
    return DeviceRpcResponse(
        device_id=UUID(str(res["device_id"])),
        device_name=str(res["device_name"]),
        tool=str(res["tool"]),
        ok=bool(res["ok"]),
        data=dict(res.get("data") or {}),
        error=str(res["error"]) if res.get("error") else None,
        duration_ms=float(res.get("duration_ms") or 0.0),
    )


# ===================== 2.5 桌面端安装包直链下载与一键自动更新 =====================


@router.get("/devices/transfer/download")
async def download_temp_transferred_file(
    token: str = Query(..., min_length=16),
) -> Response:
    """经同源 /api/ 下载电脑回传的临时文件（15 分钟签名过期，绕开 MinIO 公网反代）。"""
    meta = parse_temp_file_download_token(token)
    if meta is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="下载链接已过期或无效，请在电脑端重新发送。",
        )
    try:
        raw = await storage_service.download_bytes(meta["key"])
    except Exception as exc:
        raise HTTPException(
            status_code=404,
            detail="临时文件已过期清理或不存在，请重新从电脑获取。",
        ) from exc

    encoded_name = quote(meta["filename"])
    return Response(
        content=raw,
        media_type=meta["mime_type"],
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{encoded_name}",
            "Cache-Control": "no-store",
        },
    )


@router.get("/devices/agent/latest", response_model=DesktopAgentReleaseResponse)
async def get_latest_desktop_agent_release(
    refresh: bool = Query(default=False),
) -> DesktopAgentReleaseResponse:
    """获取最新桌面端 .exe 公开版本元数据（供桌面端启动自检与 PWA 下载入口读取）。"""
    info = await get_latest_desktop_release(force_refresh=refresh)
    return DesktopAgentReleaseResponse(
        available=info.available,
        version=info.version,
        tag=info.tag,
        filename=info.filename,
        size_bytes=info.size_bytes,
        sha256=info.sha256,
        published_at=info.published_at,
        notes=info.notes,
        source=info.source,
        download_path="/api/devices/agent/download",
    )


@router.get("/devices/agent/download", response_model=None)
async def download_desktop_agent_exe() -> FileResponse | RedirectResponse | StreamingResponse:
    """高速下载最新 chief-agent.exe：优先 302 跳转 OSS/CDN 直链；其次本地缓存秒下；未缓存时边拉边吐。"""
    info = await get_latest_desktop_release()
    if not info.available:
        raise HTTPException(
            status_code=404,
            detail="暂未检测到已发布的桌面端安装包，请先推送到 master 触发 GitHub Action 打包。",
        )

    # 若配置了独立 OSS/CDN/R2 最新版直链，直接 302 重定向绕开 SSH 隧道与服务器出口限速
    if info.direct_public_url:
        return RedirectResponse(
            url=info.direct_public_url,
            status_code=status.HTTP_302_FOUND,
            headers={
                "X-Agent-Version": info.version,
                "Cache-Control": "no-cache",
            },
        )

    filename = info.filename or "chief-agent.exe"
    headers = {
        "Content-Disposition": f'attachment; filename="{filename}"',
        "X-Agent-Version": info.version,
        "Cache-Control": "no-cache",
    }

    cached = get_cached_release_exe(info)
    if cached is not None:
        return FileResponse(
            path=cached,
            media_type="application/octet-stream",
            filename=filename,
            headers=headers,
        )

    if info.size_bytes and info.size_bytes > 0:
        headers["Content-Length"] = str(int(info.size_bytes))

    return StreamingResponse(
        stream_and_cache_release_exe(info),
        media_type="application/octet-stream",
        headers=headers,
    )


@router.post("/devices/{device_id}/update", response_model=DeviceUpdateResponse)
async def trigger_device_self_update(
    device_id: UUID,
    current_user: str = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> DeviceUpdateResponse:
    """向当前用户的在线电脑推送最新版本，由桌面端静默下载、校验并自动替换重启。"""
    repo = DeviceRepository(session)
    dev = await repo.get_device(device_id, owner_username=current_user)
    if dev is None:
        raise HTTPException(status_code=404, detail="未找到该设备或无访问权限。")

    info = await get_latest_desktop_release(force_refresh=True)
    if not info.available:
        raise HTTPException(status_code=404, detail="暂未找到可更新的新版本安装包。")

    try:
        # 提前预热服务端缓存，缩短桌面端拉取耗时（避免 RPC 超时）
        await ensure_cached_release_exe(info)
        res = await device_relay.invoke_rpc(
            owner_username=current_user,
            device_id=str(device_id),
            tool="self_update",
            args={
                "version": info.version,
                "tag": info.tag,
                "sha256": info.sha256,
            },
            timeout_seconds=60.0,
        )
    except DeviceOfflineError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except TimeoutError as exc:
        raise HTTPException(status_code=504, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"推送更新失败：{exc}") from exc

    data = res.get("data") or {}
    return DeviceUpdateResponse(
        device_id=dev.id,
        device_name=dev.device_name,
        target_version=info.version,
        ok=bool(res.get("ok")),
        restarting=bool(data.get("restarting")),
        message=str(data.get("message") or ("已下发更新指令" if res.get("ok") else "")),
        error=str(res["error"]) if res.get("error") else None,
    )


# ===================== 3. 电脑端出站反向 WebSocket 长连接入口 =====================


@router.websocket("/devices/ws")
async def device_agent_websocket(websocket: WebSocket) -> None:
    """电脑端守护程序主动外连入口：首帧完成 device_id + device_token 双向鉴权。"""
    await websocket.accept()
    device_id_str = ""
    try:
        auth_frame = await asyncio.wait_for(websocket.receive_json(), timeout=15.0)
        if not isinstance(auth_frame, dict) or auth_frame.get("type") != "auth":
            await websocket.close(code=4001, reason="Expected auth frame")
            return

        raw_id = str(auth_frame.get("device_id") or "").strip()
        raw_token = str(auth_frame.get("device_token") or "").strip()
        try:
            parsed_id = UUID(raw_id)
        except ValueError:
            await websocket.close(code=4001, reason="Invalid device_id")
            return

        capabilities = [
            str(x) for x in (auth_frame.get("capabilities") or []) if isinstance(x, str)
        ]
        allowed_dirs = [
            str(x) for x in (auth_frame.get("allowed_dirs") or []) if isinstance(x, str)
        ]
        hostname = str(auth_frame.get("hostname") or "")
        os_info = str(auth_frame.get("os_info") or "")
        agent_version = str(auth_frame.get("agent_version") or "").strip() or None

        async with AsyncSessionLocal() as session:
            repo = DeviceRepository(session)
            device = await repo.authenticate_device(device_id=parsed_id, raw_token=raw_token)
            if device is None:
                await websocket.close(code=4003, reason="Invalid or revoked device token")
                return
            await repo.update_device_runtime(
                device.id,
                hostname=hostname or None,
                os_info=os_info or None,
                capabilities=capabilities,
                allowed_dirs=allowed_dirs,
            )
            device_id_str = str(device.id)
            owner_username = device.owner_username
            device_name = device.device_name

        await device_relay.register_connection(
            device_id=device_id_str,
            owner_username=owner_username,
            device_name=device_name,
            websocket=websocket,
            capabilities=capabilities,
            allowed_dirs=allowed_dirs,
            agent_version=agent_version,
        )
        await websocket.send_json(
            {
                "type": "auth_ok",
                "device_id": device_id_str,
                "device_name": device_name,
                "owner_username": owner_username,
            }
        )

        while True:
            msg = await websocket.receive_json()
            if not isinstance(msg, dict):
                continue
            msg_type = str(msg.get("type") or "")
            if msg_type == "heartbeat":
                live_before = device_relay.get_session(device_id_str)
                prev_dirs = list(live_before.allowed_dirs) if live_before is not None else None
                device_relay.handle_incoming_message(device_id_str, msg)
                new_dirs = msg.get("allowed_dirs")
                if isinstance(new_dirs, list):
                    normalized_dirs = [str(x) for x in new_dirs]
                    # 仅在授权目录实际变更时写库，避免心跳周期与重连引发高频无效写入
                    if prev_dirs != normalized_dirs:
                        async with AsyncSessionLocal() as session:
                            await DeviceRepository(session).update_device_runtime(
                                UUID(device_id_str),
                                allowed_dirs=normalized_dirs,
                            )
                await websocket.send_json({"type": "heartbeat_ack"})
            else:
                device_relay.handle_incoming_message(device_id_str, msg)
    except WebSocketDisconnect:
        pass
    except TimeoutError:
        try:
            await websocket.close(code=4008, reason="Auth timeout")
        except Exception:
            pass
    except Exception:
        try:
            await websocket.close(code=1011, reason="Internal relay error")
        except Exception:
            pass
    finally:
        if device_id_str:
            device_relay.unregister_connection(device_id_str, websocket)


# ===================== 4. 兼容原有 /device/probe 与 /device/launch =====================


@router.get("/device/probe", response_model=DeviceProbeResponse)
async def probe_device(
    log_alias: str | None = Query(default=None, max_length=64),
    tail_lines: int = Query(default=40, ge=5, le=120),
    device_id: UUID | None = Query(default=None),
    session: AsyncSession = Depends(get_db),
    current_user: str = Depends(get_current_user),
) -> DeviceProbeResponse:
    """优先经当前用户在线的 WSS 桌面端拉取状态与日志；无在线桌面端时回退原 device-probe-mcp。"""
    online_session = device_relay.resolve_target_session(
        owner_username=current_user,
        device_id=str(device_id) if device_id else None,
    )
    if online_session is not None:
        mcp_calls: list[dict[str, Any]] = []
        try:
            status_res = await device_relay.invoke_rpc(
                owner_username=current_user,
                device_id=online_session.device_id,
                tool="get_system_status",
                args={},
            )
            status_data = status_res.get("data") or {}
            mcp_calls.append(
                {
                    "server": f"desktop-agent:{online_session.device_name}",
                    "tool": "get_system_status",
                    "transport": "wss-relay",
                    "status": "ok" if status_res.get("ok") else f"error:{status_res.get('error')}",
                    "duration_ms": status_res.get("duration_ms", 0.0),
                }
            )
            log_tail = ""
            has_error = False
            error_summary = ""
            if log_alias:
                log_res = await device_relay.invoke_rpc(
                    owner_username=current_user,
                    device_id=online_session.device_id,
                    tool="tail_log",
                    args={"path_or_alias": log_alias, "tail_lines": tail_lines},
                )
                mcp_calls.append(
                    {
                        "server": f"desktop-agent:{online_session.device_name}",
                        "tool": "tail_log",
                        "transport": "wss-relay",
                        "status": "ok" if log_res.get("ok") else f"error:{log_res.get('error')}",
                        "duration_ms": log_res.get("duration_ms", 0.0),
                    }
                )
                if log_res.get("ok"):
                    ld = log_res.get("data") or {}
                    log_tail = str(ld.get("log_tail") or "")
                    has_error = bool(ld.get("has_error"))
                    error_summary = str(ld.get("error_summary") or "")
                else:
                    error_summary = str(log_res.get("error") or "")

            return DeviceProbeResponse(
                gpu_summary=str(status_data.get("gpu_summary") or "未获取到显卡状态"),
                active_processes=list(status_data.get("active_processes") or []),
                log_alias=log_alias,
                log_tail=log_tail,
                has_error=has_error,
                error_summary=error_summary,
                registered_log_aliases=list(status_data.get("allowed_dirs") or []),
                checked_at=get_now(),
                mcp_calls=mcp_calls,
            )
        except (DeviceOfflineError, TimeoutError) as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    if device_id is not None:
        raise HTTPException(
            status_code=503,
            detail="指定的电脑当前不在线或不属于当前账号。",
        )

    dev_cfg = await resolve_user_device_config(current_user)
    if not dev_cfg.get("configured"):
        raise HTTPException(
            status_code=503,
            detail=str(
                dev_cfg.get("error")
                or "你还没有在线的电脑客户端，请在电脑端运行 chief-agent.exe 完成绑定。"
            ),
        )

    # 无在线 WSS 桌面端时兼容旧版 device-probe-mcp（严格传递当前租户）
    mcp_calls = []
    status_data, status_trace = await mcp_client.probe_device_status(
        owner_username=current_user
    )
    mcp_calls.append(status_trace)

    user_default_alias = ""
    user = await UserRepository(session).get_by_username(current_user)
    if user is not None:
        dev_int = await IntegrationRepository(session).get_by_provider(user.id, "device_probe")
        if dev_int is not None and dev_int.is_enabled:
            user_default_alias = str((dev_int.config_json or {}).get("default_log_alias") or "")

    fallback_alias = (
        settings.device_default_log_alias if current_user == settings.admin_username else ""
    )
    chosen_alias = (log_alias or user_default_alias or fallback_alias).strip() or None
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
        if log_data:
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
    device_id: UUID | None = Query(default=None),
    current_user: str = Depends(get_current_user),
) -> DeviceLaunchResponse:
    """优先经当前用户在线的 WSS 桌面端安全唤起白名单应用（如向日葵）；无在线端则回退旧 MCP。"""
    online_session = device_relay.resolve_target_session(
        owner_username=current_user,
        device_id=str(device_id) if device_id else None,
    )
    if online_session is not None:
        try:
            res = await device_relay.invoke_rpc(
                owner_username=current_user,
                device_id=online_session.device_id,
                tool="launch_app",
                args={"app": payload.app.value, "reason": payload.reason},
            )
            data = res.get("data") or {}
            trace = {
                "server": f"desktop-agent:{online_session.device_name}",
                "tool": "launch_app",
                "transport": "wss-relay",
                "status": "ok" if res.get("ok") else f"error:{res.get('error')}",
                "duration_ms": res.get("duration_ms", 0.0),
            }
            if not res.get("ok"):
                raise HTTPException(status_code=403, detail=str(res.get("error") or "启动失败"))
            return DeviceLaunchResponse(
                app=str(data.get("app") or payload.app.value),
                launched=bool(data.get("launched")),
                message=str(data.get("message") or ""),
                mcp_call=trace,
            )
        except (DeviceOfflineError, TimeoutError) as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    if device_id is not None:
        raise HTTPException(
            status_code=503,
            detail="指定的电脑当前不在线或不属于当前账号。",
        )

    dev_cfg = await resolve_user_device_config(current_user)
    if not dev_cfg.get("configured"):
        raise HTTPException(
            status_code=503,
            detail=str(
                dev_cfg.get("error")
                or "你还没有在线的电脑客户端，请在电脑端运行 chief-agent.exe 完成绑定。"
            ),
        )

    try:
        data, trace = await mcp_client.launch_whitelisted_app(
            app=payload.app.value,
            reason=payload.reason,
            owner_username=current_user,
        )
    except ValueError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc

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
    """为日程事件绑定或解绑只读设备日志别名（提醒前自动附带状态摘要）。"""
    repo = EventRepository(session)
    ev = await repo.get_by_id(event_id, owner_username=current_user)
    if ev is None:
        raise HTTPException(status_code=404, detail="未找到指定日程。")

    alias = payload.probe_log_alias.strip() if payload.probe_log_alias else None
    old_snap = build_event_snapshot(ev)
    updated = await repo.update_event_fields(ev, {"probe_log_alias": alias})
    await LedgerRepository(session).append_version(
        event=updated,
        change_type="update",
        old_snapshot=old_snap,
        source_text=f"绑定设备日志别名：{alias or '已解绑'}",
        actor=current_user,
    )
    return EventRead.model_validate(updated)