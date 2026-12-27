from __future__ import annotations

import os
import subprocess
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog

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

_tk_lock = threading.Lock()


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
            title="AI 首席幕僚 · 电脑端",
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
            self.icon.title = f"AI 首席幕僚 - {detail[:55]}"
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
                    title="选择允许 AI 首席幕僚访问的文件夹（沙箱目录）"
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

    def _on_set_server(self, _icon, _item) -> None:
        def _worker() -> None:
            new_url = self._run_tk_dialog(
                lambda _r: simpledialog.askstring(
                    "云端服务器地址",
                    "请输入 AI 首席幕僚服务器地址（线上默认 https://assistance.mianba.vip）：",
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
        self.runtime.start()
        self.icon.run()