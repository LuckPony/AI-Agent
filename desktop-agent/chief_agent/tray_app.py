from __future__ import annotations

import ctypes
import os
import re
import subprocess
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

import httpx
import pystray
from PIL import Image, ImageDraw

from chief_agent import __version__
from chief_agent.client import DesktopAgentRuntime
from chief_agent.config import (
    AgentConfig,
    get_audit_log_path,
    is_autostart_enabled,
    set_autostart_enabled,
)
from chief_agent.tools import execute_tool

_tk_lock = threading.Lock()
_VER_RE = re.compile(r"^(?:desktop-)?v?(\d+)\.(\d+)\.(\d+)$", re.IGNORECASE)
_INSTANCE_MUTEX_HANDLE: int | None = None
_ERROR_ALREADY_EXISTS = 183


def _acquire_single_instance_mutex(name: str = "Local\\DongshiChiefAgentSingleton") -> bool:
    """在 Windows 下保证桌面端单实例运行，防止多开后互踢造成 WebSocket 2s 重连风暴。"""
    global _INSTANCE_MUTEX_HANDLE
    if os.name != "nt":
        return True
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        handle = kernel32.CreateMutexW(None, False, name)
        if not handle:
            return True
        last_err = ctypes.get_last_error()
        if last_err == _ERROR_ALREADY_EXISTS:
            kernel32.CloseHandle(handle)
            return False
        _INSTANCE_MUTEX_HANDLE = int(handle)
        return True
    except Exception:
        return True


def _release_single_instance_mutex() -> None:
    global _INSTANCE_MUTEX_HANDLE
    if os.name == "nt" and _INSTANCE_MUTEX_HANDLE:
        try:
            ctypes.WinDLL("kernel32").CloseHandle(_INSTANCE_MUTEX_HANDLE)
        except Exception:
            pass
        _INSTANCE_MUTEX_HANDLE = None


def _parse_semver(raw: str | None) -> tuple[int, int, int]:
    m = _VER_RE.fullmatch((raw or "").strip())
    if not m:
        return (0, 0, 0)
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)))


def _is_newer_version(latest: str | None, current: str | None) -> bool:
    return _parse_semver(latest) > _parse_semver(current)


def _create_status_icon(status: str) -> Image.Image:
    color_map = {
        "online": "#10B981",
        "pairing": "#F59E0B",
        "connecting": "#3B82F6",
        "revoked": "#EF4444",
        "error": "#EF4444",
    }
    fill = color_map.get(status, "#6B7280")
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle((4, 4, 60, 60), radius=18, fill="#0F172A")
    draw.ellipse((18, 18, 46, 46), fill=fill)
    return img


class ChiefTrayApp:
    def __init__(self, server_override: str | None = None) -> None:
        self.config = AgentConfig.load()
        if server_override and server_override.strip():
            self.config.server_url = server_override.strip().rstrip("/")
            self.config.save()

        self.runtime = DesktopAgentRuntime(
            self.config,
            on_status=self._handle_status_change,
            on_notify=self._handle_notify,
            on_update_exit=self._handle_update_exit,
        )
        self._icon_lock = threading.RLock()
        self.icon = pystray.Icon(
            "chief_desktop_agent",
            icon=_create_status_icon("unbound"),
            title="懂事助手 · 电脑端",
            menu=self._build_menu(),
        )

    def _refresh_menu(self) -> None:
        with self._icon_lock:
            self.icon.menu = self._build_menu()
            try:
                self.icon.update_menu()
            except Exception:
                pass

    def _handle_status_change(self, status: str, detail: str) -> None:
        with self._icon_lock:
            self.icon.icon = _create_status_icon(status)
            self.icon.title = f"懂事助手 - {detail[:55]}"
            self.icon.menu = self._build_menu()
            try:
                self.icon.update_menu()
            except Exception:
                pass

    def _handle_notify(self, title: str, message: str) -> None:
        with self._icon_lock:
            try:
                self.icon.notify(message, title)
            except Exception:
                pass

    def _run_tk_dialog(self, fn):
        with _tk_lock:
            root = tk.Tk()
            root.withdraw()
            root.attributes("-topmost", True)
            try:
                return fn(root)
            finally:
                root.destroy()

    def _on_pair(self, _icon, _item) -> None:
        self.runtime.trigger_pairing()

    def _run_async_dialog(self, fn) -> None:
        threading.Thread(target=fn, daemon=True).start()

    def _on_add_dir(self, _icon, _item) -> None:
        def _worker() -> None:
            selected = self._run_tk_dialog(
                lambda _r: filedialog.askdirectory(
                    title="选择允许懂事助手访问的文件夹（沙箱目录）"
                )
            )
            if not selected:
                return
            norm = os.path.normpath(str(selected))
            if norm not in self.config.allowed_dirs:
                self.config.allowed_dirs.append(norm)
                self.config.save()
                self._handle_notify("授权文件夹已添加", f"AI 现在可在安全沙箱内访问：{norm}")
                self._refresh_menu()
                self.runtime.trigger_reconnect()

        self._run_async_dialog(_worker)

    def _on_view_dirs(self, _icon, _item) -> None:
        def _worker() -> None:
            dirs_text = (
                "\n".join(f"• {d}" for d in self.config.allowed_dirs)
                if self.config.allowed_dirs
                else "（尚未添加任何文件夹，AI 目前仅可查看硬件状态与唤起白名单应用）"
            )
            self._run_tk_dialog(
                lambda _r: messagebox.showinfo(
                    "已授权沙箱文件夹",
                    f"当前允许 AI 访问的文件夹：\n\n{dirs_text}\n\n"
                    "安全边界：AI 无法越界访问其他目录，也无法写入可执行脚本，删除文件仅移入 .chief_trash。",
                )
            )

        self._run_async_dialog(_worker)

    def _on_clear_dirs(self, _icon, _item) -> None:
        def _worker() -> None:
            confirmed = self._run_tk_dialog(
                lambda _r: messagebox.askyesno("清空授权目录", "确定移除全部已授权文件夹吗？")
            )
            if confirmed:
                self.config.allowed_dirs = []
                self.config.save()
                self._refresh_menu()
                self.runtime.trigger_reconnect()

        self._run_async_dialog(_worker)

    def _on_set_sunlogin(self, _icon, _item) -> None:
        def _worker() -> None:
            selected = self._run_tk_dialog(
                lambda _r: filedialog.askopenfilename(
                    title="选择向日葵可执行文件（SunloginClient.exe 或 AweSun.exe）",
                    filetypes=[("可执行文件", "*.exe"), ("所有文件", "*.*")],
                )
            )
            if not selected:
                return
            self.config.sunlogin_exe_path = os.path.normpath(str(selected))
            self.config.save()
            self._handle_notify("向日葵路径已保存", self.config.sunlogin_exe_path)
            self._refresh_menu()

        self._run_async_dialog(_worker)

    def _on_set_server(self, _icon, _item) -> None:
        def _worker() -> None:
            new_url = self._run_tk_dialog(
                lambda _r: simpledialog.askstring(
                    "云端服务器地址",
                    "请输入懂事助手服务器地址（线上默认 https://assistance.mianba.vip）：",
                    initialvalue=self.config.normalized_server_url(),
                )
            )
            if new_url and new_url.strip():
                self.config.server_url = new_url.strip().rstrip("/")
                self.config.save()
                self._handle_notify("服务器地址已更新", self.config.server_url)
                self.runtime.trigger_reconnect()

        self._run_async_dialog(_worker)

    def _on_open_audit(self, _icon, _item) -> None:
        log_path = get_audit_log_path()
        if not log_path.exists():
            log_path.write_text("", encoding="utf-8")
        if os.name == "nt":
            os.startfile(str(log_path))
        else:
            subprocess.Popen(["xdg-open", str(log_path)])

    def _on_toggle_autostart(self, _icon, _item) -> None:
        target = not is_autostart_enabled()
        ok = set_autostart_enabled(target)
        if ok:
            self._handle_notify("开机自启", "已开启开机自动启动" if target else "已关闭开机自动启动")
        self._refresh_menu()

    def _check_update(self, *, interactive: bool = False) -> None:
        def _worker() -> None:
            server = self.config.normalized_server_url()
            try:
                resp = httpx.get(
                    f"{server}/api/devices/agent/latest",
                    params={"refresh": "true"} if interactive else None,
                    timeout=10.0,
                )
                resp.raise_for_status()
                info = resp.json()
            except Exception as exc:
                if interactive:
                    self._run_tk_dialog(
                        lambda _r: messagebox.showwarning(
                            "检查更新失败",
                            f"暂时无法连接更新服务器（{server}）：\n{exc}",
                        )
                    )
                return

            if not info.get("available"):
                if interactive:
                    self._run_tk_dialog(
                        lambda _r: messagebox.showinfo("检查更新", f"当前已是最新版本 v{__version__}。")
                    )
                return

            latest_ver = str(info.get("version") or "").strip()
            if not _is_newer_version(latest_ver, __version__):
                if interactive:
                    self._run_tk_dialog(
                        lambda _r: messagebox.showinfo("检查更新", f"当前已是最新版本 v{__version__}。")
                    )
                return

            notes = str(info.get("notes") or "").strip()
            notes_block = f"\n\n更新内容：\n{notes[:260]}" if notes else ""
            confirm = self._run_tk_dialog(
                lambda _r: messagebox.askyesno(
                    f"发现新版本 v{latest_ver}",
                    f"检测到懂事助手桌面端有新版本可更新：\n当前版本：v{__version__}\n最新版本：v{latest_ver}"
                    f"{notes_block}\n\n是否立即下载并自动安装重启？",
                )
            )
            if not confirm:
                return

            self._run_update_with_progress_dialog(
                latest_ver=latest_ver,
                expected_sha256=str(info.get("sha256") or "").strip(),
                size_bytes=int(info.get("size_bytes") or 0),
            )

        threading.Thread(target=_worker, name="chief-agent-update-check", daemon=True).start()

    def _run_update_with_progress_dialog(
        self,
        *,
        latest_ver: str,
        expected_sha256: str,
        size_bytes: int,
    ) -> None:
        result_box: dict[str, object] = {"ok": False, "data": {}, "error": None}

        with _tk_lock:
            root = tk.Tk()
            root.title(f"懂事助手 · 正在更新 v{latest_ver}")
            root.geometry("380x140")
            root.resizable(False, False)
            root.attributes("-topmost", True)
            root.eval("tk::PlaceWindow . center")

            frame = ttk.Frame(root, padding=16)
            frame.pack(fill="both", expand=True)

            title_lbl = ttk.Label(
                frame,
                text=f"正在下载新版本 v{latest_ver}...",
                font=("Microsoft YaHei UI", 10, "bold"),
            )
            title_lbl.pack(anchor="w")

            bar = ttk.Progressbar(frame, mode="indeterminate", length=340)
            bar.pack(fill="x", pady=(12, 8))
            bar.start(12)

            detail_lbl = ttk.Label(
                frame,
                text="正在连接服务器准备安装包，请稍候...",
                font=("Microsoft YaHei UI", 9),
                foreground="#4B5563",
            )
            detail_lbl.pack(anchor="w")

            state: dict[str, float | int | bool] = {
                "loaded": 0,
                "total": size_bytes,
                "speed": 0.0,
                "done": False,
            }

            def _fmt_mb(num: int | float) -> str:
                return f"{float(num) / (1024 * 1024):.1f} MB"

            def _on_progress(loaded: int, total: int, speed: float) -> None:
                state["loaded"] = loaded
                state["total"] = total
                state["speed"] = speed

            def _dl_worker() -> None:
                ok, data, error = execute_tool(
                    "self_update",
                    {
                        "version": latest_ver,
                        "sha256": expected_sha256,
                        "size_bytes": size_bytes,
                    },
                    self.config,
                    notify=self._handle_notify,
                    on_progress=_on_progress,
                )
                result_box["ok"] = ok
                result_box["data"] = data
                result_box["error"] = error
                state["done"] = True

            def _poll_ui() -> None:
                if state["done"]:
                    bar.stop()
                    root.destroy()
                    return
                loaded = int(state["loaded"])
                total = int(state["total"])
                speed = float(state["speed"])
                if total > 0 and loaded > 0:
                    if str(bar.cget("mode")) != "determinate":
                        bar.stop()
                        bar.configure(mode="determinate", maximum=100)
                    pct = min(99, int(loaded * 100 / total))
                    bar["value"] = pct
                    title_lbl.configure(text=f"正在下载新版本 v{latest_ver}（{pct}%）")
                    speed_str = f" · {_fmt_mb(speed)}/s" if speed > 0 else ""
                    detail_lbl.configure(text=f"{_fmt_mb(loaded)} / {_fmt_mb(total)}{speed_str}")
                elif loaded > 0:
                    detail_lbl.configure(text=f"已下载 {_fmt_mb(loaded)}...")
                root.after(120, _poll_ui)

            root.protocol("WM_DELETE_WINDOW", lambda: None)
            threading.Thread(target=_dl_worker, name="chief-agent-update-dl", daemon=True).start()
            root.after(120, _poll_ui)
            root.mainloop()

        ok = bool(result_box["ok"])
        data = result_box["data"] if isinstance(result_box["data"], dict) else {}
        error = str(result_box["error"] or "")
        if not ok:
            self._run_tk_dialog(
                lambda _r: messagebox.showerror("自动更新失败", error or "更新过程中出现异常，请稍后重试。")
            )
            return

        if data.get("restarting"):
            self.runtime.stop()
            self._handle_update_exit()
        else:
            msg = str(data.get("message") or f"已下载新版本 v{latest_ver}。")
            self._run_tk_dialog(lambda _r: messagebox.showinfo("更新已就绪", msg))

    def _on_check_update(self, _icon, _item) -> None:
        self._check_update(interactive=True)

    def _handle_update_exit(self) -> None:
        try:
            self.icon.stop()
        except Exception:
            pass

    def _on_quit(self, icon, _item) -> None:
        self.runtime.stop()
        icon.stop()

    def _build_menu(self) -> pystray.Menu:
        dir_count = len(self.config.allowed_dirs)
        return pystray.Menu(
            pystray.MenuItem(f"状态：{self.runtime.status_detail}", lambda _i, _m: None, enabled=False),
            pystray.MenuItem(f"版本：v{__version__}", lambda _i, _m: None, enabled=False),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(
                "重新绑定 / 切换账号" if self.config.is_paired else "立即绑定账号（打开网页确认）",
                self._on_pair,
            ),
            pystray.MenuItem(f"添加授权文件夹（当前 {dir_count} 个）...", self._on_add_dir),
            pystray.MenuItem("查看已授权文件夹", self._on_view_dirs),
            pystray.MenuItem("清空授权文件夹", self._on_clear_dirs, enabled=dir_count > 0),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("打开操作审计日志 (audit.log)", self._on_open_audit),
            pystray.MenuItem("设置向日葵路径...", self._on_set_sunlogin),
            pystray.MenuItem("检查新版本...", self._on_check_update),
            pystray.MenuItem("配置服务器地址...", self._on_set_server),
            pystray.MenuItem(
                "开机自动启动",
                self._on_toggle_autostart,
                checked=lambda _item: is_autostart_enabled(),
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("退出", self._on_quit),
        )

    def run(self) -> None:
        if not _acquire_single_instance_mutex():
            self._run_tk_dialog(
                lambda _r: messagebox.showinfo(
                    "懂事助手已在运行",
                    "检测到懂事助手桌面端已在后台运行（请查看屏幕右下角系统托盘图标），无需重复打开。",
                )
            )
            return
        try:
            self.runtime.start()
            self._check_update(interactive=False)
            self.icon.run()
        finally:
            _release_single_instance_mutex()