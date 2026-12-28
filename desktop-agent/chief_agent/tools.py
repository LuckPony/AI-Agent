from __future__ import annotations

import base64
import hashlib
import io
import mimetypes
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx
import psutil
from PIL import Image, ImageGrab

from chief_agent import __version__
from chief_agent.config import AgentConfig, get_app_data_dir, get_host_metadata
from chief_agent.policy import (
    TRASH_DIR_NAME,
    SandboxPolicyError,
    append_audit,
    resolve_allowed_path,
    validate_write_target,
)

CST = timezone(timedelta(hours=8))

ALL_CAPABILITIES = [
    "get_system_status",
    "tail_log",
    "launch_app",
    "list_dir",
    "read_file",
    "write_file",
    "move_file",
    "trash_file",
    "capture_screenshot",
    "send_file_to_phone",
    "get_clipboard",
    "set_clipboard",
    "self_update",
]

MAX_TRANSFER_FILE_BYTES = 10 * 1024 * 1024  # 10 MB max per phone transfer
MAX_CLIPBOARD_READ_CHARS = 8000
MAX_CLIPBOARD_WRITE_CHARS = 4000
_SUBPROCESS_NO_WINDOW = 0x08000000 if os.name == "nt" else 0

ALLOWED_LAUNCH_APPS = {"sunlogin", "vscode", "explorer"}

_ERROR_KEYWORDS = (
    "traceback",
    "cuda out of memory",
    "outofmemoryerror",
    "runtimeerror",
    "valueerror",
    "oom",
    "error",
    "nan",
    "exception",
)

_COMMON_SUNLOGIN_PATHS = (
    Path(r"C:\Program Files\Oray\SunLogin\SunloginClient\SunloginClient.exe"),
    Path(r"C:\Program Files (x86)\Oray\SunLogin\SunloginClient\SunloginClient.exe"),
    Path(r"D:\Program Files\Oray\SunLogin\SunloginClient\SunloginClient.exe"),
    Path(r"E:\Program Files\Oray\SunLogin\SunloginClient\SunloginClient.exe"),
    Path(r"C:\Program Files\Oray\AweSun\AweSun.exe"),
    Path(r"C:\Program Files (x86)\Oray\AweSun\AweSun.exe"),
    Path(r"D:\Program Files\Oray\AweSun\AweSun.exe"),
    Path(r"C:\Program Files\Oray\SunLogin\AweSun.exe"),
    Path(r"D:\Oray\SunLogin\SunloginClient\SunloginClient.exe"),
    Path(r"D:\SunloginClient\SunloginClient.exe"),
)

_SUNLOGIN_EXE_NAMES = ("sunloginclient.exe", "awesun.exe", "sunlogin.exe")
_SUNLOGIN_KEYWORDS = ("向日葵", "sunlogin", "awesun", "oray", "贝锐")

_COMMON_VSCODE_PATHS = (
    Path.home() / r"AppData\Local\Programs\Microsoft VS Code\Code.exe",
    Path(r"C:\Program Files\Microsoft VS Code\Code.exe"),
)

NotifyCallback = Callable[[str, str], None]
ProgressCallback = Callable[[int, int, float], None]


def _probe_gpu() -> str:
    try:
        proc = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (FileNotFoundError, OSError):
        return "未检测到 NVIDIA GPU（无可用 nvidia-smi）"
    except subprocess.TimeoutExpired:
        return "GPU 状态读取超时"

    if proc.returncode != 0 or not proc.stdout.strip():
        return "未检测到 NVIDIA GPU"

    rows: list[str] = []
    for line in proc.stdout.splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) >= 5:
            name, util, mem_used, mem_total, temp = parts[:5]
            rows.append(f"{name} | 利用率 {util}% | 显存 {mem_used}/{mem_total} MB | 温度 {temp}°C")
        elif line.strip():
            rows.append(line.strip())
    return " ; ".join(rows) if rows else "未检测到 NVIDIA GPU"


def _probe_processes() -> list[str]:
    keywords = ("python", "torch", "uvicorn", "sunlogin", "code", "node", "jupyter")
    items: list[str] = []
    for proc in psutil.process_iter(attrs=["pid", "name", "memory_info"]):
        try:
            name = str(proc.info.get("name") or "")
            if not name or not any(kw in name.lower() for kw in keywords):
                continue
            mem = proc.info.get("memory_info")
            mem_mb = round(mem.rss / (1024 * 1024), 1) if mem else 0.0
            items.append(f"{name} (PID {proc.info['pid']}) · 内存 {mem_mb} MB")
            if len(items) >= 12:
                break
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return items


def _extract_exe_from_reg_value(raw: str) -> Path | None:
    cleaned = raw.strip().strip('"')
    if not cleaned:
        return None
    if "," in cleaned and ".exe" in cleaned.lower():
        cleaned = cleaned.split(",", maxsplit=1)[0].strip().strip('"')
    p = Path(cleaned)
    if p.is_file() and p.suffix.lower() == ".exe":
        return p
    if p.is_dir():
        for exe_name in _SUNLOGIN_EXE_NAMES:
            for cand in (p / exe_name, p / "SunloginClient" / exe_name):
                if cand.is_file():
                    return cand
    return None


def _find_sunlogin_in_registry() -> Path | None:
    if os.name != "nt":
        return None
    try:
        import winreg
    except ImportError:
        return None

    # 1. App Paths
    for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        for exe_name in ("SunloginClient.exe", "AweSun.exe"):
            try:
                with winreg.OpenKey(
                    root, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe_name}"
                ) as k:
                    val, _ = winreg.QueryValueEx(k, "")
                    found = _extract_exe_from_reg_value(str(val))
                    if found:
                        return found
            except OSError:
                continue

    # 2. Uninstall 表（支持任意盘符/自定义安装目录）
    uninstall_keys = (
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (
            winreg.HKEY_LOCAL_MACHINE,
            r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall",
        ),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
    )
    for root, base_path in uninstall_keys:
        try:
            with winreg.OpenKey(root, base_path) as parent:
                sub_count, _, _ = winreg.QueryInfoKey(parent)
                for idx in range(sub_count):
                    try:
                        sub_name = winreg.EnumKey(parent, idx)
                        with winreg.OpenKey(parent, sub_name) as sub:
                            display_name = ""
                            publisher = ""
                            try:
                                display_name = str(winreg.QueryValueEx(sub, "DisplayName")[0] or "")
                            except OSError:
                                pass
                            try:
                                publisher = str(winreg.QueryValueEx(sub, "Publisher")[0] or "")
                            except OSError:
                                pass
                            hay = f"{display_name} {publisher}".lower()
                            if not any(kw in hay for kw in _SUNLOGIN_KEYWORDS):
                                continue
                            for field in ("InstallLocation", "DisplayIcon", "UninstallString"):
                                try:
                                    raw = str(winreg.QueryValueEx(sub, field)[0] or "")
                                    # InstallLocation 可能是目录，UninstallString 可能是卸载程序目录
                                    found = _extract_exe_from_reg_value(raw)
                                    if found and any(
                                        n in found.name.lower() for n in _SUNLOGIN_EXE_NAMES
                                    ):
                                        return found
                                    if raw.strip():
                                        parent_dir = Path(raw.strip().strip('"')).parent
                                        found2 = _extract_exe_from_reg_value(str(parent_dir))
                                        if found2:
                                            return found2
                                except OSError:
                                    continue
                    except OSError:
                        continue
        except OSError:
            continue
    return None


def _find_sunlogin_in_processes() -> Path | None:
    for proc in psutil.process_iter(attrs=["name", "exe"]):
        try:
            name = str(proc.info.get("name") or "").lower()
            if name in _SUNLOGIN_EXE_NAMES:
                exe = str(proc.info.get("exe") or "").strip()
                if exe and Path(exe).is_file():
                    return Path(exe)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return None


def _find_sunlogin(cfg: AgentConfig) -> Path | None:
    if cfg.sunlogin_exe_path.strip():
        cand = Path(cfg.sunlogin_exe_path.strip()).expanduser()
        if cand.exists() and cand.is_file():
            return cand

    found: Path | None = None
    for p in _COMMON_SUNLOGIN_PATHS:
        if p.exists() and p.is_file():
            found = p
            break
    if found is None:
        found = _find_sunlogin_in_registry()
    if found is None:
        found = _find_sunlogin_in_processes()
    if found is None:
        for cmd in ("SunloginClient", "AweSun"):
            which_exe = shutil.which(cmd)
            if which_exe and Path(which_exe).is_file():
                found = Path(which_exe)
                break

    # 自动记住探测到的真实路径，下次秒开
    if found is not None and str(found) != cfg.sunlogin_exe_path:
        cfg.sunlogin_exe_path = str(found)
        try:
            cfg.save()
        except Exception:
            pass
    return found


def _find_vscode() -> Path | None:
    for p in _COMMON_VSCODE_PATHS:
        if p.exists() and p.is_file():
            return p
    which_code = shutil.which("code")
    return Path(which_code) if which_code else None


def _analyze_log_errors(lines: list[str]) -> tuple[bool, str]:
    matched: list[str] = []
    for line in lines:
        lower = line.lower()
        if any(kw in lower for kw in _ERROR_KEYWORDS):
            stripped = line.strip()
            if stripped:
                matched.append(stripped[:160])
    if not matched:
        return False, ""
    return True, " | ".join(matched[-3:])


def execute_tool(
    tool: str,
    args: dict[str, Any],
    cfg: AgentConfig,
    *,
    notify: NotifyCallback | None = None,
    on_progress: ProgressCallback | None = None,
) -> tuple[bool, dict[str, Any], str | None]:
    """统一路由执行本地白名单工具，并强制写审计日志。"""
    try:
        if tool == "get_system_status":
            data = _tool_get_system_status(cfg)
            append_audit(tool, args, ok=True, detail="status ok")
            return True, data, None

        if tool == "tail_log":
            data = _tool_tail_log(args, cfg)
            append_audit(tool, args, ok=True, detail=data.get("log_file", ""))
            return True, data, None

        if tool == "launch_app":
            data = _tool_launch_app(args, cfg, notify=notify)
            append_audit(tool, args, ok=True, detail=data.get("message", ""))
            return True, data, None

        if tool == "list_dir":
            data = _tool_list_dir(args, cfg)
            append_audit(tool, args, ok=True, detail=f"count={len(data.get('entries', []))}")
            return True, data, None

        if tool == "read_file":
            data = _tool_read_file(args, cfg)
            append_audit(tool, args, ok=True, detail=data.get("path", ""))
            return True, data, None

        if tool == "write_file":
            data = _tool_write_file(args, cfg, notify=notify)
            append_audit(tool, args, ok=True, detail=data.get("path", ""))
            return True, data, None

        if tool == "move_file":
            data = _tool_move_file(args, cfg, notify=notify)
            append_audit(tool, args, ok=True, detail=f"{data.get('src')} -> {data.get('dst')}")
            return True, data, None

        if tool == "trash_file":
            data = _tool_trash_file(args, cfg, notify=notify)
            append_audit(tool, args, ok=True, detail=data.get("trashed_to", ""))
            return True, data, None

        if tool == "capture_screenshot":
            data = _tool_capture_screenshot(args, notify=notify)
            append_audit(
                tool,
                args,
                ok=True,
                detail=f"{data.get('width')}x{data.get('height')} ({data.get('size_bytes')}B)",
            )
            return True, data, None

        if tool == "send_file_to_phone":
            data = _tool_send_file_to_phone(args, cfg, notify=notify)
            append_audit(
                tool,
                args,
                ok=True,
                detail=f"{data.get('filename')} ({data.get('size_bytes')}B)",
            )
            return True, data, None

        if tool == "get_clipboard":
            data = _tool_get_clipboard(notify=notify)
            append_audit(tool, {}, ok=True, detail=f"length={data.get('length', 0)}")
            return True, data, None

        if tool == "set_clipboard":
            data = _tool_set_clipboard(args, notify=notify)
            append_audit(
                tool,
                {"length": data.get("length", 0)},
                ok=True,
                detail=f"written={data.get('length', 0)}",
            )
            return True, data, None

        if tool == "self_update":
            data = _tool_self_update(args, cfg, notify=notify, on_progress=on_progress)
            append_audit(tool, args, ok=True, detail=data.get("message", ""))
            return True, data, None

        raise SandboxPolicyError(f"安全红线拦截：不支持的操作类型「{tool}」。")
    except Exception as exc:
        err_msg = str(exc)
        append_audit(tool, args, ok=False, detail=err_msg)
        return False, {}, err_msg


def _tool_get_system_status(cfg: AgentConfig) -> dict[str, Any]:
    hostname, os_info = get_host_metadata()
    vm = psutil.virtual_memory()
    cpu_pct = psutil.cpu_percent(interval=0.2)
    disk = psutil.disk_usage(str(Path.home().anchor or "/"))
    return {
        "hostname": hostname,
        "os_info": os_info,
        "gpu_summary": _probe_gpu(),
        "cpu_percent": cpu_pct,
        "memory_summary": f"{round(vm.used / (1024**3), 1)} / {round(vm.total / (1024**3), 1)} GB ({vm.percent}%)",
        "disk_summary": f"已用 {disk.percent}%（剩余 {round(disk.free / (1024**3), 1)} GB）",
        "active_processes": _probe_processes(),
        "allowed_dirs": list(cfg.allowed_dirs),
        "checked_at": datetime.now(CST).isoformat(timespec="seconds"),
    }


def _decode_text_bytes(raw: bytes) -> str:
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("gbk", errors="replace")


def _read_tail_text(target: Path, max_bytes: int = 256 * 1024) -> str:
    """从文件末尾有界读取，避免多 GB 日志 OOM，并兼容 Windows GBK 编码。"""
    with target.open("rb") as f:
        f.seek(0, os.SEEK_END)
        size = f.tell()
        offset = max(0, size - max_bytes)
        f.seek(offset)
        raw = f.read(max_bytes)
    text = _decode_text_bytes(raw)
    if offset > 0 and "\n" in text:
        text = text.split("\n", 1)[1]
    return text


def _tool_tail_log(args: dict[str, Any], cfg: AgentConfig) -> dict[str, Any]:
    raw_target = str(args.get("path_or_alias") or args.get("path") or "").strip()
    tail_lines = max(5, min(int(args.get("tail_lines") or 40), 120))
    if not raw_target:
        raise ValueError("请指定需要查看的日志文件名或相对路径。")

    try:
        target, _ = resolve_allowed_path(raw_target, cfg.allowed_dirs, must_exist=True)
    except FileNotFoundError:
        # 若只传了日志关键词（如 train），在已授权目录中模糊查找最近修改的 .log 文件（严防符号链接逃逸）
        matched: list[Path] = []
        for root_str in cfg.allowed_dirs:
            root = Path(root_str).expanduser().resolve(strict=False)
            if not root.exists():
                continue
            for p in root.rglob("*.log"):
                if raw_target.lower() not in p.name.lower():
                    continue
                if any(part.lower() == TRASH_DIR_NAME.lower() for part in p.parts):
                    continue
                try:
                    resolved = p.resolve(strict=True)
                except OSError:
                    continue
                if not resolved.is_relative_to(root):
                    continue
                try:
                    checked, _ = resolve_allowed_path(
                        str(resolved), cfg.allowed_dirs, must_exist=True
                    )
                    matched.append(checked)
                except Exception:
                    continue
        if not matched:
            raise
        matched.sort(key=lambda x: x.stat().st_mtime, reverse=True)
        target = matched[0]

    if not target.is_file():
        raise ValueError(f"目标不是文件：{target.name}")

    lines = _read_tail_text(target).splitlines()
    tail = lines[-tail_lines:]
    has_error, error_summary = _analyze_log_errors(tail)
    joined = "\n".join(tail)
    if len(joined) > 3000:
        joined = "...[已由桌面端截断]\n" + joined[-3000:]

    return {
        "log_file": target.name,
        "path": str(target),
        "line_count": len(tail),
        "log_tail": joined,
        "has_error": has_error,
        "error_summary": error_summary,
        "checked_at": datetime.now(CST).isoformat(timespec="seconds"),
    }


def _tool_launch_app(
    args: dict[str, Any],
    cfg: AgentConfig,
    *,
    notify: NotifyCallback | None = None,
) -> dict[str, Any]:
    app_name = str(args.get("app") or "").strip().lower()
    reason = str(args.get("reason") or "远程请求").strip()[:80]
    if app_name not in ALLOWED_LAUNCH_APPS:
        allowed = ", ".join(sorted(ALLOWED_LAUNCH_APPS))
        raise SandboxPolicyError(f"安全红线拦截：禁止启动非白名单软件「{app_name}」（仅允许：{allowed}）。")

    if app_name == "sunlogin":
        exe = _find_sunlogin(cfg)
        if exe is None:
            return {
                "app": app_name,
                "launched": False,
                "message": "未自动检测到向日葵客户端。请右键右下角「懂事助手」托盘图标 → 选择「设置向日葵路径...」手动指定 SunloginClient.exe 或 AweSun.exe。",
            }
        subprocess.Popen([str(exe)], shell=False)
        msg = f"已安全打开向日葵客户端（原因：{reason}）。"
        if notify:
            notify("懂事助手 · 远程操作提醒", msg)
        return {"app": app_name, "launched": True, "message": msg}

    if app_name == "vscode":
        exe = _find_vscode()
        if exe is None:
            return {"app": app_name, "launched": False, "message": "未找到 VS Code 客户端。"}
        if os.name == "nt" and exe.suffix.lower() in {".cmd", ".bat"}:
            subprocess.Popen(["cmd.exe", "/c", str(exe)], shell=False)
        else:
            subprocess.Popen([str(exe)], shell=False)
        msg = f"已安全打开 VS Code（原因：{reason}）。"
        if notify:
            notify("懂事助手 · 远程操作提醒", msg)
        return {"app": app_name, "launched": True, "message": msg}

    if app_name == "explorer":
        if os.name == "nt":
            target_dir = cfg.allowed_dirs[0] if cfg.allowed_dirs else str(Path.home())
            subprocess.Popen(["explorer.exe", target_dir], shell=False)
            msg = f"已打开资源管理器（{target_dir}）。"
            if notify:
                notify("懂事助手 · 远程操作提醒", msg)
            return {"app": app_name, "launched": True, "message": msg}

    return {"app": app_name, "launched": False, "message": "当前系统不支持打开该应用。"}


def _tool_list_dir(args: dict[str, Any], cfg: AgentConfig) -> dict[str, Any]:
    raw_path = str(args.get("path") or "").strip()
    if not raw_path and len(cfg.allowed_dirs) > 1:
        roots_entries = []
        for d in cfg.allowed_dirs:
            p = Path(d).expanduser().resolve(strict=False)
            if p.exists():
                roots_entries.append(
                    {"name": p.name, "path": str(p), "type": "dir", "size_bytes": 0}
                )
        return {"path": "已授权根目录列表", "entries": roots_entries}

    target, _ = resolve_allowed_path(raw_path, cfg.allowed_dirs, must_exist=True)
    if not target.is_dir():
        raise ValueError(f"目标不是文件夹：{target.name}")

    entries: list[dict[str, Any]] = []
    for child in sorted(target.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower())):
        if child.name.lower() == TRASH_DIR_NAME.lower():
            continue
        try:
            st = child.stat()
            entries.append(
                {
                    "name": child.name,
                    "path": str(child),
                    "type": "dir" if child.is_dir() else "file",
                    "size_bytes": 0 if child.is_dir() else st.st_size,
                    "modified_at": datetime.fromtimestamp(st.st_mtime, tz=CST).isoformat(
                        timespec="seconds"
                    ),
                }
            )
        except OSError:
            continue
        if len(entries) >= 100:
            break
    return {"path": str(target), "entries": entries, "count": len(entries)}


def _tool_read_file(args: dict[str, Any], cfg: AgentConfig) -> dict[str, Any]:
    raw_path = str(args.get("path") or "").strip()
    max_chars = max(200, min(int(args.get("max_chars") or 6000), 12000))
    if not raw_path:
        raise ValueError("请指定要读取的文件路径。")

    target, _ = resolve_allowed_path(raw_path, cfg.allowed_dirs, must_exist=True)
    if not target.is_file():
        raise ValueError(f"目标不是文件：{target.name}")
    size = target.stat().st_size
    if size > 512 * 1024:
        raise ValueError(f"文件过大（{round(size / 1024, 1)} KB），为保护带宽仅支持读取 512 KB 以内文本文件。")

    text = target.read_text(encoding="utf-8", errors="replace")
    truncated = len(text) > max_chars
    return {
        "path": str(target),
        "name": target.name,
        "size_bytes": size,
        "truncated": truncated,
        "content": text[:max_chars],
    }


def _tool_write_file(
    args: dict[str, Any],
    cfg: AgentConfig,
    *,
    notify: NotifyCallback | None = None,
) -> dict[str, Any]:
    raw_path = str(args.get("path") or "").strip()
    content = str(args.get("content") or "")
    mode = str(args.get("mode") or "overwrite").strip().lower()
    if not raw_path:
        raise ValueError("请指定目标文件路径。")
    if len(content.encode("utf-8")) > 256 * 1024:
        raise ValueError("单次写入内容不能超过 256 KB。")

    target, root = resolve_allowed_path(raw_path, cfg.allowed_dirs, must_exist=False)
    validate_write_target(target, root)
    target.parent.mkdir(parents=True, exist_ok=True)

    backup_path = ""
    if target.exists() and target.is_file():
        bak = target.with_name(f"{target.name}.bak")
        if bak.is_symlink():
            raise SandboxPolicyError("安全沙箱拦截：备份目标路径为符号链接，拒绝写入。")
        shutil.copy2(target, bak)
        backup_path = str(bak)

    if mode == "append" and target.exists():
        with target.open("a", encoding="utf-8") as f:
            f.write(content)
    else:
        target.write_text(content, encoding="utf-8")

    if notify:
        notify("懂事助手 · 文件已更新", f"已写入文件：{target.name}")
    return {
        "path": str(target),
        "mode": mode,
        "bytes_written": len(content.encode("utf-8")),
        "backup_path": backup_path,
    }


def _tool_move_file(
    args: dict[str, Any],
    cfg: AgentConfig,
    *,
    notify: NotifyCallback | None = None,
) -> dict[str, Any]:
    src_raw = str(args.get("src") or "").strip()
    dst_raw = str(args.get("dst") or "").strip()
    if not src_raw or not dst_raw:
        raise ValueError("移动/重命名必须同时提供原路径 src 与目标路径 dst。")

    src, src_root = resolve_allowed_path(src_raw, cfg.allowed_dirs, must_exist=True)
    dst, dst_root = resolve_allowed_path(dst_raw, cfg.allowed_dirs, must_exist=False)
    if not src.is_file():
        raise SandboxPolicyError("安全沙箱限制：仅支持移动或重命名单个文件，禁止移动整个目录。")
    validate_write_target(src, src_root)
    validate_write_target(dst, dst_root)

    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists() and dst.is_file():
        bak = dst.with_name(f"{dst.name}.bak")
        if bak.is_symlink():
            raise SandboxPolicyError("安全沙箱拦截：目标备份路径为符号链接，拒绝覆盖。")
        shutil.copy2(dst, bak)
    shutil.move(str(src), str(dst))
    if notify:
        notify("懂事助手 · 文件已移动", f"{src.name} → {dst.name}")
    return {"src": str(src), "dst": str(dst)}


def _tool_trash_file(
    args: dict[str, Any],
    cfg: AgentConfig,
    *,
    notify: NotifyCallback | None = None,
) -> dict[str, Any]:
    raw_path = str(args.get("path") or "").strip()
    if not raw_path:
        raise ValueError("请指定要移入回收区的文件路径。")

    target, root = resolve_allowed_path(raw_path, cfg.allowed_dirs, must_exist=True)
    validate_write_target(target, root)

    trash_root = root / TRASH_DIR_NAME
    trash_root.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(CST).strftime("%Y%m%d_%H%M%S")
    suffix_hex = os.urandom(2).hex()
    trashed = trash_root / f"{stamp}_{suffix_hex}_{target.name}"
    shutil.move(str(target), str(trashed))

    if notify:
        notify("懂事助手 · 已移入回收区", f"已将 {target.name} 安全移至 .chief_trash（可随时恢复）")
    return {"original_path": str(target), "trashed_to": str(trashed)}


def _tool_capture_screenshot(
    args: dict[str, Any],
    *,
    notify: NotifyCallback | None = None,
) -> dict[str, Any]:
    """纯只读内存截屏（不落盘 PC），自动压缩为 JPEG 供手机临时查看。"""
    max_width = max(640, min(int(args.get("max_width") or 1440), 1920))
    quality = max(50, min(int(args.get("quality") or 78), 90))
    img = ImageGrab.grab(all_screens=bool(args.get("all_screens", False)))
    if img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
    if img.width > max_width:
        ratio = max_width / float(img.width)
        new_h = max(1, int(round(img.height * ratio)))
        img = img.resize((max_width, new_h), Image.Resampling.LANCZOS)

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality, optimize=True)
    raw = buf.getvalue()
    if notify:
        notify("懂事助手 · 远程截屏", "已响应手机请求截取当前屏幕（仅临时预览，不长期留存）。")
    return {
        "mime_type": "image/jpeg",
        "width": img.width,
        "height": img.height,
        "size_bytes": len(raw),
        "image_base64": base64.b64encode(raw).decode("ascii"),
        "captured_at": datetime.now(CST).isoformat(timespec="seconds"),
    }


def _find_matching_file_in_allowed_dirs(query: str, allowed_dirs: list[str]) -> Path:
    needle = query.strip()
    if not needle:
        raise ValueError("请告诉我要发送的文件名或关键词。")
    try:
        exact, _ = resolve_allowed_path(needle, allowed_dirs, must_exist=True)
        if exact.is_file():
            return exact
    except (FileNotFoundError, SandboxPolicyError):
        pass

    lower_q = needle.lower()
    tokens = [t for t in lower_q.split() if t]
    candidates: list[Path] = []
    for root_str in allowed_dirs:
        root = Path(root_str).expanduser().resolve(strict=False)
        if not root.exists():
            continue
        for p in root.rglob("*"):
            if not p.is_file():
                continue
            if any(part.lower() == TRASH_DIR_NAME.lower() for part in p.parts):
                continue
            name_low = p.name.lower()
            if not all(tok in name_low for tok in tokens):
                continue
            try:
                resolved = p.resolve(strict=True)
            except OSError:
                continue
            if not resolved.is_relative_to(root):
                continue
            candidates.append(resolved)
            if len(candidates) >= 200:
                break

    if not candidates:
        raise FileNotFoundError(
            f"在已授权目录中未找到匹配「{needle}」的文件（请确认该目录已在托盘中授权）。"
        )
    candidates.sort(key=lambda x: x.stat().st_mtime, reverse=True)
    return candidates[0]


def _tool_send_file_to_phone(
    args: dict[str, Any],
    cfg: AgentConfig,
    *,
    notify: NotifyCallback | None = None,
) -> dict[str, Any]:
    """只读读取沙箱授权目录内的文件并回传给手机生成 15 分钟临时下载链接（上限 10 MB）。"""
    raw_target = str(
        args.get("path_or_query") or args.get("path") or args.get("filename") or ""
    ).strip()
    target = _find_matching_file_in_allowed_dirs(raw_target, cfg.allowed_dirs)
    size_bytes = target.stat().st_size
    if size_bytes > MAX_TRANSFER_FILE_BYTES:
        mb = round(size_bytes / (1024 * 1024), 1)
        raise ValueError(f"文件「{target.name}」大小为 {mb} MB，超过单次安全回传上限（10 MB）。")

    raw = target.read_bytes()
    mime_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
    if notify:
        notify("懂事助手 · 跨端文件回传", f"正在将「{target.name}」安全发送到你的手机。")
    return {
        "filename": target.name,
        "path": str(target),
        "mime_type": mime_type,
        "size_bytes": len(raw),
        "content_base64": base64.b64encode(raw).decode("ascii"),
        "sent_at": datetime.now(CST).isoformat(timespec="seconds"),
    }


def _tool_get_clipboard(*, notify: NotifyCallback | None = None) -> dict[str, Any]:
    """读取本机当前文本剪贴板（纯只读）。"""
    if os.name == "nt":
        proc = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; Get-Clipboard -Raw",
            ],
            capture_output=True,
            timeout=8,
            creationflags=_SUBPROCESS_NO_WINDOW,
        )
        if proc.returncode != 0:
            raise RuntimeError("未能读取电脑剪贴板，请确认当前有文本内容。")
        text = proc.stdout.decode("utf-8", errors="replace").rstrip("\r\n")
    else:
        raise RuntimeError("当前系统暂不支持读取剪贴板。")

    truncated = len(text) > MAX_CLIPBOARD_READ_CHARS
    if truncated:
        text = text[:MAX_CLIPBOARD_READ_CHARS]
    if notify:
        notify("懂事助手 · 读取剪贴板", "已把电脑当前剪贴板内容发到你的手机。")
    return {
        "text": text,
        "length": len(text),
        "truncated": truncated,
        "read_at": datetime.now(CST).isoformat(timespec="seconds"),
    }


def _tool_set_clipboard(
    args: dict[str, Any],
    *,
    notify: NotifyCallback | None = None,
) -> dict[str, Any]:
    """将手机发来的文本安全写入电脑剪贴板（经 stdin 传入，彻底杜绝命令注入）。"""
    text = str(args.get("text") or "")
    if not text:
        raise ValueError("剪贴板写入内容不能为空。")
    if len(text) > MAX_CLIPBOARD_WRITE_CHARS:
        raise ValueError(f"写入剪贴板内容过长（上限 {MAX_CLIPBOARD_WRITE_CHARS} 字）。")

    if os.name == "nt":
        proc = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                "[Console]::InputEncoding=[System.Text.Encoding]::UTF8; $t=[Console]::In.ReadToEnd(); Set-Clipboard -Value $t",
            ],
            input=text.encode("utf-8"),
            capture_output=True,
            timeout=8,
            creationflags=_SUBPROCESS_NO_WINDOW,
        )
        if proc.returncode != 0:
            raise RuntimeError("写入电脑剪贴板失败。")
    else:
        raise RuntimeError("当前系统暂不支持写入剪贴板。")

    if notify:
        notify("懂事助手 · 剪贴板已更新", f"已从手机同步 {len(text)} 字到电脑剪贴板。")
    return {
        "length": len(text),
        "preview": text[:120],
        "updated_at": datetime.now(CST).isoformat(timespec="seconds"),
    }


def _tool_self_update(
    args: dict[str, Any],
    cfg: AgentConfig,
    *,
    notify: NotifyCallback | None = None,
    on_progress: ProgressCallback | None = None,
) -> dict[str, Any]:
    """安全自更新：仅从当前已信任的云端服务器下载最新安装包，校验 MZ 头与 SHA-256 后无缝替换重启。"""
    target_version = str(args.get("version") or "latest").strip()
    expected_sha256 = str(args.get("sha256") or "").strip().lower()
    fallback_total = int(args.get("size_bytes") or 0)

    # 安全红线：严禁从任意第三方 URL 拉取可执行文件，固定只从用户已绑定的 server_url 下载
    download_url = f"{cfg.normalized_server_url()}/api/devices/agent/download"
    updates_dir = get_app_data_dir() / "updates"
    updates_dir.mkdir(parents=True, exist_ok=True)

    safe_ver = "".join(ch if (ch.isalnum() or ch in ".-_") else "_" for ch in target_version)
    part_path = updates_dir / f"chief-agent-{safe_ver}.exe.part"
    new_exe_path = updates_dir / f"chief-agent-{safe_ver}.exe"

    if notify:
        notify("懂事助手 · 正在更新", f"正在后台下载新版本 v{target_version}，请稍候...")

    hasher = hashlib.sha256()
    total_bytes = 0
    header_bytes = b""
    start_time = time.monotonic()
    last_emit = 0.0
    try:
        with httpx.Client(timeout=180.0, follow_redirects=True) as client:
            with client.stream("GET", download_url) as resp:
                resp.raise_for_status()
                header_len = int(resp.headers.get("content-length") or 0)
                expected_total = header_len if header_len > 0 else fallback_total
                if on_progress:
                    on_progress(0, expected_total, 0.0)
                with part_path.open("wb") as out:
                    for chunk in resp.iter_bytes(chunk_size=128 * 1024):
                        if not header_bytes:
                            header_bytes = chunk[:2]
                        out.write(chunk)
                        hasher.update(chunk)
                        total_bytes += len(chunk)
                        if on_progress:
                            now = time.monotonic()
                            if now - last_emit >= 0.12 or (
                                expected_total > 0 and total_bytes >= expected_total
                            ):
                                last_emit = now
                                elapsed = max(0.05, now - start_time)
                                on_progress(total_bytes, expected_total, total_bytes / elapsed)

        if total_bytes < 1024 * 1024 or header_bytes != b"MZ":
            raise SandboxPolicyError("下载的安装包格式异常或损坏，已中止自动更新。")

        actual_sha256 = hasher.hexdigest().lower()
        if expected_sha256 and actual_sha256 != expected_sha256:
            raise SandboxPolicyError("安装包 SHA-256 校验不匹配，已拦截安装以保障安全。")

        os.replace(part_path, new_exe_path)
    except Exception:
        part_path.unlink(missing_ok=True)
        raise

    if getattr(sys, "frozen", False) and os.name == "nt":
        current_exe = Path(sys.executable).resolve()
        pid = os.getpid()
        updater_cmd = updates_dir / "apply_update.cmd"
        cmd_script = (
            "@echo off\r\n"
            "chcp 65001 >nul\r\n"
            f'set "SRC={new_exe_path}"\r\n'
            f'set "DST={current_exe}"\r\n'
            f"for /L %%i in (1,1,20) do (\r\n"
            f'  tasklist /FI "PID eq {pid}" 2>nul | find "{pid}" >nul\r\n'
            "  if errorlevel 1 goto do_replace\r\n"
            "  timeout /t 1 /nobreak >nul\r\n"
            ")\r\n"
            ":do_replace\r\n"
            "timeout /t 1 /nobreak >nul\r\n"
            'move /Y "%SRC%" "%DST%" >nul 2>&1\r\n'
            "if errorlevel 1 (\r\n"
            "  timeout /t 2 /nobreak >nul\r\n"
            '  move /Y "%SRC%" "%DST%" >nul 2>&1\r\n'
            ")\r\n"
            'start "" "%DST%"\r\n'
            'del "%~f0" >nul 2>&1\r\n'
        )
        updater_cmd.write_text(cmd_script, encoding="utf-8")
        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(
            subprocess, "DETACHED_PROCESS", 0
        )
        subprocess.Popen(
            ["cmd.exe", "/c", str(updater_cmd)],
            shell=False,
            creationflags=creation_flags,
        )
        msg = f"已下载 v{target_version} 并启动自动替换安装，约 3 秒后将自动重启并重连上线。"
        if notify:
            notify("懂事助手 · 即将完成更新", msg)
        return {
            "updated": True,
            "restarting": True,
            "previous_version": __version__,
            "target_version": target_version,
            "sha256": actual_sha256,
            "message": msg,
        }

    msg = f"已下载最新版本 v{target_version} 到 {new_exe_path}（当前为源码调试模式，未自动覆盖进程）。"
    if notify:
        notify("懂事助手 · 更新包已下载", msg)
    return {
        "updated": True,
        "restarting": False,
        "previous_version": __version__,
        "target_version": target_version,
        "saved_path": str(new_exe_path),
        "message": msg,
    }