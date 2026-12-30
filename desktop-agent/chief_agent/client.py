from __future__ import annotations

import asyncio
import json
import threading
import time
import webbrowser
from collections.abc import Callable
from typing import Any

import httpx
import websockets

from chief_agent import __version__
from chief_agent.config import AgentConfig, get_host_metadata
from chief_agent.tools import ALL_CAPABILITIES, execute_tool

StatusCallback = Callable[[str, str], None]
NotifyCallback = Callable[[str, str], None]
ExitCallback = Callable[[], None]


class DesktopAgentRuntime:
    """后台异步运行时：负责设备配对、WSS 反向长连接保活与云端 RPC 分发。"""

    def __init__(
        self,
        config: AgentConfig,
        *,
        on_status: StatusCallback | None = None,
        on_notify: NotifyCallback | None = None,
        on_update_exit: ExitCallback | None = None,
    ) -> None:
        self.config = config
        self._on_status = on_status
        self._on_notify = on_notify
        self._on_update_exit = on_update_exit
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._stop_event: asyncio.Event | None = None
        self._reconnect_event: asyncio.Event | None = None
        self._pairing_task: asyncio.Task[None] | None = None
        self.status = "unbound"
        self.status_detail = "尚未绑定账号"

    def _emit_status(self, status: str, detail: str) -> None:
        self.status = status
        self.status_detail = detail
        if self._on_status:
            self._on_status(status, detail)

    def _emit_notify(self, title: str, message: str) -> None:
        if self._on_notify:
            self._on_notify(title, message)

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._run_loop, name="chief-agent-ws", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        if self._loop and self._stop_event:
            self._loop.call_soon_threadsafe(self._stop_event.set)
        if self._loop and self._reconnect_event:
            self._loop.call_soon_threadsafe(self._reconnect_event.set)

    def trigger_reconnect(self) -> None:
        if self._loop and self._reconnect_event:
            self._loop.call_soon_threadsafe(self._reconnect_event.set)

    def trigger_pairing(self, *, reset_existing: bool = True) -> None:
        if self._loop:
            self._loop.call_soon_threadsafe(self._schedule_pairing, reset_existing)

    def _schedule_pairing(self, reset_existing: bool = False) -> None:
        if reset_existing and self.config.is_paired:
            # 切换/重绑账号时立即切断旧账号的长连接，避免旧账号在配对窗口期继续下发 RPC
            self.config.device_id = ""
            self.config.device_token = ""
            self.config.owner_username = ""
            self.config.save()
            if self._reconnect_event:
                self._reconnect_event.set()
        if self._pairing_task and not self._pairing_task.done():
            self._pairing_task.cancel()
        self._pairing_task = asyncio.create_task(self._pair_flow())

    def _run_loop(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        self._stop_event = asyncio.Event()
        self._reconnect_event = asyncio.Event()
        try:
            loop.run_until_complete(self._main_loop())
        finally:
            loop.close()

    def _build_ws_url(self) -> str:
        base = self.config.normalized_server_url()
        if base.startswith("https://"):
            return "wss://" + base[len("https://") :] + "/api/devices/ws"
        if base.startswith("http://"):
            return "ws://" + base[len("http://") :] + "/api/devices/ws"
        return f"wss://{base}/api/devices/ws"

    async def _pair_flow(self) -> None:
        server = self.config.normalized_server_url()
        hostname, os_info = get_host_metadata()
        self._emit_status("pairing", "正在向云端申请配对码...")

        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                init_resp = await client.post(
                    f"{server}/api/devices/pair/init",
                    json={
                        "device_name": self.config.device_name or hostname,
                        "hostname": hostname,
                        "os_info": os_info,
                    },
                )
                init_resp.raise_for_status()
                init_data = init_resp.json()
                code = str(init_data["code"])
                poll_secret = str(init_data["poll_secret"])
                verify_url = str(init_data["verify_url"]).strip()
                if not (verify_url.startswith("https://") or verify_url.startswith("http://")):
                    raise RuntimeError("服务器返回的配对链接协议不安全，已拦截打开。")

                self._emit_status("pairing", f"等待确认配对码：{code}")
                self._emit_notify(
                    "懂事助手 · 等待绑定确认",
                    f"配对码：{code}\n已在浏览器打开确认页，登录后点「确认绑定」即可。",
                )
                webbrowser.open(verify_url)

                for _ in range(150):
                    if self._stop_event and self._stop_event.is_set():
                        return
                    await asyncio.sleep(2.0)
                    poll_resp = await client.post(
                        f"{server}/api/devices/pair/poll",
                        json={"code": code, "poll_secret": poll_secret},
                    )
                    if not poll_resp.is_success:
                        continue
                    pdata = poll_resp.json()
                    pstatus = str(pdata.get("status") or "")
                    if pstatus == "approved" and pdata.get("device_token"):
                        self.config.device_id = str(pdata["device_id"])
                        self.config.device_name = str(pdata.get("device_name") or hostname)
                        self.config.device_token = str(pdata["device_token"])
                        self.config.owner_username = str(pdata.get("owner_username") or "")
                        self.config.save()
                        self._emit_notify(
                            "懂事助手 · 电脑绑定成功",
                            f"已绑定到账号 {self.config.owner_username}（{self.config.device_name}）！",
                        )
                        if self._reconnect_event:
                            self._reconnect_event.set()
                        return
                    if pstatus in {"expired", "claimed"}:
                        self._emit_status("unbound", "配对码已过期，请右键托盘重新绑定")
                        return

                self._emit_status("unbound", "配对等待超时，请右键托盘重新绑定")
        except asyncio.CancelledError:
            return
        except Exception as exc:
            self._emit_status("error", f"配对请求失败：{str(exc)[:60]}")
            self._emit_notify("配对失败", f"无法连接服务器 {server}：{exc}")

    async def _handle_rpc(self, ws: Any, frame: dict[str, Any]) -> None:
        req_id = str(frame.get("request_id") or "")
        tool = str(frame.get("tool") or "")
        args = frame.get("args") if isinstance(frame.get("args"), dict) else {}

        ok, data, error = await asyncio.to_thread(
            execute_tool,
            tool,
            args,
            self.config,
            notify=self._emit_notify,
        )
        try:
            await ws.send(
                json.dumps(
                    {
                        "type": "rpc_response",
                        "request_id": req_id,
                        "ok": ok,
                        "data": data,
                        "error": error,
                    },
                    ensure_ascii=False,
                )
            )
        except Exception:
            pass

        if tool == "self_update" and ok and data.get("restarting"):
            await asyncio.sleep(0.4)
            self.stop()
            if self._on_update_exit:
                self._on_update_exit()

    async def _main_loop(self) -> None:
        assert self._stop_event is not None and self._reconnect_event is not None
        backoff = 2
        replaced_count = 0

        if not self.config.is_paired:
            self._schedule_pairing()

        while not self._stop_event.is_set():
            if not self.config.is_paired:
                self._reconnect_event.clear()
                await self._reconnect_event.wait()
                continue

            ws_url = self._build_ws_url()
            hostname, os_info = get_host_metadata()
            self._emit_status("connecting", "正在连接云端服务...")
            self._reconnect_event.clear()
            connected_at = 0.0
            wait_override: float | None = None

            try:
                async with websockets.connect(
                    ws_url,
                    ping_interval=20,
                    ping_timeout=20,
                    max_size=24 * 1024 * 1024,
                ) as ws:
                    await ws.send(
                        json.dumps(
                            {
                                "type": "auth",
                                "device_id": self.config.device_id,
                                "device_token": self.config.device_token,
                                "hostname": hostname,
                                "os_info": os_info,
                                "capabilities": ALL_CAPABILITIES,
                                "allowed_dirs": self.config.allowed_dirs,
                                "agent_version": __version__,
                            },
                            ensure_ascii=False,
                        )
                    )
                    raw_ack = await asyncio.wait_for(ws.recv(), timeout=15.0)
                    ack = json.loads(str(raw_ack))
                    if ack.get("type") != "auth_ok":
                        raise RuntimeError("云端鉴权未通过")

                    if ack.get("device_name"):
                        self.config.device_name = str(ack["device_name"])
                        self.config.save()

                    connected_at = time.monotonic()
                    self._emit_status(
                        "online",
                        f"在线 · {self.config.device_name}（{self.config.owner_username}）",
                    )

                    async def heartbeat_sender() -> None:
                        try:
                            while not self._stop_event.is_set() and not self._reconnect_event.is_set():
                                await asyncio.sleep(25.0)
                                await ws.send(
                                    json.dumps(
                                        {
                                            "type": "heartbeat",
                                            "allowed_dirs": self.config.allowed_dirs,
                                            "agent_version": __version__,
                                        },
                                        ensure_ascii=False,
                                    )
                                )
                        except (asyncio.CancelledError, websockets.ConnectionClosed, Exception):
                            return

                    hb_task = asyncio.create_task(heartbeat_sender())
                    try:
                        while not self._stop_event.is_set() and not self._reconnect_event.is_set():
                            try:
                                raw_msg = await asyncio.wait_for(ws.recv(), timeout=2.0)
                            except TimeoutError:
                                continue
                            msg = json.loads(str(raw_msg))
                            if msg.get("type") == "rpc_request":
                                asyncio.create_task(self._handle_rpc(ws, msg))
                    finally:
                        hb_task.cancel()
                        await asyncio.gather(hb_task, return_exceptions=True)

                if self._reconnect_event.is_set() and not self._stop_event.is_set():
                    backoff = 2
                    replaced_count = 0
                    continue
            except websockets.ConnectionClosed as exc:
                if exc.code in {4001, 4003}:
                    self.config.device_id = ""
                    self.config.device_token = ""
                    self.config.owner_username = ""
                    self.config.save()
                    self._emit_status("revoked", "设备凭证已失效或被解绑，请重新绑定")
                    self._emit_notify("设备已解绑", "该电脑凭证已失效或被账号解绑，如需继续使用请右键托盘重新绑定。")
                    continue
                if exc.code == 4009:
                    # 防止双实例或重复配置互相踢下线引发 2 秒重连风暴
                    replaced_count += 1
                    wait_override = float(min(15 * replaced_count, 60))
                    self._emit_status(
                        "connecting",
                        f"连接已被另一实例接管，{int(wait_override)} 秒后重试...",
                    )
                    if replaced_count == 1:
                        self._emit_notify(
                            "检测到重复连接",
                            "同一设备有另一实例接入，请检查是否多开了懂事助手或复制了相同配置文件；已自动降频重连。",
                        )
                else:
                    if connected_at and (time.monotonic() - connected_at) >= 10.0:
                        backoff = 2
                        replaced_count = 0
                    self._emit_status("connecting", f"连接断开，{backoff} 秒后自动重连...")
            except Exception as exc:
                if connected_at and (time.monotonic() - connected_at) >= 10.0:
                    backoff = 2
                    replaced_count = 0
                self._emit_status("connecting", f"重连中（{str(exc)[:40]}）...")

            if self._stop_event.is_set():
                break
            if self._reconnect_event.is_set():
                backoff = 2
                replaced_count = 0
                continue

            sleep_seconds = wait_override if wait_override is not None else float(backoff)
            stop_wait = asyncio.create_task(self._stop_event.wait())
            reconn_wait = asyncio.create_task(self._reconnect_event.wait())
            done, pending = await asyncio.wait(
                {stop_wait, reconn_wait},
                timeout=sleep_seconds,
                return_when=asyncio.FIRST_COMPLETED,
            )
            for p in pending:
                p.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
            if reconn_wait in done:
                backoff = 2
                replaced_count = 0
            elif wait_override is None:
                backoff = min(backoff * 2, 20)