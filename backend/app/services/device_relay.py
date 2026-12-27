from __future__ import annotations

import asyncio
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from fastapi import WebSocket

from app.core.logging import get_logger

logger = get_logger(__name__)


class DeviceOfflineError(RuntimeError):
    """目标设备当前未在线或连接已中断。"""


@dataclass
class OnlineDeviceSession:
    device_id: str
    owner_username: str
    device_name: str
    websocket: WebSocket
    capabilities: list[str] = field(default_factory=list)
    allowed_dirs: list[str] = field(default_factory=list)
    agent_version: str | None = None
    connected_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    last_heartbeat_at: datetime = field(default_factory=lambda: datetime.now(UTC))


class DeviceRelayManager:
    """多租户出站反向长连接中继中心：云端不直连用户电脑，由电脑主动连入 WSS 接受结构化 RPC。"""

    def __init__(self) -> None:
        self._sessions: dict[str, OnlineDeviceSession] = {}
        self._pending_rpcs: dict[str, tuple[str, asyncio.Future[dict[str, Any]]]] = {}

    async def register_connection(
        self,
        *,
        device_id: str,
        owner_username: str,
        device_name: str,
        websocket: WebSocket,
        capabilities: list[str] | None = None,
        allowed_dirs: list[str] | None = None,
        agent_version: str | None = None,
    ) -> OnlineDeviceSession:
        existing = self._sessions.get(device_id)
        if existing is not None and existing.websocket is not websocket:
            try:
                await existing.websocket.close(code=4009, reason="Replaced by new connection")
            except Exception:
                pass
            self._fail_pending_for_device(device_id, "设备重新建立了连接，请重试。")

        session = OnlineDeviceSession(
            device_id=device_id,
            owner_username=owner_username,
            device_name=device_name,
            websocket=websocket,
            capabilities=list(capabilities or []),
            allowed_dirs=list(allowed_dirs or []),
            agent_version=agent_version,
        )
        self._sessions[device_id] = session
        logger.info(
            "device_ws_connected",
            device_id=device_id,
            owner=owner_username,
            device_name=device_name,
        )
        return session

    def unregister_connection(self, device_id: str, websocket: WebSocket | None = None) -> None:
        current = self._sessions.get(device_id)
        if current is None:
            return
        if websocket is not None and current.websocket is not websocket:
            return
        self._sessions.pop(device_id, None)
        self._fail_pending_for_device(device_id, "对端电脑连接已断开。")
        logger.info("device_ws_disconnected", device_id=device_id, owner=current.owner_username)

    def _fail_pending_for_device(self, device_id: str, reason: str) -> None:
        to_remove = [
            req_id
            for req_id, (dev_id, _) in self._pending_rpcs.items()
            if dev_id == device_id
        ]
        for req_id in to_remove:
            _, fut = self._pending_rpcs.pop(req_id)
            if not fut.done():
                fut.set_exception(DeviceOfflineError(reason))

    def is_online(self, device_id: str) -> bool:
        return device_id in self._sessions

    def get_session(self, device_id: str) -> OnlineDeviceSession | None:
        return self._sessions.get(device_id)

    def list_online_for_owner(self, owner_username: str) -> list[OnlineDeviceSession]:
        sessions = [
            s for s in self._sessions.values() if s.owner_username == owner_username
        ]
        sessions.sort(key=lambda s: s.last_heartbeat_at, reverse=True)
        return sessions

    def resolve_target_session(
        self,
        *,
        owner_username: str,
        device_id: str | None = None,
        device_name_hint: str | None = None,
    ) -> OnlineDeviceSession | None:
        if device_id:
            session = self._sessions.get(device_id)
            if session is not None and session.owner_username == owner_username:
                return session
            return None

        owned = self.list_online_for_owner(owner_username)
        if not owned:
            return None
        if device_name_hint:
            hint = device_name_hint.strip().lower()
            for s in owned:
                if hint and (hint in s.device_name.lower() or s.device_name.lower() in hint):
                    return s
        return owned[0]

    def update_session_meta(
        self,
        device_id: str,
        *,
        device_name: str | None = None,
        capabilities: list[str] | None = None,
        allowed_dirs: list[str] | None = None,
        agent_version: str | None = None,
    ) -> None:
        session = self._sessions.get(device_id)
        if session is None:
            return
        session.last_heartbeat_at = datetime.now(UTC)
        if device_name is not None:
            session.device_name = device_name
        if capabilities is not None:
            session.capabilities = list(capabilities)
        if allowed_dirs is not None:
            session.allowed_dirs = list(allowed_dirs)
        if agent_version is not None:
            session.agent_version = agent_version

    def handle_incoming_message(self, device_id: str, message: dict[str, Any]) -> None:
        session = self._sessions.get(device_id)
        if session is not None:
            session.last_heartbeat_at = datetime.now(UTC)

        msg_type = str(message.get("type") or "")
        if msg_type == "heartbeat":
            new_dirs = (
                [str(x) for x in message["allowed_dirs"]]
                if isinstance(message.get("allowed_dirs"), list)
                else None
            )
            new_ver = (
                str(message["agent_version"]).strip()
                if isinstance(message.get("agent_version"), str)
                and message["agent_version"].strip()
                else None
            )
            if new_dirs is not None or new_ver is not None:
                self.update_session_meta(
                    device_id,
                    allowed_dirs=new_dirs,
                    agent_version=new_ver,
                )
            return

        if msg_type == "rpc_response":
            req_id = str(message.get("request_id") or "")
            entry = self._pending_rpcs.get(req_id)
            if entry is None:
                return
            expected_device_id, fut = entry
            if expected_device_id != device_id:
                logger.warning(
                    "device_rpc_response_mismatch",
                    req_id=req_id,
                    expected_device_id=expected_device_id,
                    actual_device_id=device_id,
                )
                return
            self._pending_rpcs.pop(req_id, None)
            if not fut.done():
                fut.set_result(
                    {
                        "ok": bool(message.get("ok")),
                        "data": message.get("data") if isinstance(message.get("data"), dict) else {},
                        "error": str(message["error"]) if message.get("error") else None,
                    }
                )

    async def disconnect_device(self, device_id: str, reason: str = "Device revoked") -> None:
        session = self._sessions.pop(device_id, None)
        self._fail_pending_for_device(device_id, reason)
        if session is not None:
            try:
                await session.websocket.close(code=4003, reason=reason)
            except Exception:
                pass

    async def invoke_rpc(
        self,
        *,
        owner_username: str,
        tool: str,
        args: dict[str, Any],
        device_id: str | None = None,
        device_name_hint: str | None = None,
        timeout_seconds: float = 20.0,
    ) -> dict[str, Any]:
        session = self.resolve_target_session(
            owner_username=owner_username,
            device_id=device_id,
            device_name_hint=device_name_hint,
        )
        if session is None:
            raise DeviceOfflineError("你的电脑客户端当前未在线，请先在电脑上打开「AI 首席幕僚桌面端」。")

        req_id = uuid.uuid4().hex
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[dict[str, Any]] = loop.create_future()
        self._pending_rpcs[req_id] = (session.device_id, fut)

        t0 = time.perf_counter()
        try:
            await session.websocket.send_json(
                {
                    "type": "rpc_request",
                    "request_id": req_id,
                    "tool": tool,
                    "args": args,
                }
            )
            result = await asyncio.wait_for(fut, timeout=timeout_seconds)
            duration_ms = round((time.perf_counter() - t0) * 1000, 1)
            return {
                "device_id": session.device_id,
                "device_name": session.device_name,
                "tool": tool,
                "ok": bool(result.get("ok")),
                "data": result.get("data") or {},
                "error": result.get("error"),
                "duration_ms": duration_ms,
            }
        except TimeoutError as exc:
            self._pending_rpcs.pop(req_id, None)
            raise TimeoutError(f"对端电脑「{session.device_name}」响应超时（>{timeout_seconds:.0f}s）。") from exc
        except DeviceOfflineError:
            self._pending_rpcs.pop(req_id, None)
            raise
        except Exception as exc:
            self._pending_rpcs.pop(req_id, None)
            self.unregister_connection(session.device_id, session.websocket)
            raise DeviceOfflineError(f"向电脑「{session.device_name}」下发指令失败：{exc}") from exc


device_relay = DeviceRelayManager()