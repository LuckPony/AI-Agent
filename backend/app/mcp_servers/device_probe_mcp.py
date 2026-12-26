from __future__ import annotations

import asyncio
import hmac
import os
import subprocess
from pathlib import Path
from typing import Any

import uvicorn
from mcp.server.mcpserver import MCPServer
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app.core.calendar_anchor import get_now
from app.core.config import settings
from app.schemas.mcp_contracts import AllowedLaunchApp

mcp = MCPServer("device-probe-mcp")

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
)


def analyze_log_errors(lines: list[str]) -> tuple[bool, str]:
    """扫描日志末尾行中的异常关键字，提取精简报错摘要。"""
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


def read_log_tail_from_path(
    log_path: Path,
    tail_lines: int = 40,
    max_chars: int = 3000,
) -> dict[str, Any]:
    """只读读取指定日志文件末尾 N 行并执行服务端字符截断。"""
    if not log_path.exists() or not log_path.is_file():
        raise FileNotFoundError(f"日志文件不存在：{log_path.name}")

    capped_lines = max(5, min(tail_lines, 120))
    raw_text = log_path.read_text(encoding="utf-8", errors="ignore")
    all_lines = raw_text.splitlines()
    tail = all_lines[-capped_lines:]
    has_error, error_summary = analyze_log_errors(tail)
    joined = "\n".join(tail)
    if len(joined) > max_chars:
        joined = "...[已由 device-probe-mcp 服务端截断]\n" + joined[-max_chars:]

    return {
        "log_file": log_path.name,
        "line_count": len(tail),
        "log_tail": joined,
        "has_error": has_error,
        "error_summary": error_summary,
        "checked_at": get_now().isoformat(),
    }


def _probe_gpu_sync() -> str:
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
        )
    except (FileNotFoundError, OSError):
        return "未检测到 NVIDIA GPU（当前主机无可用 nvidia-smi）"
    except subprocess.TimeoutExpired:
        return "GPU 状态探测超时"

    if proc.returncode != 0 or not proc.stdout.strip():
        return "未检测到 NVIDIA GPU（nvidia-smi 无有效输出）"

    rows: list[str] = []
    for line in proc.stdout.splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) >= 5:
            name, util, mem_used, mem_total, temp = parts[:5]
            rows.append(f"{name} | 利用率 {util}% | 显存 {mem_used}/{mem_total} MB | 温度 {temp}°C")
        elif line.strip():
            rows.append(line.strip())
    return " ; ".join(rows) if rows else "未检测到 NVIDIA GPU"


def _probe_processes_sync() -> list[str]:
    keywords = ("python", "torch", "uvicorn", "sunlogin", "arq")
    try:
        if os.name == "nt":
            proc = subprocess.run(
                ["tasklist", "/FI", "IMAGENAME eq python.exe", "/FO", "CSV", "/NH"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=5,
                check=False,
            )
        else:
            proc = subprocess.run(
                ["ps", "-eo", "pid,pcpu,pmem,comm"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=5,
                check=False,
            )
    except (FileNotFoundError, OSError, subprocess.TimeoutExpired):
        return []

    if proc.returncode != 0 or not proc.stdout.strip():
        return []

    results: list[str] = []
    for line in proc.stdout.splitlines():
        cleaned = line.strip()
        if not cleaned or "no tasks are running" in cleaned.lower():
            continue
        if os.name == "nt":
            parts = [p.strip().strip('"') for p in cleaned.split(",")]
            if len(parts) >= 5:
                results.append(f"{parts[0]} (PID {parts[1]}) · 内存 {parts[4]}")
            else:
                results.append(cleaned[:100])
        else:
            if any(kw in cleaned.lower() for kw in keywords):
                results.append(cleaned[:100])
        if len(results) >= 10:
            break
    return results


async def handle_probe_device_status() -> dict[str, Any]:
    """只读探测当前主机的 GPU 利用率/显存与活跃实验进程列表。"""
    gpu_summary, active_processes = await asyncio.gather(
        asyncio.to_thread(_probe_gpu_sync),
        asyncio.to_thread(_probe_processes_sync),
    )
    return {
        "gpu_summary": gpu_summary,
        "active_processes": active_processes,
        "registered_log_aliases": sorted(settings.device_experiment_log_map.keys()),
        "checked_at": get_now().isoformat(),
    }


async def handle_tail_experiment_log(
    *,
    log_alias: str,
    tail_lines: int = 40,
) -> dict[str, Any]:
    """严格按注册别名白名单读取实验日志末尾（严禁接收模型自由拼接的任意文件路径）。"""
    cleaned_alias = log_alias.strip()
    log_map = settings.device_experiment_log_map
    if cleaned_alias not in log_map:
        available = ", ".join(sorted(log_map.keys())) or "无"
        raise ValueError(
            f"安全门禁拦截：未注册的日志别名「{cleaned_alias}」（当前已注册：{available}）。"
        )
    target_path = log_map[cleaned_alias]
    result = await asyncio.to_thread(read_log_tail_from_path, target_path, tail_lines)
    result["log_alias"] = cleaned_alias
    return result


def _find_sunlogin_exe() -> Path | None:
    configured = settings.sunlogin_exe_path.strip()
    if configured:
        cand = Path(configured).expanduser()
        if cand.exists() and cand.is_file():
            return cand
    for default_path in _COMMON_SUNLOGIN_PATHS:
        if default_path.exists() and default_path.is_file():
            return default_path
    return None


async def handle_launch_whitelisted_app(
    *,
    app: str,
    reason: str,
) -> dict[str, Any]:
    """仅允许通过 AllowedLaunchApp 枚举白名单唤起桌面软件（无 Shell、无自由参数）。"""
    try:
        validated_app = AllowedLaunchApp(app)
    except ValueError as exc:
        allowed = ", ".join(item.value for item in AllowedLaunchApp)
        raise ValueError(
            f"安全红线拦截：禁止启动非白名单应用「{app}」（仅允许：{allowed}）。"
        ) from exc

    if validated_app == AllowedLaunchApp.SUNLOGIN:
        exe_path = _find_sunlogin_exe()
        if exe_path is None:
            return {
                "app": validated_app.value,
                "launched": False,
                "message": (
                    "白名单校验通过，但未找到向日葵客户端可执行文件；"
                    "请在 backend/.env 中配置 SUNLOGIN_EXE_PATH。"
                ),
            }
        subprocess.Popen([str(exe_path)], shell=False)
        return {
            "app": validated_app.value,
            "launched": True,
            "message": f"已按白名单安全唤起向日葵客户端（原因：{reason[:80]}）。",
        }

    raise ValueError(f"暂未实现该白名单应用启动逻辑：{validated_app.value}")


@mcp.tool()
async def probe_device_status() -> dict[str, Any]:
    """只读查看主机 GPU 显存/利用率、温度与活跃 Python/训练进程。"""
    return await handle_probe_device_status()


@mcp.tool()
async def tail_experiment_log(log_alias: str, tail_lines: int = 40) -> dict[str, Any]:
    """按注册别名白名单只读拉取实验日志末尾 N 行及报错摘要。"""
    return await handle_tail_experiment_log(log_alias=log_alias, tail_lines=tail_lines)


@mcp.tool()
async def launch_whitelisted_app(app: str, reason: str) -> dict[str, Any]:
    """按 Enum 白名单安全唤起桌面软件（当前仅开放 sunlogin 向日葵，严禁任意 Shell）。"""
    return await handle_launch_whitelisted_app(app=app, reason=reason)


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
    uvicorn.run(create_app(), host=settings.device_mcp_host, port=8004)