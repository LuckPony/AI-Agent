from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import psutil

from chief_agent.config import AgentConfig, get_host_metadata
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
]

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
)

_COMMON_VSCODE_PATHS = (
    Path.home() / r"AppData\Local\Programs\Microsoft VS Code\Code.exe",
    Path(r"C:\Program Files\Microsoft VS Code\Code.exe"),
)

NotifyCallback = Callable[[str, str], None]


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


def _find_sunlogin(cfg: AgentConfig) -> Path | None:
    if cfg.sunlogin_exe_path.strip():
        cand = Path(cfg.sunlogin_exe_path.strip()).expanduser()
        if cand.exists() and cand.is_file():
            return cand
    for p in _COMMON_SUNLOGIN_PATHS:
        if p.exists() and p.is_file():
            return p
    return None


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
                "message": "未在默认安装目录找到向日葵客户端，请先在本机安装向日葵或检查安装路径。",
            }
        subprocess.Popen([str(exe)], shell=False)
        msg = f"已安全打开向日葵客户端（原因：{reason}）。"
        if notify:
            notify("AI 首席幕僚 · 远程操作提醒", msg)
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
            notify("AI 首席幕僚 · 远程操作提醒", msg)
        return {"app": app_name, "launched": True, "message": msg}

    if app_name == "explorer":
        if os.name == "nt":
            target_dir = cfg.allowed_dirs[0] if cfg.allowed_dirs else str(Path.home())
            subprocess.Popen(["explorer.exe", target_dir], shell=False)
            msg = f"已打开资源管理器（{target_dir}）。"
            if notify:
                notify("AI 首席幕僚 · 远程操作提醒", msg)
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
        notify("AI 首席幕僚 · 文件已更新", f"已写入文件：{target.name}")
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
        notify("AI 首席幕僚 · 文件已移动", f"{src.name} → {dst.name}")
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
        notify("AI 首席幕僚 · 已移入回收区", f"已将 {target.name} 安全移至 .chief_trash（可随时恢复）")
    return {"original_path": str(target), "trashed_to": str(trashed)}