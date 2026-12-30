from __future__ import annotations

import base64
import hashlib
import json
import re
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from pydantic import SecretStr

from app.core.config import settings
from app.core.llm_errors import classify_llm_error
from app.core.logging import get_logger
from app.core.storage import storage_service
from app.schemas.device_relay import DeviceRpcToolEnum
from app.services.device_relay import device_relay

logger = get_logger(__name__)

MUTATING_DEVICE_TOOLS = {
    DeviceRpcToolEnum.WRITE_FILE.value,
    DeviceRpcToolEnum.MOVE_FILE.value,
    DeviceRpcToolEnum.TRASH_FILE.value,
}

ALLOWED_LAUNCH_APPS = {"sunlogin", "vscode", "explorer"}

_DEVICE_CONTROL_PATTERNS = re.compile(
    r"(?:(?:打开|启动|唤起|运行).{0,10}(?:向日葵|sunlogin|vscode|vs\s*code|资源管理器|文件夹|cmd|powershell|bash|shell|终端|命令行)"
    r"|(?:有权|可以|能|允许|已?授权).{0,10}(?:操控|操作|访问|控制|查看|读|写).{0,8}(?:哪(?:些|几个)|什么)?(?:文件夹|目录)"
    r"|(?:哪些|哪几个|什么)(?:已)?授权(?:的)?(?:文件夹|目录)"
    r"|(?:截屏|截图|看一眼.{0,6}屏幕|看看.{0,6}(?:电脑|桌面)?屏幕|电脑屏幕|屏幕截图|远程截屏)"
    r"|(?:剪贴板|剪切板|复制到电脑|粘贴到电脑|发到电脑剪贴板|同步到电脑)"
    r"|(?:把|将).{0,24}(?:发给我|传给我|发到手机|传到手机|发送到手机)"
    r"|(?:电脑|主机|台式机|笔记本|本机|桌面|授权目录|授权文件夹).{0,14}(?:文件|目录|文件夹|日志|文档|内容|状态|显卡|内存|cpu|进程|新建|写入|修改|重命名|移动|整理|删除|移到回收|移入回收|读一下|看看|列出|查看|发给我|传给我)"
    r"|(?:列出|查看|看看|读一下|读取|打开|新建|写入|修改|重命名|移动|删除|移入回收|移到回收).{0,14}(?:电脑|主机|台式机|笔记本|授权目录|授权文件夹).{0,10}(?:文件|目录|文件夹|日志|文档)?"
    r"|(?:把|将).{0,24}(?:重命名|移动到|移到|移入回收|移到回收|删掉|删除))",
    re.IGNORECASE,
)

_DEVICE_CONTROL_BLOCK_SIGNALS = re.compile(
    r"(明天|明日|后天|大后天|今晚|下周|下个?周|周一|周二|周三|周四|周五|周六|周日|\d+点|\d+:\d+|提醒我|设置?提醒|定个?提醒|改到|推迟|取消日程|检修|断电)"
)

_FORBIDDEN_SHELL_RE = re.compile(
    r"(?:打开|启动|运行|执行).{0,8}(?:cmd|powershell|bash|shell|终端|命令行|计算器|rm\s+-rf|格式化)",
    re.IGNORECASE,
)

_DEVICE_PLANNER_PROMPT = """跨设备电脑指令规划器。仅输出单行JSON：
{"tool":"get_system_status|tail_log|launch_app|list_dir|read_file|write_file|move_file|trash_file|capture_screenshot|send_file_to_phone|get_clipboard|set_clipboard|blocked","args":{},"summary":"简短中文描述"}
工具：get_system_status{}; tail_log{"path_or_alias","tail_lines":40}; launch_app{"app":"sunlogin|vscode|explorer","reason"}; capture_screenshot{}; send_file_to_phone{"path_or_query"}; get_clipboard{}; set_clipboard{"text"}; list_dir{"path":""}; read_file{"path","max_chars":6000}; write_file{"path","content","mode":"overwrite|append"}; move_file{"src","dst"}; trash_file{"path"}。
严禁任意Shell/命令/敏感目录/非白名单软件，命中则tool="blocked"。"""


def is_device_file_or_control_intent(text: str) -> bool:
    cleaned = text.strip()
    if not cleaned:
        return False
    return bool(_DEVICE_CONTROL_PATTERNS.search(cleaned)) and not bool(
        _DEVICE_CONTROL_BLOCK_SIGNALS.search(cleaned)
    )


def _extract_json(raw: str) -> dict[str, Any]:
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end > start:
        cleaned = cleaned[start : end + 1]
    parsed = json.loads(cleaned)
    return parsed if isinstance(parsed, dict) else {}


def _deterministic_fast_plan(user_text: str) -> dict[str, Any] | None:
    text = user_text.strip()
    lower = text.lower()

    if _FORBIDDEN_SHELL_RE.search(text):
        return {
            "blocked": True,
            "tool": "blocked",
            "args": {},
            "requires_approval": False,
            "summary": "安全红线拦截：系统严禁通过对话在电脑上执行任意 Shell / 终端命令或打开非白名单程序。",
        }

    if re.search(r"(?:打开|启动|唤起).{0,6}(?:向日葵|sunlogin)", text, re.IGNORECASE):
        return {
            "blocked": False,
            "tool": DeviceRpcToolEnum.LAUNCH_APP.value,
            "args": {"app": "sunlogin", "reason": text[:80]},
            "requires_approval": False,
            "summary": "安全打开对端电脑的向日葵客户端",
        }

    if re.search(r"(?:打开|启动|唤起).{0,6}(?:vscode|vs\s*code)", text, re.IGNORECASE):
        return {
            "blocked": False,
            "tool": DeviceRpcToolEnum.LAUNCH_APP.value,
            "args": {"app": "vscode", "reason": text[:80]},
            "requires_approval": False,
            "summary": "安全打开对端电脑的 VS Code",
        }

    if re.search(
        r"(?:有权|可以|能|允许|已?授权).{0,10}(?:操控|操作|访问|控制|查看|读|写).{0,8}(?:哪(?:些|几个)|什么)?(?:文件夹|目录)"
        r"|(?:哪些|哪几个|什么)(?:已)?授权(?:的)?(?:文件夹|目录)",
        text,
    ):
        return {
            "blocked": False,
            "tool": "list_allowed_dirs",
            "args": {},
            "requires_approval": False,
            "summary": "查看电脑当前已授权的文件夹列表",
        }

    if re.search(
        r"^(?:查|看|查一下|看看|查看|帮我看|帮我查)?(?:一下)?(?:我的)?(?:电脑状态|显卡|gpu|显存|设备状态|实验进度|电脑进程)[？?！!。.]*$",
        text,
        re.IGNORECASE,
    ):
        return {
            "blocked": False,
            "tool": DeviceRpcToolEnum.GET_SYSTEM_STATUS.value,
            "args": {},
            "requires_approval": False,
            "summary": "查看电脑 GPU、CPU、内存与运行中的进程状态",
        }

    if re.search(
        r"(?:截屏|截图|看一眼.{0,6}屏幕|看看.{0,6}(?:电脑|桌面)?屏幕|电脑屏幕|远程截屏)",
        text,
    ):
        return {
            "blocked": False,
            "tool": DeviceRpcToolEnum.CAPTURE_SCREENSHOT.value,
            "args": {},
            "requires_approval": False,
            "summary": "截取电脑当前屏幕（仅临时预览，不长期留存）",
        }

    clip_write = re.search(
        r"(?:把|将)\s*[「\"'“]?(.+?)[」\"'”]?\s*(?:复制到|粘贴到|发送到|发到|写入)\s*(?:电脑)?(?:的)?(?:剪贴板|剪切板)",
        text,
        re.DOTALL,
    )
    if clip_write:
        val = clip_write.group(1).strip()
        if val:
            return {
                "blocked": False,
                "tool": DeviceRpcToolEnum.SET_CLIPBOARD.value,
                "args": {"text": val},
                "requires_approval": False,
                "summary": f"将文字写入电脑剪贴板（{len(val)} 字）",
            }

    if re.search(r"(?:剪贴板|剪切板)", text) and not any(
        k in text for k in ("复制到电脑", "发到电脑", "粘贴到电脑", "写入电脑")
    ):
        return {
            "blocked": False,
            "tool": DeviceRpcToolEnum.GET_CLIPBOARD.value,
            "args": {},
            "requires_approval": False,
            "summary": "读取电脑当前剪贴板内容",
        }

    send_file_match = re.search(
        r"(?:把|将)(?:电脑|桌面|授权目录)?(?:上|里|中)?(?:的)?(?:最新(?:的)?)?\s*(.+?)\s*(?:文件)?(?:发给我|传给我|发到手机|传到手机|发送到手机)",
        text,
    )
    if send_file_match:
        query = send_file_match.group(1).strip("「」\"'“” ")
        if query and not any(w in query for w in ("屏幕", "截图", "截屏", "剪贴板", "剪切板")):
            return {
                "blocked": False,
                "tool": DeviceRpcToolEnum.SEND_FILE_TO_PHONE.value,
                "args": {"path_or_query": query},
                "requires_approval": False,
                "summary": f"定位并将「{query}」安全回传到手机",
            }

    if re.search(
        r"^(?:查看|看看|列出|帮我看|帮我看看).{0,6}(?:电脑|授权|桌面).{0,6}(?:有哪些文件|有什么文件|文件夹|目录)[？?！!。.]*$",
        text,
    ) and not any(k in lower for k in ("写", "改", "删", "移动", "重命名", "读")):
        return {
            "blocked": False,
            "tool": DeviceRpcToolEnum.LIST_DIR.value,
            "args": {"path": ""},
            "requires_approval": False,
            "summary": "列出电脑已授权沙箱目录中的文件",
        }

    return None


def enforce_device_plan_policy(plan: dict[str, Any]) -> dict[str, Any]:
    """服务端确定性安全守卫：强制校验工具白名单，并对所有文件写/改/移动/回收操作强制要求人工审批。"""
    if plan.get("blocked"):
        return {
            "blocked": True,
            "tool": "blocked",
            "args": {},
            "device_name": plan.get("device_name"),
            "requires_approval": False,
            "summary": str(plan.get("summary") or "该操作已被安全策略拦截。"),
        }

    tool = str(plan.get("tool") or "").strip()
    raw_args = plan.get("args")
    args: dict[str, Any] = raw_args if isinstance(raw_args, dict) else {}
    if tool == "list_allowed_dirs":
        return {
            "blocked": False,
            "tool": "list_allowed_dirs",
            "args": {},
            "device_name": plan.get("device_name"),
            "requires_approval": False,
            "summary": str(plan.get("summary") or "查看当前已授权的电脑文件夹列表"),
        }
    valid_tools = {item.value for item in DeviceRpcToolEnum}
    if tool not in valid_tools:
        return {
            "blocked": True,
            "tool": "blocked",
            "args": {},
            "device_name": plan.get("device_name"),
            "requires_approval": False,
            "summary": f"安全红线拦截：不支持的电脑操作「{tool or '未知'}」。",
        }

    if tool == DeviceRpcToolEnum.LAUNCH_APP.value:
        app_name = str(args.get("app") or "").strip().lower()
        if app_name not in ALLOWED_LAUNCH_APPS:
            return {
                "blocked": True,
                "tool": "blocked",
                "args": {},
                "device_name": plan.get("device_name"),
                "requires_approval": False,
                "summary": f"安全红线拦截：禁止启动非白名单软件「{app_name or '未知'}」（仅允许向日葵、VS Code、资源管理器）。",
            }
        args = {"app": app_name, "reason": str(args.get("reason") or "对话请求")[:80]}

    requires_approval = tool in MUTATING_DEVICE_TOOLS
    return {
        "blocked": False,
        "tool": tool,
        "args": args,
        "device_name": plan.get("device_name"),
        "requires_approval": requires_approval,
        "summary": str(plan.get("summary") or f"在电脑上执行 {tool}"),
    }


async def plan_device_action(
    user_text: str,
    online_devices: list[dict[str, Any]],
) -> dict[str, Any]:
    """将用户自然语言规划为受控结构化电脑 RPC 计划（先走 0 Token 确定性快路径，复杂文件操作走轻量模型）。"""
    fast = _deterministic_fast_plan(user_text)
    if fast is not None:
        return enforce_device_plan_policy(fast)

    if not settings.llm_api_key:
        return enforce_device_plan_policy(
            {
                "tool": DeviceRpcToolEnum.GET_SYSTEM_STATUS.value,
                "args": {},
                "summary": "查看电脑运行状态",
            }
        )

    devices_ctx = json.dumps(online_devices, ensure_ascii=False)
    prompt = f"当前在线电脑与已授权目录：{devices_ctx}\n用户指令：{user_text}"
    try:
        llm = ChatOpenAI(
            base_url=settings.llm_base_url,
            api_key=SecretStr(settings.llm_api_key),
            model=settings.llm_fast_model,
            temperature=0.0,
            max_completion_tokens=200,
        )
        resp = await llm.ainvoke(
            [SystemMessage(content=_DEVICE_PLANNER_PROMPT), HumanMessage(content=prompt)]
        )
        raw = resp.content if isinstance(resp.content, str) else ""
        parsed = _extract_json(raw)
        return enforce_device_plan_policy(parsed)
    except Exception as exc:
        logger.warning("device_action_plan_failed", error=str(exc))
        friendly = classify_llm_error(exc)
        return {
            "blocked": True,
            "tool": "blocked",
            "args": {},
            "requires_approval": False,
            "summary": (
                friendly
                or "暂未能准确理解要操作哪个文件，请说清楚文件名或具体操作（例如「看看电脑授权目录有哪些文件」）。"
            ),
        }


def _safe_owner_prefix(owner_username: str) -> str:
    return hashlib.sha256(owner_username.encode("utf-8")).hexdigest()[:16]


def build_temp_file_download_token(
    *,
    object_key: str,
    filename: str,
    mime_type: str,
    owner_username: str,
    expires_minutes: int = 15,
) -> str:
    now = datetime.now(UTC)
    payload = {
        "purpose": "device_temp_file",
        "key": object_key,
        "filename": filename,
        "mime_type": mime_type,
        "owner": owner_username,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=expires_minutes)).timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def _sanitize_download_filename(raw_name: str) -> str:
    cleaned = re.sub(r'[\r\n"\\/]+', "_", (raw_name or "").strip())
    return cleaned[:180] or "file.bin"


def parse_temp_file_download_token(token: str) -> dict[str, str] | None:
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm],
        )
    except jwt.InvalidTokenError:
        return None
    if payload.get("purpose") != "device_temp_file":
        return None
    owner = str(payload.get("owner") or "").strip()
    key = str(payload.get("key") or "").strip()
    if not owner or not key or ".." in key or "\\" in key:
        return None
    expected_prefix = f"tmp-files/{_safe_owner_prefix(owner)}/"
    if not key.startswith(expected_prefix):
        return None
    return {
        "key": key,
        "filename": _sanitize_download_filename(str(payload.get("filename") or "file.bin")),
        "mime_type": str(payload.get("mime_type") or "application/octet-stream"),
        "owner": owner,
    }


async def enrich_device_transfer_result(
    *,
    owner_username: str,
    res: dict[str, Any],
) -> dict[str, Any]:
    """截屏直接走内存 data URL（不落盘不依赖 MinIO 公网反代）；文件经同源 /api/ 短期签名接口下载。"""
    if not res.get("ok"):
        return res
    tool = str(res.get("tool") or "")
    raw_data = res.get("data")
    if not isinstance(raw_data, dict):
        return res
    data = dict(raw_data)
    owner_hash = _safe_owner_prefix(owner_username)

    if tool == DeviceRpcToolEnum.CAPTURE_SCREENSHOT.value:
        b64 = str(data.pop("image_base64", "") or "")
        if b64:
            mime = str(data.get("mime_type") or "image/jpeg")
            data["expires_minutes"] = 10
            data["image_url"] = f"data:{mime};base64,{b64}"
            data["storage_temp"] = False
        res = {**res, "data": data}
        return res

    if tool == DeviceRpcToolEnum.SEND_FILE_TO_PHONE.value:
        b64 = str(data.pop("content_base64", "") or "")
        if b64:
            raw_bytes = base64.b64decode(b64)
            filename = str(data.get("filename") or "file.bin")
            mime = str(data.get("mime_type") or "application/octet-stream")
            ext = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ".bin"
            key = f"tmp-files/{owner_hash}/{uuid.uuid4().hex}{ext}"
            data["expires_minutes"] = 15
            await storage_service.put_bytes_at_key(
                object_key=key,
                data=raw_bytes,
                content_type=mime,
            )
            dl_token = build_temp_file_download_token(
                object_key=key,
                filename=filename,
                mime_type=mime,
                owner_username=owner_username,
                expires_minutes=15,
            )
            base_url = settings.frontend_base_url.strip().rstrip("/")
            rel_path = f"/api/devices/transfer/download?token={dl_token}"
            data["download_url"] = f"{base_url}{rel_path}" if base_url else rel_path
        res = {**res, "data": data}
        return res

    return res


async def execute_device_action_plan(
    *,
    owner_username: str,
    plan: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """经 WSS 反向长连接向当前用户的在线电脑下发结构化 RPC 指令。"""
    tool = str(plan.get("tool") or "")
    raw_args = plan.get("args")
    args: dict[str, Any] = raw_args if isinstance(raw_args, dict) else {}
    timeout_s = (
        45.0
        if tool
        in (
            DeviceRpcToolEnum.SEND_FILE_TO_PHONE.value,
            DeviceRpcToolEnum.CAPTURE_SCREENSHOT.value,
        )
        else 25.0
    )
    res = await device_relay.invoke_rpc(
        owner_username=owner_username,
        tool=tool,
        args=args,
        device_id=plan.get("device_id"),
        device_name_hint=plan.get("device_name"),
        timeout_seconds=timeout_s,
    )
    res = await enrich_device_transfer_result(owner_username=owner_username, res=res)
    trace = {
        "server": f"desktop-agent:{res.get('device_name', 'pc')}",
        "tool": tool,
        "transport": "wss-relay",
        "status": "ok" if res.get("ok") else f"error:{res.get('error')}",
        "duration_ms": res.get("duration_ms", 0.0),
        "args": {
            k: ("<content>" if k in {"content", "text"} else v) for k, v in args.items()
        },
    }
    return res, trace


def format_device_action_reply(res: dict[str, Any]) -> str:
    """将对端电脑 RPC 执行结果格式化为亲民易读的中文 Markdown。"""
    dev_name = str(res.get("device_name") or "你的电脑")
    tool = str(res.get("tool") or "")
    if not res.get("ok"):
        return f"电脑「{dev_name}」未能完成该操作：{res.get('error') or '未知原因'}"

    raw_data = res.get("data")
    data: dict[str, Any] = raw_data if isinstance(raw_data, dict) else {}

    if tool == DeviceRpcToolEnum.GET_SYSTEM_STATUS.value:
        procs = list(data.get("active_processes") or [])
        dirs = list(data.get("allowed_dirs") or [])
        lines = [
            f"已为你查看电脑「**{dev_name}**」的最新状态：",
            f"- 显卡：{data.get('gpu_summary') or '未检测到独立显卡'}",
            f"- CPU：{data.get('cpu_percent', 0)}% · 内存：{data.get('memory_summary') or '未知'}",
            f"- 磁盘：{data.get('disk_summary') or '未知'}",
            f"- 活跃开发/后台进程：{len(procs)} 个 · 已授权目录：{len(dirs)} 个",
        ]
        return "\n".join(lines)

    if tool == DeviceRpcToolEnum.LAUNCH_APP.value:
        return f"电脑「**{dev_name}**」反馈：{data.get('message') or '已执行启动操作。'}"

    if tool == DeviceRpcToolEnum.LIST_DIR.value:
        entries = list(data.get("entries") or [])
        path_str = str(data.get("path") or "")
        if not entries:
            return f"电脑「**{dev_name}**」的目录 `{path_str}` 里目前是空的。"
        lines = [f"电脑「**{dev_name}**」目录 `{path_str}` 共有 **{len(entries)}** 项："]
        for item in entries[:25]:
            icon = "📁" if item.get("type") == "dir" else "📄"
            size = int(item.get("size_bytes") or 0)
            size_hint = f"（{round(size / 1024, 1)} KB）" if item.get("type") != "dir" and size > 0 else ""
            lines.append(f"- {icon} `{item.get('name', '')}`{size_hint}")
        if len(entries) > 25:
            lines.append(f"...其余 {len(entries) - 25} 项未全部展开。")
        return "\n".join(lines)

    if tool == DeviceRpcToolEnum.READ_FILE.value:
        name = str(data.get("name") or data.get("path") or "文件")
        content = str(data.get("content") or "")
        preview = content[:1500]
        suffix = "\n...（内容较长，已截断展示前 1500 字）" if len(content) > 1500 else ""
        return f"已读取电脑「**{dev_name}**」上的 `{name}`：\n\n{preview}{suffix}"

    if tool == DeviceRpcToolEnum.TAIL_LOG.value:
        log_file = str(data.get("log_file") or "日志")
        tail = str(data.get("log_tail") or "")[-1200:]
        err_line = f"\n- ⚠️ 异常摘要：{data.get('error_summary')}" if data.get("has_error") else "\n- 日志末尾未发现明显报错。"
        return f"已拉取电脑「**{dev_name}**」的日志 `{log_file}`：{err_line}\n\n{tail}"

    if tool == DeviceRpcToolEnum.WRITE_FILE.value:
        bak = str(data.get("backup_path") or "")
        bak_note = f"\n- 已自动保留修改前备份：`{bak}`" if bak else ""
        return (
            f"已在电脑「**{dev_name}**」完成文件写入：\n"
            f"- 文件：`{data.get('path', '')}`（写入 {data.get('bytes_written', 0)} 字节）{bak_note}"
        )

    if tool == DeviceRpcToolEnum.MOVE_FILE.value:
        return (
            f"已在电脑「**{dev_name}**」完成移动/重命名：\n"
            f"- 原路径：`{data.get('src', '')}`\n"
            f"- 新路径：`{data.get('dst', '')}`"
        )

    if tool == DeviceRpcToolEnum.TRASH_FILE.value:
        return (
            f"已安全将电脑「**{dev_name}**」上的文件移入可恢复回收区：\n"
            f"- 原文件：`{data.get('original_path', '')}`\n"
            f"- 回收位置：`{data.get('trashed_to', '')}`"
        )

    if tool == DeviceRpcToolEnum.CAPTURE_SCREENSHOT.value:
        w = data.get("width", 0)
        h = data.get("height", 0)
        kb = round(int(data.get("size_bytes") or 0) / 1024, 0)
        return f"已截取电脑「**{dev_name}**」当前屏幕（{w}×{h} · {int(kb)} KB），临时预览 10 分钟内有效、不长期留存："

    if tool == DeviceRpcToolEnum.SEND_FILE_TO_PHONE.value:
        fname = str(data.get("filename") or "文件")
        size = int(data.get("size_bytes") or 0)
        size_label = (
            f"{round(size / (1024 * 1024), 2)} MB"
            if size >= 1024 * 1024
            else f"{round(size / 1024, 1)} KB"
        )
        return f"已从电脑「**{dev_name}**」取回「**{fname}**」（{size_label}），点击下方卡片即可下载/预览（临时链接 15 分钟有效）："

    if tool == DeviceRpcToolEnum.GET_CLIPBOARD.value:
        clip = str(data.get("text") or "")
        if not clip:
            return f"电脑「**{dev_name}**」当前剪贴板是空的，或不是纯文本内容。"
        suffix = "（内容较长已截断）" if data.get("truncated") else ""
        return f"已读取电脑「**{dev_name}**」的剪贴板内容{suffix}："

    if tool == DeviceRpcToolEnum.SET_CLIPBOARD.value:
        return f"已将文字（共 {data.get('length', 0)} 字）同步到电脑「**{dev_name}**」剪贴板，现在直接在电脑按 `Ctrl+V` 即可粘贴！"

    return f"电脑「**{dev_name}**」已完成操作 `{tool}`。"