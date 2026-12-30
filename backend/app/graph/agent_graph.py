from __future__ import annotations

import json
import re
import time
import uuid
from contextvars import ContextVar
from datetime import datetime, timedelta
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from pydantic import SecretStr, ValidationError

from app.core.calendar_anchor import build_anchored_calendar_table, get_local_tz, get_now
from app.core.checkpointer import get_checkpointer
from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.core.hashing import compute_content_hash, compute_watermark_ratio, count_tokens
from app.core.llm_errors import classify_llm_error
from app.core.logging import get_logger
from app.graph.state import AgentState
from app.models.event import Event
from app.repositories.event_repo import EventRepository
from app.repositories.ledger_repo import (
    ContentHashRepository,
    LedgerRepository,
    TraceRepository,
    build_event_snapshot,
)
from app.repositories.user_repo import IntegrationRepository, UserRepository
from app.schemas.agent_intent import (
    EventAction,
    ParsedIntentPayload,
    validate_intent_semantics,
)
from app.schemas.approval import ApprovalType
from app.services.analytics_service import (
    build_weekly_analytics,
    evaluate_day_capacity_overload,
    generate_weekly_report,
)
from app.services.calendar_service import get_sunday_week_bounds
from app.services.communication_service import generate_communication_draft
from app.services.device_agent_service import (
    execute_device_action_plan,
    format_device_action_reply,
    is_device_file_or_control_intent,
    plan_device_action,
)
from app.services.device_relay import DeviceOfflineError, device_relay
from app.services.github_query_service import query_user_github_status_and_commits
from app.services.mcp_client import mcp_client
from app.services.tenant_integrations import resolve_user_device_config
from app.services.weather_service import (
    extract_weather_query_params,
    fetch_weather_snapshot,
    format_weather_chat_reply,
    search_cities,
)

logger = get_logger(__name__)

_active_owner_var: ContextVar[str] = ContextVar("active_owner_username", default="admin")

MAX_SELF_CORRECTION_RETRIES = 2

SYSTEM_PROMPT_TEMPLATE = """日程解析器。按周历表仅输出单行合法JSON（无多余文字），省略为null/默认值的可选字段以省Token：
{calendar_table}
字段：action(必填:create|update|cancel|query|workspace_query|ignore), title, start_time/end_time(ISO+08:00), location, notes, authority_level(high答辩/导师/面试/硬DDL|medium默认|low杂事), is_hard_ddl(bool), estimated_minutes(5-720,默认60), depends_on_titles([]), query_scope(today|tomorrow|week|next_week|last_week|unfinished), reply_hint, reason。
规则：查GitHub/commit→workspace_query；查日程/待办→query；未来日程/短句如"下午6点下班"→create(“X分钟/小时后”按现在+偏移算)；改期→update；取消→cancel；闲聊/已发生→ignore并温和写reply_hint(勿提“未加入日程”)。"""

RECALL_SYSTEM_PROMPT = """你是懂事助手。严格基于检索到的历史复盘用简洁中文作答（不编造），指出事件标题、核心感悟、遗留问题；若有预估与实际耗时差异顺带提醒。"""

CASUAL_CHAT_SYSTEM_PROMPT = """你是懂事助手（日程与电脑助理+温暖伙伴）。用户正在闲聊或叙旧，请用自然真诚的中文回复2~4句。勿编造已创建/修改/查询任何日程、代码或电脑操作，勿说“未加入日程”。"""

_TRAILING_PUNCT_RE = re.compile(r"[？?！!。.,，、\s]+$")

_ANALYTICS_PATTERNS = re.compile(
    r"(?:(?:生成|写一下|写一份|出一下|出一份|汇总|总结|帮我写|帮我生成).{0,8}周报"
    r"|^周报草稿$|^本周周报$|^自动周报$"
    r"|(?:分析|看看|查一下|查看|评估|帮我看|帮我分析).{0,10}(?:负载|超载|带宽|容量|工时偏差|工时校准|耗时偏差|效率分析|每周分析)"
    r"|(?:预估|估算).{0,4}(?:vs|和|与|对比).{0,4}(?:实际|耗时|工时)"
    r"|(?:工时校准|工时偏差|个人容量|带宽分析|负载分析))"
)
_ANALYTICS_BLOCK_SIGNALS = re.compile(
    r"(明天|明日|后天|大后天|今晚|下周[一二三四五六日]|周[一二三四五六日]|\d+点|\d+:\d+|提交|交周报|提醒我|设置?提醒|定个?提醒|改到|推迟|取消)"
)

_QUERY_PATTERNS = re.compile(
    r"(?:^(?:我)?(?:本周|这周|下周|上周|今天|今日|明天|明日|后天|最近|近期)?(?:的)?(?:周计划|计划表|日程表|日程|安排|计划|任务|待办|事项)(?:有哪些|是什么|怎么样|如何|吗|呢)?$"
    r"|查日程|查计划|查安排|查待办"
    r"|(?:最近|近期|这几天|今天|今日|明天|明日|本周|这周|下周).{0,6}(?:安排|日程|计划|任务|待办)(?:.{0,4}(?:怎么样|如何|有哪些|是什么|忙不忙|多不多|情况|吗|呢)|$)"
    r"|(?:查看|查一下|查查|看看|看下|列出|展示|显示|打开|帮我看|帮我查|告诉我|说一下).{0,10}(?:周计划|计划表|日程表|日程|安排|计划|任务|待办|事项|未完成|进度|完成情况)"
    r"|(?:有什么|有啥|都有什么|都有啥|有哪些|干啥|干什么|干嘛|做什么|要做啥|要做什么|要干啥|要干什么|要干嘛|还有什么|还有啥|还剩|剩下)(?:.{0,8}(?:安排|计划|日程|事|任务|待办|事项|没做|没完成))?"
    r"|(?:完成了吗|做完了吗|搞定了吗|都完成了吗|都做完了吗|有没有完成|完成情况|没完成|没做完|忙不忙|空不空)"
    r"|未完成(?:的)?(?:事项|任务|日程)?)"
)
_QUERY_BLOCK_SIGNALS = re.compile(
    r"(整理|提交|开会|组会|例会|答辩|面试|评审|汇报|报销|修改|推迟|改到|取消|提醒我|设置?提醒|定个?提醒|记得|买|上传|发送|参加|检查|准备|联调|检修)"
)
_RECALL_PATTERNS = re.compile(
    r"(?:(?:上次|之前|历史|过去|以前|回忆|回顾|检索|捞出|查一下|帮我查).{0,16}(?:复盘|感悟|总结|遗留|问题|教训|经验|笔记|知识库|提了什么|说了什么|记录了什么)"
    r"|(?:复盘|感悟|遗留问题|知识库).{0,10}(?:记录|回忆|检索|搜索|查|看|有哪些|是什么))"
)
_RECALL_BLOCK_SIGNALS = re.compile(
    r"(明天|明日|后天|大后天|今晚|下周|\d+点|\d+:\d+|提醒我|设置?提醒|定个?提醒|改到|推迟|取消)"
)
_DEVICE_PROBE_PATTERNS = re.compile(
    r"(?:(?:打开|启动|唤起|运行).{0,8}(?:向日葵|sunlogin|cmd|powershell|bash|shell|终端|计算器|命令行)"
    r"|(?:查一下|看看|查看|巡检|检测|获取|帮我看|帮我查).{0,10}(?:gpu|显卡|显存|实验进度|训练进度|训练日志|实验日志|电脑状态|服务器状态|进程)"
    r"|^(?:查|看)?(?:gpu|显卡|显存|实验进度|训练日志|实验日志|电脑状态|设备巡检)$)",
    re.IGNORECASE,
)
_DEVICE_PROBE_BLOCK_SIGNALS = re.compile(
    r"(明天|明日|后天|大后天|今晚|下周|下个?周|周一|周二|周三|周四|周五|周六|周日|\d+点|\d+:\d+|提醒我|设置?提醒|定个?提醒|改到|推迟|取消|检修|断电)"
)
_WORKSPACE_QUERY_PATTERNS = re.compile(
    r"(?:(?:绑定|关联|连接).{0,6}github|github.{0,8}(?:绑定|关联|连接|状态|连上|连好)"
    r"|(?:今天|今日|本周|这周|一周|近\s*7\s*天|最近).{0,8}(?:(?:有多少|有几次|有几条).{0,4}(?:commit|提交|代码)|(?:commit|提交).{0,8}(?:多少|几次|几条|了吗|没有|记录|次数|代码))"
    r"|commit.{0,6}(?:多少|几次|几条|记录|统计|次数))",
    re.IGNORECASE,
)
_WORKSPACE_QUERY_BLOCK_SIGNALS = re.compile(
    r"(明天|明日|后天|大后天|今晚|下周|下个?周|周一|周二|周三|周四|周五|周六|周日|\d+点|\d+:\d+|提醒我|设置?提醒|定个?提醒|改到|推迟|取消)"
)
_WEATHER_QUERY_PATTERNS = re.compile(
    r"(?:天气|气温|温度|风速|风力|降雨|会(?:不会)?下雨|有(?:没有)?雨|会(?:不会)?下雪|冷不冷|热不热|带伞|刮风)"
)
_WEATHER_EXCLAIM_RE = re.compile(
    r"天气(?:真|挺|好|太)(?:好|不错|棒|舒服|糟糕|差)"
)
_WEATHER_BLOCK_SIGNALS = re.compile(
    r"(?:\d+点|\d+:\d+|提醒我|设置?提醒|定个?提醒|开会|组会|改到|推迟|取消|记得|写代码|汇报)"
)
_LAUNCH_INTENT_RE = re.compile(r"(?:打开|启动|唤起|运行)", re.IGNORECASE)
_NOISE_PATTERNS = re.compile(
    r"(?:^(?:谢谢|多谢|感谢|辛苦了|收到|ok|OK|嗯嗯|哈哈)"
    r"|^(?:好的|好滴|好哒|好|对|是的|行|可以|没错|嗯)[呀啊啦呢哦嘛吧！!。.,，、\s]*$)"
)
_EVENT_SIGNALS = re.compile(
    r"(明天|明日|后天|大后天|今晚|下周|本周|周一|周二|周三|周四|周五|周六|周日|\d+点|\d+:\d+|提交|开会|组会|例会|答辩|面试|评审|(提醒我|设置?提醒|定个?提醒)|记得|报销|修改|推迟|改到|取消|依赖|通知|邮件|微信|汇报|实验|检查)"
)
# 严格业务信号红线：只要命中任何日程/周报/复盘/GitHub/跨设备控制关键词，严禁进入直接闲聊 LLM 节点
_BUSINESS_GUARD_SIGNALS = re.compile(
    r"(明天|明日|后天|大后天|今晚|下周|本周|这周|上周|周一|周二|周三|周四|周五|周六|周日|\d+点|\d+:\d+"
    r"|日程|安排|计划|待办|任务|ddl|截止|提交|开会|组会|例会|答辩|面试|评审|(?:提醒我|设置?提醒|定个?提醒)|记得|报销|修改|推迟|改到|取消|顺延|依赖|汇报"
    r"|周报|负荷|负载|超载|容量|工时|效率分析|复盘|遗留|知识库|账本"
    r"|github|commit|代码|仓库|notion|飞书"
    r"|电脑|服务器|显卡|gpu|显存|训练|实验|日志|向日葵|sunlogin|vscode|文件|目录|文件夹|删除|删掉|移动|重命名|写入|读取)",
    re.IGNORECASE,
)
_CASUAL_CHAT_PATTERNS = re.compile(
    r"(?:^(?:你好|您好|哈喽|嗨|在吗|在不在|早安|晚安|早上好|中午好|下午好|晚上好|hello|hi)\b"
    r"|叙旧|聊聊天|聊聊|陪我聊|陪我说说话|随便聊|聊点别的"
    r"|想起|想起了|回忆起|怀念|当年|那时候|以前.*的时候|好久不见|老朋友"
    r"|今天.*好累|太累了|好累|累死了|不想干活|烦死了|好烦|压力好大|有点迷茫|迷茫|emo|难过|崩溃|失眠|好开心|挺开心|太爽了|不顺利|心情不好|好难受|焦虑"
    r"|讲个笑话|说个笑话|安慰我|鼓励我|夸夸我|无聊|推荐.*(?:电影|书|歌|音乐|剧|美食|好吃)"
    r"|你是谁|你叫什么|你能(?:做|干)(?:些)?什么|你能干啥|你有什么功能|你会什么|介绍一下你自己"
    r"|怎么看待|你觉得.*怎么样|人生|梦想|青春|天气(?:真|如何|怎么样))",
    re.IGNORECASE,
)


def _is_casual_chat(text: str) -> bool:
    """仅当明确属于闲聊/叙旧/寒暄且完全不含任何业务关键词时，才直接走 casual_chat_node。"""
    normalized = _strip_query_text(text)
    if not normalized:
        return False
    if _BUSINESS_GUARD_SIGNALS.search(normalized):
        return False
    return bool(_CASUAL_CHAT_PATTERNS.search(normalized))


def _strip_query_text(text: str) -> str:
    return _TRAILING_PUNCT_RE.sub("", text.strip())


def _is_analytics_or_report(text: str) -> bool:
    """精确率优先的周度分析/工时校准/周报草稿路由判定（严禁误杀“下周五提交周报”类建单）。"""
    normalized = _strip_query_text(text)
    if not normalized:
        return False
    return bool(_ANALYTICS_PATTERNS.search(normalized)) and not bool(
        _ANALYTICS_BLOCK_SIGNALS.search(normalized)
    )


def _is_query_schedule(text: str) -> bool:
    """精确率优先的日程查询判定：兼容语音末尾标点与自然口语，同时防误杀真实建单。"""
    normalized = _strip_query_text(text)
    if not normalized:
        return False
    return bool(_QUERY_PATTERNS.search(normalized)) and not bool(
        _QUERY_BLOCK_SIGNALS.search(normalized)
    )


def _is_knowledge_recall(text: str) -> bool:
    """精确率优先的复盘记忆召回意图判定：带未来排期时间词时严禁劫持建单。"""
    normalized = _strip_query_text(text)
    return bool(_RECALL_PATTERNS.search(normalized)) and not bool(
        _RECALL_BLOCK_SIGNALS.search(normalized)
    )


def _is_device_probe(text: str) -> bool:
    """精确率优先的跨设备巡检/白名单启动/沙箱文件操作意图判定：带未来排期词时绝不劫持建单。"""
    normalized = _strip_query_text(text)
    if is_device_file_or_control_intent(normalized):
        return True
    return bool(_DEVICE_PROBE_PATTERNS.search(normalized)) and not bool(
        _DEVICE_PROBE_BLOCK_SIGNALS.search(normalized)
    )


def _is_workspace_query(text: str) -> bool:
    """精确率优先的 GitHub 绑定状态与 Commit 次数查询判定（避免误杀未来提交代码日程）。"""
    normalized = _strip_query_text(text)
    if not normalized:
        return False
    return bool(_WORKSPACE_QUERY_PATTERNS.search(normalized)) and not bool(
        _WORKSPACE_QUERY_BLOCK_SIGNALS.search(normalized)
    )


def _is_weather_query(text: str) -> bool:
    """精确率优先的天气查询判定（0 Token 直连天气服务，排除感叹闲聊与排期提醒）。"""
    normalized = _strip_query_text(text)
    if not normalized:
        return False
    if _WEATHER_EXCLAIM_RE.search(normalized) and not re.search(
        r"(?:怎么样|如何|几度|多少度|下雨|风速|查|看|吗|呢|\?)", normalized
    ):
        return False
    return bool(_WEATHER_QUERY_PATTERNS.search(normalized)) and not bool(
        _WEATHER_BLOCK_SIGNALS.search(normalized)
    )


def _serialize_event(ev: Event) -> dict[str, Any]:
    return {
        "id": str(ev.id),
        "title": ev.title,
        "start_time": ev.start_time.isoformat() if ev.start_time else None,
        "end_time": ev.end_time.isoformat() if ev.end_time else None,
        "location": ev.location,
        "source_type": ev.source_type,
        "source_text": ev.source_text,
        "image_object_key": ev.image_object_key,
        "image_url": None,
        "notes": ev.notes,
        "status": ev.status,
        "authority_level": ev.authority_level,
        "is_hard_ddl": ev.is_hard_ddl,
        "estimated_minutes": ev.estimated_minutes,
        "actual_minutes": ev.actual_minutes,
        "probe_log_alias": ev.probe_log_alias,
        "version": ev.version,
        "created_at": ev.created_at.isoformat(timespec="seconds"),
        "updated_at": ev.updated_at.isoformat(timespec="seconds"),
    }


def _get_llm(fast: bool = False) -> ChatOpenAI:
    if not settings.llm_api_key:
        raise RuntimeError("未配置 LLM_API_KEY，请检查 backend/.env 文件。")
    return ChatOpenAI(
        base_url=settings.llm_base_url,
        api_key=SecretStr(settings.llm_api_key),
        model=settings.llm_fast_model if fast else settings.llm_model,
        temperature=0.0 if fast else settings.llm_temperature,
        max_completion_tokens=280 if fast else 380,
    )


def _extract_json_block(raw: str) -> dict[str, Any]:
    cleaned = raw.strip()
    fence_match = re.search(
        r"```(?:json)?\s*(.*?)\s*```",
        cleaned,
        re.DOTALL | re.IGNORECASE,
    )
    if fence_match:
        cleaned = fence_match.group(1).strip()
    data = json.loads(cleaned)
    if not isinstance(data, dict):
        raise ValueError("LLM 输出必须是 JSON 对象。")
    return data


async def _invoke_llm(messages: list[SystemMessage | HumanMessage], fast: bool = False) -> Any:
    llm = _get_llm(fast=fast)
    return await llm.ainvoke(messages)


async def _lookup_content_hash(
    content_hash: str,
    *,
    owner_username: str | None = None,
) -> tuple[int, dict[str, Any]] | None:
    owner = owner_username or _active_owner_var.get()
    async with AsyncSessionLocal() as session:
        repo = ContentHashRepository(session)
        found = await repo.find_and_touch(content_hash, owner_username=owner)
        if found is None:
            return None
        record, event = found
        return record.hit_count, _serialize_event(event)


async def _query_events_in_range(
    start_dt: datetime,
    end_dt: datetime,
    *,
    owner_username: str | None = None,
) -> list[dict[str, Any]]:
    owner = owner_username or _active_owner_var.get()
    async with AsyncSessionLocal() as session:
        repo = EventRepository(session)
        rows = await repo.list_events_in_range(start_dt, end_dt, owner_username=owner)
        return [_serialize_event(r) for r in rows]


async def _build_weekly_plan_payload(
    now_dt: datetime,
    week_offset: int = 0,
    *,
    owner_username: str | None = None,
) -> dict[str, Any] | tuple[dict[str, Any] | None, dict[str, Any]] | None:
    _ = now_dt
    owner = owner_username or _active_owner_var.get()
    try:
        return await mcp_client.get_weekly_plan(
            week_offset=week_offset,
            owner_username=owner,
        )
    except Exception as exc:
        logger.warning("weekly_plan_query_skipped", error=str(exc))
        return None


async def _search_knowledge_via_mcp(
    query: str,
    top_k: int = 3,
    *,
    owner_username: str | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    owner = owner_username or _active_owner_var.get()
    return await mcp_client.search_reflections(
        query=query,
        top_k=top_k,
        owner_username=owner,
    )


async def _probe_device_via_mcp(
    log_alias: str | None = None,
    *,
    owner_username: str = "",
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    calls: list[dict[str, Any]] = []
    status_data, status_trace = await mcp_client.probe_device_status(
        owner_username=owner_username
    )
    calls.append(status_trace)

    if str(status_trace.get("status", "")).startswith("error:") and not status_data.get(
        "gpu_summary"
    ):
        return {
            "error": str(status_data.get("error") or status_trace["status"]),
            "unconfigured": bool(status_data.get("unconfigured")),
        }, calls

    result: dict[str, Any] = {
        "gpu_summary": str(status_data.get("gpu_summary") or "未获取到 GPU 信息"),
        "active_processes": list(status_data.get("active_processes") or []),
        "registered_log_aliases": list(status_data.get("registered_log_aliases") or []),
        "checked_at": str(status_data.get("checked_at") or get_now().isoformat()),
        "log_alias": log_alias,
        "log_tail": "",
        "has_error": False,
        "error_summary": "",
    }
    if log_alias:
        log_data, log_trace = await mcp_client.tail_experiment_log(
            log_alias=log_alias,
            tail_lines=30,
            owner_username=owner_username,
        )
        calls.append(log_trace)
        if log_data and not log_data.get("error"):
            result["log_tail"] = str(log_data.get("log_tail") or "")
            result["has_error"] = bool(log_data.get("has_error"))
            result["error_summary"] = str(log_data.get("error_summary") or "")
        elif str(log_trace.get("status", "")).startswith("error:"):
            result["error_summary"] = str(log_trace["status"]).removeprefix("error:")
    return result, calls


async def _launch_app_via_mcp(
    app: str,
    reason: str,
    *,
    owner_username: str = "",
) -> tuple[dict[str, Any], dict[str, Any]]:
    return await mcp_client.launch_whitelisted_app(
        app=app,
        reason=reason,
        owner_username=owner_username,
    )


async def _query_user_github_workspace(
    owner_username: str,
    query_text: str,
) -> dict[str, Any]:
    return await query_user_github_status_and_commits(owner_username, query_text)


async def _query_user_weather(owner_username: str, user_text: str) -> dict[str, Any]:
    """根据用户提问中的城市或已保存位置查询实时/明日天气（严格按租户隔离）。"""
    day_offset, city_candidate = extract_weather_query_params(user_text)
    lat: float | None = None
    lon: float | None = None
    city_name = ""

    if city_candidate:
        candidates = await search_cities(city_candidate, count=1)
        if not candidates:
            return {
                "configured": True,
                "error": f"暂时没查到「{city_candidate}」的天气坐标，请换个常用城市名再试试。",
            }
        lat = float(candidates[0]["latitude"])
        lon = float(candidates[0]["longitude"])
        city_name = str(candidates[0]["name"])
    else:
        async with AsyncSessionLocal() as session:
            user = await UserRepository(session).get_by_username(owner_username)
            if user is None:
                return {"configured": False}
            rec = await IntegrationRepository(session).get_by_provider(user.id, "weather")
            if rec is None or not rec.config_json:
                return {"configured": False}
            cfg = rec.config_json
            try:
                lat = float(cfg["latitude"])
                lon = float(cfg["longitude"])
                city_name = str(cfg.get("city_name") or "").strip()
            except (KeyError, TypeError, ValueError):
                return {"configured": False}

    snap = await fetch_weather_snapshot(
        latitude=lat,
        longitude=lon,
        city_name=city_name,
        day_offset=day_offset,
    )
    return {"configured": True, "snapshot": snap}


async def _find_overlapping_events(
    start_dt: datetime,
    end_dt: datetime,
    exclude_event_id: uuid.UUID | None = None,
    *,
    owner_username: str | None = None,
) -> list[dict[str, Any]]:
    owner = owner_username or _active_owner_var.get()
    async with AsyncSessionLocal() as session:
        repo = EventRepository(session)
        rows = await repo.find_overlapping_events(
            start_dt, end_dt, exclude_event_id=exclude_event_id, owner_username=owner
        )
        return [_serialize_event(r) for r in rows]


async def _suggest_next_slot(
    desired_start: datetime,
    duration_minutes: int,
    *,
    owner_username: str | None = None,
) -> datetime:
    owner = owner_username or _active_owner_var.get()
    async with AsyncSessionLocal() as session:
        repo = EventRepository(session)
        return await repo.suggest_next_free_slot(
            desired_start, duration_minutes, owner_username=owner
        )


async def _find_target_event_by_title(
    title: str,
    *,
    owner_username: str | None = None,
) -> dict[str, Any] | None:
    owner = owner_username or _active_owner_var.get()
    async with AsyncSessionLocal() as session:
        repo = EventRepository(session)
        found = await repo.find_latest_by_title(title, owner_username=owner)
        return _serialize_event(found) if found is not None else None


async def _find_blocked_downstream(
    root_event_id: uuid.UUID,
    new_upstream_end: datetime,
    *,
    owner_username: str | None = None,
) -> list[dict[str, Any]]:
    owner = owner_username or _active_owner_var.get()
    async with AsyncSessionLocal() as session:
        repo = EventRepository(session)
        return await repo.find_blocked_downstream(
            root_event_id, new_upstream_end, owner_username=owner
        )


async def _evaluate_capacity_for_event(
    *,
    start_dt: datetime,
    title: str,
    estimated_minutes: int,
    authority_level: str,
    owner_username: str | None = None,
) -> dict[str, Any] | None:
    owner = owner_username or _active_owner_var.get()
    tz = get_local_tz()
    local_start = start_dt.astimezone(tz) if start_dt.tzinfo else start_dt.replace(tzinfo=tz)
    week_start, _, week_start_dt, week_end_dt = get_sunday_week_bounds(local_start, week_offset=0)
    week_events = await _query_events_in_range(
        week_start_dt, week_end_dt, owner_username=owner
    )
    daily_cap = max(60, int(settings.daily_capacity_minutes))
    async with AsyncSessionLocal() as session:
        user = await UserRepository(session).get_by_username(owner)
        if user is not None:
            daily_cap = max(60, int(user.daily_capacity_minutes))
    proposal = evaluate_day_capacity_overload(
        target_date=local_start.date(),
        incoming_title=title,
        incoming_minutes=estimated_minutes,
        incoming_authority=authority_level,
        week_events=week_events,
        week_start=week_start,
        daily_capacity_minutes=daily_cap,
    )
    return proposal.model_dump(mode="json") if proposal is not None else None


async def _record_trace(state: AgentState, final_action: str, duration_ms: float) -> str | None:
    try:
        saved = state.get("saved_event") or state.get("existing_event")
        event_uuid = uuid.UUID(str(saved["id"])) if saved and saved.get("id") else None
        async with AsyncSessionLocal() as session:
            repo = TraceRepository(session)
            trace = await repo.create_trace(
                owner_username=state.get("owner_username") or "admin",
                request_id=state.get("request_id") or uuid.uuid4().hex,
                user_input_preview=(state.get("user_text") or "（图片输入）")[:300],
                content_hash=state.get("content_hash"),
                dedup_hit=bool(state.get("dedup_hit")),
                executed_nodes=list(state.get("executed_nodes") or []),
                node_timings_ms=dict(state.get("node_timings_ms") or {}),
                mcp_calls=list(state.get("mcp_calls") or []),
                retry_count=int(state.get("retry_count") or 0),
                validation_error_history=list(state.get("validation_error_history") or []),
                prompt_tokens=int(state.get("prompt_tokens") or 0),
                completion_tokens=int(state.get("completion_tokens") or 0),
                total_tokens=int(state.get("total_tokens") or 0),
                context_watermark_ratio=float(state.get("context_watermark_ratio") or 0.0),
                final_action=final_action,
                event_id=event_uuid,
                duration_ms=round(duration_ms, 1),
            )
            return str(trace.id)
    except Exception as exc:
        logger.warning("trace_persist_failed", error=str(exc))
        return None


async def dedup_node(state: AgentState) -> AgentState:
    """入口节点 0：基于 SHA-256 content_hash 拦截重复投递，命中时零 Token 短路。"""
    t0 = time.perf_counter()
    content_hash = state.get("content_hash") or compute_content_hash(state.get("user_text") or "")
    tok = _active_owner_var.set(state.get("owner_username") or "admin")
    try:
        hit_info = await _lookup_content_hash(content_hash)
    finally:
        _active_owner_var.reset(tok)

    elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
    timings = dict(state.get("node_timings_ms") or {})
    timings["dedup_node"] = elapsed_ms
    executed = list(state.get("executed_nodes") or [])
    executed.append("dedup_node")

    if hit_info is not None:
        hit_count, existing_event = hit_info
        return {
            "content_hash": content_hash,
            "dedup_hit": True,
            "dedup_hit_count": hit_count,
            "existing_event": existing_event,
            "is_valid": True,
            "final_action": "dedup_hit",
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "context_watermark_ratio": 0.0,
            "executed_nodes": executed,
            "node_timings_ms": timings,
        }

    return {
        "content_hash": content_hash,
        "dedup_hit": False,
        "dedup_hit_count": 0,
        "existing_event": None,
        "executed_nodes": executed,
        "node_timings_ms": timings,
    }


def route_after_dedup(state: AgentState) -> str:
    return "reply_node" if state.get("dedup_hit") else "route_node"


async def route_node(state: AgentState) -> AgentState:
    """前置分流剪枝节点：0 Token 拦截纯闲聊、周度分析/周报、日程查询、历史复盘召回与跨设备只读巡检。"""
    t0 = time.perf_counter()
    user_text = (state.get("user_text") or "").strip()
    has_image = bool(state.get("image_base64"))

    route_intent = "event_intent"
    if not has_image:
        if _is_device_probe(user_text):
            route_intent = "device_probe"
        elif _is_analytics_or_report(user_text):
            route_intent = "analytics_report"
        elif _is_knowledge_recall(user_text):
            route_intent = "recall_knowledge"
        elif _is_workspace_query(user_text):
            route_intent = "workspace_query"
        elif _is_weather_query(user_text):
            route_intent = "weather_query"
        elif _is_query_schedule(user_text):
            route_intent = "query_schedule"
        elif _NOISE_PATTERNS.search(user_text) and not _BUSINESS_GUARD_SIGNALS.search(user_text):
            route_intent = "noise_chat"
        elif _is_casual_chat(user_text):
            route_intent = "casual_chat"

    elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
    timings = dict(state.get("node_timings_ms") or {})
    timings["route_node"] = elapsed_ms
    executed = list(state.get("executed_nodes") or [])
    executed.append("route_node")

    update: AgentState = {
        "route_intent": route_intent,
        "executed_nodes": executed,
        "node_timings_ms": timings,
    }
    if route_intent == "noise_chat":
        update["is_valid"] = True
        update["final_action"] = "noise_pruned"
        update["prompt_tokens"] = 0
        update["completion_tokens"] = 0
        update["total_tokens"] = 0
        update["context_watermark_ratio"] = 0.0
    return update


def route_after_router(state: AgentState) -> str:
    intent = state.get("route_intent")
    if intent == "noise_chat":
        return "reply_node"
    if intent == "casual_chat":
        return "casual_chat_node"
    if intent == "query_schedule":
        return "query_node"
    if intent == "workspace_query":
        return "workspace_query_node"
    if intent == "weather_query":
        return "weather_query_node"
    if intent == "recall_knowledge":
        return "knowledge_recall_node"
    if intent == "device_probe":
        return "device_probe_node"
    if intent == "analytics_report":
        return "analytics_node"
    return "parse_node"


async def casual_chat_node(state: AgentState) -> AgentState:
    """纯闲聊/叙旧/日常问答直连轻量 LLM 节点（严格隔离于所有业务工具与写库路径）。"""
    t0 = time.perf_counter()
    user_text = (state.get("user_text") or "").strip()

    prompt_tokens = 0
    completion_tokens = 0
    total_tokens = 0
    watermark = 0.0
    reply_text = ""

    if settings.llm_api_key:
        try:
            resp = await _invoke_llm(
                [
                    SystemMessage(content=CASUAL_CHAT_SYSTEM_PROMPT),
                    HumanMessage(content=user_text),
                ],
                fast=True,
            )
            reply_text = resp.content.strip() if isinstance(resp.content, str) else ""
            usage = getattr(resp, "usage_metadata", None) or {}
            prompt_tokens = int(
                usage.get("input_tokens")
                or count_tokens(CASUAL_CHAT_SYSTEM_PROMPT + user_text)
            )
            completion_tokens = int(usage.get("output_tokens") or count_tokens(reply_text))
            total_tokens = int(
                usage.get("total_tokens") or (prompt_tokens + completion_tokens)
            )
            watermark = compute_watermark_ratio(total_tokens)
        except Exception as exc:
            logger.warning("casual_chat_llm_fallback", error=str(exc))
            friendly = classify_llm_error(exc)
            if friendly:
                reply_text = friendly

    if not reply_text:
        reply_text = "我在听呢！随便聊聊放松一下挺好的，回头要是想排日程或看电脑状态，随时叫我就行。"

    elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
    timings = dict(state.get("node_timings_ms") or {})
    timings["casual_chat_node"] = elapsed_ms
    executed = list(state.get("executed_nodes") or [])
    executed.append("casual_chat_node")

    return {
        "route_intent": "casual_chat",
        "casual_reply": reply_text,
        "is_valid": True,
        "final_action": "casual_chat",
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": total_tokens,
        "context_watermark_ratio": watermark,
        "executed_nodes": executed,
        "node_timings_ms": timings,
    }


async def analytics_node(state: AgentState) -> AgentState:
    """周度容量超载分析、预估 vs 实际工时校准与自动周报草稿生成节点。"""
    t0 = time.perf_counter()
    user_text = (state.get("user_text") or "").strip()
    week_offset = -1 if "上周" in user_text else 1 if "下周" in user_text else 0
    wants_report = "周报" in user_text

    owner = state.get("owner_username") or "admin"
    analytics = await build_weekly_analytics(week_offset=week_offset, owner_username=owner)
    analytics_dict = analytics.model_dump(mode="json")

    report_dict: dict[str, Any] | None = None
    mcp_calls = list(state.get("mcp_calls") or [])
    final_action = "weekly_analytics"
    if wants_report:
        report = await generate_weekly_report(
            week_offset=week_offset, use_llm=True, owner_username=owner
        )
        report_dict = report.model_dump(mode="json")
        mcp_calls.extend(report.mcp_calls)
        final_action = "weekly_report"

    elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
    timings = dict(state.get("node_timings_ms") or {})
    timings["analytics_node"] = elapsed_ms
    executed = list(state.get("executed_nodes") or [])
    executed.append("analytics_node")

    return {
        "analytics_payload": analytics_dict,
        "weekly_report_payload": report_dict,
        "mcp_calls": mcp_calls,
        "is_valid": True,
        "final_action": final_action,
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "total_tokens": 0,
        "context_watermark_ratio": 0.0,
        "executed_nodes": executed,
        "node_timings_ms": timings,
    }


async def query_node(state: AgentState) -> AgentState:
    """日程与周计划查询分支：支持快路径 0 Token 与 LLM 语义兜底查库，并附带周日~周六周计划卡片。"""
    t0 = time.perf_counter()
    now_iso = state.get("reference_now_iso")
    now_dt = datetime.fromisoformat(now_iso) if now_iso else get_now()
    user_text = state.get("user_text") or ""
    intent = state.get("validated_intent") or {}
    query_scope = str(intent.get("query_scope") or "").strip().lower()

    day_start = now_dt.replace(hour=0, minute=0, second=0, microsecond=0)
    week_offset = 0
    only_unfinished = False
    if query_scope == "unfinished" or any(
        k in user_text for k in ("未完成", "还没完成", "没做完", "没完成", "待办清单")
    ):
        only_unfinished = True
        week_offset = 0
        start_dt = day_start - timedelta(days=14)
        end_dt = day_start + timedelta(days=30)
        label = "近期未完成事项"
    elif query_scope == "next_week" or "下周" in user_text:
        week_offset = 1
        _, _, start_dt, end_dt = get_sunday_week_bounds(now_dt, week_offset=1)
        label = "下周（周日~周六）"
    elif query_scope == "last_week" or "上周" in user_text:
        week_offset = -1
        _, _, start_dt, end_dt = get_sunday_week_bounds(now_dt, week_offset=-1)
        label = "上周（周日~周六）"
    elif query_scope == "week" or any(
        k in user_text for k in ("本周", "这周", "周计划", "计划表", "日程表")
    ):
        week_offset = 0
        _, _, start_dt, end_dt = get_sunday_week_bounds(now_dt, week_offset=0)
        label = "本周（周日~周六）"
    elif query_scope == "tomorrow" or any(k in user_text for k in ("明天", "明日")):
        start_dt = day_start + timedelta(days=1)
        end_dt = start_dt + timedelta(days=1)
        label = f"明天（{start_dt.strftime('%Y-%m-%d')}）"
    elif "后天" in user_text:
        start_dt = day_start + timedelta(days=2)
        end_dt = start_dt + timedelta(days=1)
        label = f"后天（{start_dt.strftime('%Y-%m-%d')}）"
    elif any(k in user_text for k in ("最近", "近期", "这几天")):
        week_offset = 0
        start_dt = day_start
        end_dt = day_start + timedelta(days=7)
        label = "近期（未来7天）"
    else:
        start_dt = day_start
        end_dt = day_start + timedelta(days=1)
        label = f"今天（{start_dt.strftime('%Y-%m-%d')}）"

    owner = state.get("owner_username") or "admin"
    tok = _active_owner_var.set(owner)
    try:
        rows = await _query_events_in_range(start_dt, end_dt)
        if only_unfinished:
            rows = [
                r
                for r in rows
                if str(r.get("status") or "pending") not in {"done", "cancelled"}
            ]
        raw_weekly = await _build_weekly_plan_payload(now_dt, week_offset=week_offset)
    finally:
        _active_owner_var.reset(tok)
    mcp_calls = list(state.get("mcp_calls") or [])
    if isinstance(raw_weekly, tuple):
        weekly_plan, mcp_trace = raw_weekly
        mcp_calls.append(mcp_trace)
    else:
        weekly_plan = raw_weekly

    elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
    timings = dict(state.get("node_timings_ms") or {})
    timings["query_node"] = elapsed_ms
    executed = list(state.get("executed_nodes") or [])
    executed.append("query_node")

    return {
        "route_intent": "query_schedule",
        "query_label": label,
        "query_results": rows,
        "weekly_plan_payload": weekly_plan,
        "mcp_calls": mcp_calls,
        "is_valid": True,
        "final_action": "query_schedule",
        "prompt_tokens": int(state.get("prompt_tokens") or 0),
        "completion_tokens": int(state.get("completion_tokens") or 0),
        "total_tokens": int(state.get("total_tokens") or 0),
        "context_watermark_ratio": float(state.get("context_watermark_ratio") or 0.0),
        "executed_nodes": executed,
        "node_timings_ms": timings,
    }


async def workspace_query_node(state: AgentState) -> AgentState:
    """个人 GitHub 绑定状态与今日/本周 Commit 统计查询分支（严格按租户隔离）。"""
    t0 = time.perf_counter()
    owner = state.get("owner_username") or "admin"
    user_text = (state.get("user_text") or "").strip()

    ws_payload = await _query_user_github_workspace(owner, user_text)

    elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
    timings = dict(state.get("node_timings_ms") or {})
    timings["workspace_query_node"] = elapsed_ms
    executed = list(state.get("executed_nodes") or [])
    executed.append("workspace_query_node")

    return {
        "route_intent": "workspace_query",
        "workspace_query_payload": ws_payload,
        "is_valid": True,
        "final_action": "workspace_query",
        "prompt_tokens": int(state.get("prompt_tokens") or 0),
        "completion_tokens": int(state.get("completion_tokens") or 0),
        "total_tokens": int(state.get("total_tokens") or 0),
        "context_watermark_ratio": float(state.get("context_watermark_ratio") or 0.0),
        "executed_nodes": executed,
        "node_timings_ms": timings,
    }


async def weather_query_node(state: AgentState) -> AgentState:
    """天气查询底座分支：0 Token 调用免密钥 Open-Meteo，支持已保存位置与临时指定城市。"""
    t0 = time.perf_counter()
    owner = state.get("owner_username") or "admin"
    user_text = (state.get("user_text") or "").strip()

    try:
        payload = await _query_user_weather(owner, user_text)
    except Exception as exc:
        logger.warning("weather_query_node_failed", owner=owner, error=str(exc))
        payload = {
            "configured": True,
            "error": "暂时无法连接天气服务，请稍后再试。",
        }

    elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
    timings = dict(state.get("node_timings_ms") or {})
    timings["weather_query_node"] = elapsed_ms
    executed = list(state.get("executed_nodes") or [])
    executed.append("weather_query_node")

    return {
        "route_intent": "weather_query",
        "weather_query_payload": payload,
        "is_valid": True,
        "final_action": "weather_query",
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "total_tokens": 0,
        "context_watermark_ratio": 0.0,
        "executed_nodes": executed,
        "node_timings_ms": timings,
    }


async def device_probe_node(state: AgentState) -> AgentState:
    """跨设备操控与巡检节点：优先经当前用户在线的 WSS 反向连接桌面端执行，写/改/删文件强制进人工审批。"""
    t0 = time.perf_counter()
    owner = state.get("owner_username") or "admin"
    user_text = (state.get("user_text") or "").strip()
    mcp_calls = list(state.get("mcp_calls") or [])
    probe_payload: dict[str, Any] = {}
    action_plan: dict[str, Any] | None = None
    action_result: dict[str, Any] | None = None
    needs_approval = False
    approval_payload: dict[str, Any] | None = None
    final_action = "device_probe"

    online_sessions = device_relay.list_online_for_owner(owner)
    if online_sessions:
        online_meta = [
            {
                "device_id": s.device_id,
                "device_name": s.device_name,
                "allowed_dirs": s.allowed_dirs,
            }
            for s in online_sessions
        ]
        plan = await plan_device_action(user_text, online_meta)
        if plan.get("blocked"):
            probe_payload = {
                "mode": "launch_blocked",
                "message": str(plan.get("summary") or "安全门禁拦截了该操作。"),
            }
            final_action = "device_launch_blocked"
        elif plan.get("tool") == "list_allowed_dirs":
            lines: list[str] = []
            for s in online_sessions:
                if s.allowed_dirs:
                    dir_list = "\n".join(f"  - `{d}`" for d in s.allowed_dirs)
                    lines.append(
                        f"电脑「**{s.device_name}**」当前已授权以下 **{len(s.allowed_dirs)}** 个文件夹：\n{dir_list}"
                    )
                else:
                    lines.append(
                        f"电脑「**{s.device_name}**」目前还未授权任何文件夹。\n"
                        "在电脑右下角托盘右键「懂事助手」→「添加授权文件夹」，即可安全放行指定目录。"
                    )
            probe_payload = {
                "mode": "device_action",
                "message": "\n\n".join(lines),
            }
            final_action = "device_list_allowed_dirs"
        elif plan.get("requires_approval"):
            target_dev = device_relay.resolve_target_session(
                owner_username=owner,
                device_name_hint=plan.get("device_name"),
            )
            plan["device_id"] = target_dev.device_id if target_dev else online_sessions[0].device_id
            plan["device_name"] = (
                target_dev.device_name if target_dev else online_sessions[0].device_name
            )
            action_plan = plan
            needs_approval = True
            approval_payload = {
                "approval_type": ApprovalType.DEVICE_ACTION.value,
                "summary": (
                    f"即将在电脑「{plan['device_name']}」上执行：{plan.get('summary', plan['tool'])}。"
                    "请核对后点击确认执行，或点击取消。"
                ),
                "device_action": {
                    "device_name": plan["device_name"],
                    "tool": plan["tool"],
                    "args": {
                        k: (f"（共 {len(v)} 字内容）" if k == "content" and isinstance(v, str) else v)
                        for k, v in (plan.get("args") or {}).items()
                    },
                },
            }
            final_action = "device_action_pending_approval"
        else:
            try:
                res, trace = await execute_device_action_plan(owner_username=owner, plan=plan)
                mcp_calls.append(trace)
                action_result = res
                if res.get("tool") == "get_system_status" and res.get("ok"):
                    probe_payload = {"mode": "probe", **(res.get("data") or {})}
                elif (
                    res.get("tool")
                    in {
                        "capture_screenshot",
                        "send_file_to_phone",
                        "get_clipboard",
                        "set_clipboard",
                    }
                    and res.get("ok")
                ):
                    probe_payload = {
                        "mode": "transfer",
                        "tool": res.get("tool"),
                        "device_name": res.get("device_name"),
                        "message": format_device_action_reply(res),
                        "transfer": dict(res.get("data") or {}),
                    }
                else:
                    probe_payload = {
                        "mode": "device_action",
                        "message": format_device_action_reply(res),
                    }
                final_action = f"device_{res.get('tool', 'action')}"
            except (DeviceOfflineError, TimeoutError) as exc:
                probe_payload = {"mode": "probe_failed", "message": str(exc)}
                final_action = "device_probe_failed"
    else:
        dev_cfg = await resolve_user_device_config(owner)
        if _LAUNCH_INTENT_RE.search(user_text):
            lower = user_text.lower()
            target_app = (
                "sunlogin"
                if ("向日葵" in user_text or "sunlogin" in lower)
                else "unauthorized_shell"
            )
            if target_app != "sunlogin":
                probe_payload = {
                    "mode": "launch_blocked",
                    "app": target_app,
                    "launched": False,
                    "message": f"安全门禁拦截：禁止唤起未在白名单中的应用「{target_app}」。",
                }
                final_action = "device_launch_blocked"
            elif not dev_cfg.get("configured"):
                probe_payload = {
                    "mode": "unconfigured",
                    "message": (
                        "你还没有在线的电脑客户端。请在电脑上打开「懂事助手桌面端（chief-agent.exe）」，"
                        "点一下网页确认绑定后即可随时操控电脑。"
                    ),
                }
                final_action = "device_unconfigured"
            else:
                try:
                    launch_res, launch_trace = await _launch_app_via_mcp(
                        app=target_app,
                        reason=user_text,
                        owner_username=owner,
                    )
                    mcp_calls.append(launch_trace)
                    probe_payload = {"mode": "launch", **launch_res}
                    final_action = "device_launch"
                except ValueError as exc:
                    probe_payload = {
                        "mode": "launch_blocked",
                        "app": target_app,
                        "launched": False,
                        "message": str(exc),
                    }
                    final_action = "device_launch_blocked"
        elif not dev_cfg.get("configured"):
            probe_payload = {
                "mode": "unconfigured",
                "message": (
                    "你还没有在线的电脑客户端。请在电脑上打开「懂事助手桌面端（chief-agent.exe）」，"
                    "完成一键绑定并授权文件夹后即可远程查状态、开向日葵或整理文件。"
                ),
            }
            final_action = "device_unconfigured"
        else:
            chosen_alias: str | None = None
            for registered in settings.device_experiment_log_map:
                if registered.lower() in user_text.lower():
                    chosen_alias = registered
                    break
            if chosen_alias is None:
                chosen_alias = str(dev_cfg.get("default_log_alias") or "").strip() or None

            data, probe_calls = await _probe_device_via_mcp(
                log_alias=chosen_alias,
                owner_username=owner,
            )
            mcp_calls.extend(probe_calls)
            if data.get("error") and not data.get("gpu_summary"):
                target_label = str(dev_cfg.get("device_name") or dev_cfg.get("mcp_url"))
                probe_payload = {
                    "mode": "probe_failed",
                    "message": f"未能连上你的对端电脑（{target_label}），请确认电脑客户端是否处于在线状态。",
                }
                final_action = "device_probe_failed"
            else:
                probe_payload = {"mode": "probe", **data}

    elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
    timings = dict(state.get("node_timings_ms") or {})
    timings["device_probe_node"] = elapsed_ms
    executed = list(state.get("executed_nodes") or [])
    executed.append("device_probe_node")

    return {
        "device_probe_payload": probe_payload,
        "device_action_plan": action_plan,
        "device_action_result": action_result,
        "needs_approval": needs_approval,
        "approval_payload": approval_payload,
        "mcp_calls": mcp_calls,
        "is_valid": True,
        "final_action": final_action,
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "total_tokens": 0,
        "context_watermark_ratio": 0.0,
        "executed_nodes": executed,
        "node_timings_ms": timings,
    }


def route_after_device_probe(state: AgentState) -> str:
    return "device_approval_node" if state.get("needs_approval") else "reply_node"


async def device_approval_node(state: AgentState) -> AgentState:
    """对端电脑高敏文件操作人工审批节点：暂停等待手机端确认，同意后经 WSS 下发执行。"""
    t0 = time.perf_counter()
    payload = state.get("approval_payload") or {"approval_type": "device_action"}
    decision_raw = interrupt(payload)
    decision_info = (
        decision_raw if isinstance(decision_raw, dict) else {"decision": str(decision_raw)}
    )
    decision = str(decision_info.get("decision") or "reject")

    owner = state.get("owner_username") or "admin"
    plan = state.get("device_action_plan") or {}
    mcp_calls = list(state.get("mcp_calls") or [])
    probe_payload: dict[str, Any] = {}
    action_result: dict[str, Any] | None = None
    final_action = "approval_rejected"

    if decision == "approve_device_action" and plan:
        try:
            res, trace = await execute_device_action_plan(owner_username=owner, plan=plan)
            mcp_calls.append(trace)
            action_result = res
            probe_payload = {
                "mode": "device_action",
                "message": format_device_action_reply(res),
            }
            final_action = f"device_{res.get('tool', 'action')}"
        except (DeviceOfflineError, TimeoutError) as exc:
            probe_payload = {"mode": "probe_failed", "message": str(exc)}
            final_action = "device_probe_failed"
    else:
        probe_payload = {
            "mode": "device_action",
            "message": "好的，已取消这次电脑操作，你电脑上的文件保持原样。",
        }
        final_action = "approval_rejected"

    elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
    timings = dict(state.get("node_timings_ms") or {})
    timings["device_approval_node"] = elapsed_ms
    executed = list(state.get("executed_nodes") or [])
    executed.append("device_approval_node")

    return {
        "approval_decision": decision_info,
        "device_probe_payload": probe_payload,
        "device_action_result": action_result,
        "mcp_calls": mcp_calls,
        "final_action": final_action,
        "executed_nodes": executed,
        "node_timings_ms": timings,
    }


def _format_fallback_recall_answer(items: list[dict[str, Any]]) -> str:
    lines = [f"已通过 `knowledge-mcp` 检索到 **{len(items)}** 条相关历史复盘记录："]
    for idx, item in enumerate(items, 1):
        score_pct = round(float(item.get("score") or 0.0) * 100)
        lines.append(f"{idx}. **{item.get('event_title', '历史事件')}**（相关度 {score_pct}%）")
        lines.append(f"   - 感悟总结：{item.get('summary', '')}")
        issues = item.get("open_issues") or []
        if issues:
            lines.append("   - 遗留问题：" + "；".join(str(x) for x in issues))
        actual = item.get("actual_minutes")
        est = item.get("estimated_minutes")
        if actual is not None:
            lines.append(f"   - 实际耗时：{actual} 分钟（预估 {est or 60} 分钟）")
    return "\n".join(lines)


async def knowledge_recall_node(state: AgentState) -> AgentState:
    """复盘记忆召回分支：通过 knowledge-mcp 检索 pgvector 知识库，并用轻量小模型汇总回答。"""
    t0 = time.perf_counter()
    user_text = (state.get("user_text") or "").strip()

    owner = state.get("owner_username") or "admin"
    tok = _active_owner_var.set(owner)
    try:
        items, mcp_trace = await _search_knowledge_via_mcp(query=user_text, top_k=3)
    finally:
        _active_owner_var.reset(tok)
    mcp_calls = list(state.get("mcp_calls") or [])
    mcp_calls.append(mcp_trace)

    prompt_tokens = 0
    completion_tokens = 0
    total_tokens = 0
    watermark = 0.0
    answer = ""

    if items:
        context_lines: list[str] = []
        for idx, item in enumerate(items, 1):
            issues_str = "；".join(str(x) for x in (item.get("open_issues") or [])) or "无"
            context_lines.append(
                f"[{idx}] 事件：{item.get('event_title')} | 分类：{item.get('category')} | "
                f"实际耗时：{item.get('actual_minutes')}m / 预估：{item.get('estimated_minutes')}m\n"
                f"    感悟：{item.get('summary')}\n"
                f"    遗留问题：{issues_str}"
            )
        user_prompt = f"用户提问：{user_text}\n\n检索到的历史复盘：\n" + "\n".join(context_lines)

        if settings.llm_api_key:
            try:
                resp = await _invoke_llm(
                    [SystemMessage(content=RECALL_SYSTEM_PROMPT), HumanMessage(content=user_prompt)],
                    fast=True,
                )
                answer = resp.content.strip() if isinstance(resp.content, str) else ""
                usage = getattr(resp, "usage_metadata", None) or {}
                prompt_tokens = int(
                    usage.get("input_tokens") or count_tokens(RECALL_SYSTEM_PROMPT + user_prompt)
                )
                completion_tokens = int(usage.get("output_tokens") or count_tokens(answer))
                total_tokens = int(usage.get("total_tokens") or (prompt_tokens + completion_tokens))
                watermark = compute_watermark_ratio(total_tokens)
            except Exception as exc:
                logger.warning("knowledge_recall_llm_fallback", error=str(exc))

        if not answer:
            answer = _format_fallback_recall_answer(items)

    elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
    timings = dict(state.get("node_timings_ms") or {})
    timings["knowledge_recall_node"] = elapsed_ms
    executed = list(state.get("executed_nodes") or [])
    executed.append("knowledge_recall_node")

    return {
        "recalled_reflections": items,
        "recall_answer": answer,
        "mcp_calls": mcp_calls,
        "is_valid": True,
        "final_action": "knowledge_recall",
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": total_tokens,
        "context_watermark_ratio": watermark,
        "executed_nodes": executed,
        "node_timings_ms": timings,
    }


async def parse_node(state: AgentState) -> AgentState:
    """节点 1：注入锚定周历表 + 显式 JSON 键骨架解析意图；自纠轮次自动回喂历史报错。"""
    t0 = time.perf_counter()
    now_iso = state.get("reference_now_iso")
    now_dt = datetime.fromisoformat(now_iso) if now_iso else get_now()

    calendar_table = build_anchored_calendar_table(now_dt)
    system_prompt = SYSTEM_PROMPT_TEMPLATE.format(calendar_table=calendar_table)

    user_text = (state.get("user_text") or "").strip()
    image_base64 = state.get("image_base64")
    image_mime = state.get("image_mime") or "image/png"
    prev_errors = state.get("validation_errors") or []
    prev_raw = state.get("raw_llm_output") or ""

    prompt_parts = [f"用户输入：{user_text or '（用户仅上传了图片，请从图片中提取日程/提醒）'}"]
    if prev_errors:
        err_lines = "\n".join(f"- {e}" for e in prev_errors)
        prompt_parts.append(
            f"\n【上轮校验失败，请修正后仅输出合法 JSON】\n错误：\n{err_lines}\n上轮输出：\n{prev_raw}"
        )

    prompt_text = "\n".join(prompt_parts)

    if image_base64:
        content: list[str | dict[Any, Any]] = [
            {"type": "text", "text": prompt_text},
            {
                "type": "image_url",
                "image_url": {"url": f"data:{image_mime};base64,{image_base64}"},
            },
        ]
        human_msg = HumanMessage(content=content)
    else:
        human_msg = HumanMessage(content=prompt_text)

    # 纯文本日程解析走轻量 LLM_FAST_MODEL，仅带图多模态请求使用主模型
    response = await _invoke_llm(
        [SystemMessage(content=system_prompt), human_msg],
        fast=not bool(image_base64),
    )
    raw_content = (
        response.content
        if isinstance(response.content, str)
        else json.dumps(response.content, ensure_ascii=False)
    )

    usage = getattr(response, "usage_metadata", None) or {}
    turn_prompt_tokens = int(
        usage.get("input_tokens") or count_tokens(system_prompt + prompt_text)
    )
    turn_completion_tokens = int(usage.get("output_tokens") or count_tokens(raw_content))
    turn_total_tokens = int(
        usage.get("total_tokens") or (turn_prompt_tokens + turn_completion_tokens)
    )

    new_prompt_tokens = int(state.get("prompt_tokens") or 0) + turn_prompt_tokens
    new_completion_tokens = int(state.get("completion_tokens") or 0) + turn_completion_tokens
    new_total_tokens = int(state.get("total_tokens") or 0) + turn_total_tokens
    watermark = compute_watermark_ratio(new_total_tokens)

    elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
    timings = dict(state.get("node_timings_ms") or {})
    timings["parse_node"] = round(timings.get("parse_node", 0.0) + elapsed_ms, 1)
    executed = list(state.get("executed_nodes") or [])
    executed.append("parse_node")

    return {
        "reference_now_iso": now_dt.isoformat(),
        "raw_llm_output": raw_content,
        "prompt_tokens": new_prompt_tokens,
        "completion_tokens": new_completion_tokens,
        "total_tokens": new_total_tokens,
        "context_watermark_ratio": watermark,
        "executed_nodes": executed,
        "node_timings_ms": timings,
    }


async def validate_node(state: AgentState) -> AgentState:
    """节点 2：Pydantic v2 双层校验，永久保留每轮校验报错轨迹。"""
    t0 = time.perf_counter()
    raw_output = state.get("raw_llm_output") or ""
    now_iso = state.get("reference_now_iso")
    now_dt = datetime.fromisoformat(now_iso) if now_iso else get_now()
    retry_count = int(state.get("retry_count") or 0)
    history = list(state.get("validation_error_history") or [])

    errors: list[str] = []
    validated_dict: dict[str, Any] | None = None

    try:
        raw_dict = _extract_json_block(raw_output)
        payload = ParsedIntentPayload.model_validate(raw_dict)
        semantic_errors = validate_intent_semantics(payload, now=now_dt)
        if semantic_errors:
            errors.extend(semantic_errors)
        else:
            validated_dict = payload.model_dump(mode="json")
    except json.JSONDecodeError as exc:
        errors.append(f"JSON 语法解析失败：{exc}。请仅输出严格合法的 JSON 对象。")
    except ValidationError as exc:
        for err in exc.errors():
            loc = ".".join(str(x) for x in err.get("loc", [])) or "root"
            errors.append(f"字段 `{loc}` Schema 校验失败：{err.get('msg')}")
    except Exception as exc:
        errors.append(f"解析异常：{exc}")

    is_valid = len(errors) == 0
    if not is_valid:
        history.append(
            {
                "attempt": retry_count + 1,
                "errors": errors,
                "raw_preview": raw_output[:240],
            }
        )
    next_retry = retry_count if is_valid else retry_count + 1

    elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
    timings = dict(state.get("node_timings_ms") or {})
    timings["validate_node"] = round(timings.get("validate_node", 0.0) + elapsed_ms, 1)
    executed = list(state.get("executed_nodes") or [])
    executed.append("validate_node")

    return {
        "is_valid": is_valid,
        "validation_errors": errors,
        "validation_error_history": history,
        "validated_intent": validated_dict,
        "retry_count": next_retry,
        "parse_error": None if is_valid else "; ".join(errors),
        "executed_nodes": executed,
        "node_timings_ms": timings,
    }


def route_after_validate(state: AgentState) -> str:
    if state.get("is_valid"):
        intent = state.get("validated_intent") or {}
        if intent.get("action") == EventAction.QUERY.value:
            return "query_node"
        if intent.get("action") == EventAction.WORKSPACE_QUERY.value:
            return "workspace_query_node"
        return "guard_and_conflict_node"

    retry_count = int(state.get("retry_count") or 0)
    max_retries = int(state.get("max_retries") or MAX_SELF_CORRECTION_RETRIES)
    if retry_count < max_retries:
        return "parse_node"
    return "reply_node"

async def guard_and_conflict_node(state: AgentState) -> AgentState:
    """确定性安全与负载守卫：Scope Guard 高权威门禁 + 时间重叠 + DAG 阻塞 + 个人容量超载 A/B 审批。"""
    t0 = time.perf_counter()
    intent_dict = state.get("validated_intent")
    needs_approval = False
    approval_payload: dict[str, Any] | None = None
    conflicts: list[dict[str, Any]] = []
    target_event: dict[str, Any] | None = None
    blocked_downstream: list[dict[str, Any]] = []
    suggested_slot_iso: str | None = None
    capacity_proposal: dict[str, Any] | None = None

    if intent_dict:
        owner_tok = _active_owner_var.set(state.get("owner_username") or "admin")
        try:
            payload = ParsedIntentPayload.model_validate(intent_dict)

            if payload.action in {EventAction.UPDATE, EventAction.CANCEL} and payload.title:
                target_event = await _find_target_event_by_title(payload.title)
                if target_event is not None:
                    target_uuid = uuid.UUID(str(target_event["id"]))
                    is_high_auth = (
                        target_event.get("authority_level") == "high"
                        or bool(target_event.get("is_hard_ddl"))
                    )

                    if payload.action == EventAction.UPDATE and payload.start_time is not None:
                        est = int(
                            target_event.get("estimated_minutes") or payload.estimated_minutes
                        )
                        new_end = payload.end_time or (
                            payload.start_time + timedelta(minutes=est)
                        )
                        blocked_downstream = await _find_blocked_downstream(target_uuid, new_end)
                        conflicts = await _find_overlapping_events(
                            payload.start_time, new_end, exclude_event_id=target_uuid
                        )

                    if is_high_auth:
                        needs_approval = True
                        action_cn = "取消" if payload.action == EventAction.CANCEL else "修改"
                        approval_payload = {
                            "approval_type": ApprovalType.HIGH_AUTHORITY_GUARD.value,
                            "summary": (
                                f"【Scope Guard 拦截】「{target_event['title']}」属于高权威/硬DDL正式日程，"
                                f"禁止无审批直接{action_cn}，请确认是否授权执行。"
                            ),
                            "target_event": target_event,
                            "proposed_intent": intent_dict,
                            "conflicts": conflicts,
                            "blocked_downstream": blocked_downstream,
                        }
                    elif blocked_downstream:
                        needs_approval = True
                        approval_payload = {
                            "approval_type": ApprovalType.DAG_CASCADE.value,
                            "summary": (
                                f"推迟「{target_event['title']}」将导致 {len(blocked_downstream)} 个下游依赖任务时间倒挂，"
                                "请选择一键顺延所有下游，或仅标红阻塞。"
                            ),
                            "target_event": target_event,
                            "proposed_intent": intent_dict,
                            "blocked_downstream": blocked_downstream,
                        }

            if (
                not needs_approval
                and payload.action == EventAction.CREATE
                and payload.start_time is not None
            ):
                eff_end = payload.end_time or (
                    payload.start_time + timedelta(minutes=payload.estimated_minutes)
                )
                conflicts = await _find_overlapping_events(payload.start_time, eff_end)
                if conflicts:
                    needs_approval = True
                    slot = await _suggest_next_slot(payload.start_time, payload.estimated_minutes)
                    suggested_slot_iso = slot.isoformat()
                    approval_payload = {
                        "approval_type": ApprovalType.TIME_CONFLICT.value,
                        "summary": (
                            f"新日程「{payload.title}」与 {len(conflicts)} 个已有日程时间重叠，"
                            "请选择：替换原日程 / 采纳推荐改期 / 并行合并。"
                        ),
                        "proposed_intent": intent_dict,
                        "conflicts": conflicts,
                        "suggested_slot": suggested_slot_iso,
                    }
                else:
                    capacity_proposal = await _evaluate_capacity_for_event(
                        start_dt=payload.start_time,
                        title=payload.title or "新任务",
                        estimated_minutes=payload.estimated_minutes,
                        authority_level=payload.authority_level.value,
                    )
                    if capacity_proposal is not None:
                        needs_approval = True
                        load_pct = round(float(capacity_proposal["load_ratio"]) * 100)
                        approval_payload = {
                            "approval_type": ApprovalType.CAPACITY_OVERLOAD.value,
                            "summary": (
                                f"{capacity_proposal['weekday_label']}（{capacity_proposal['target_date']}）"
                                f"排入「{payload.title}」后将超载 {capacity_proposal['overtime_hours']} 小时"
                                f"（负载 {load_pct}%）。请选择方案 A 或方案 B 确认："
                            ),
                            "proposed_intent": intent_dict,
                            "capacity_proposal": capacity_proposal,
                        }
        finally:
            _active_owner_var.reset(owner_tok)

    elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
    timings = dict(state.get("node_timings_ms") or {})
    timings["guard_and_conflict_node"] = elapsed_ms
    executed = list(state.get("executed_nodes") or [])
    executed.append("guard_and_conflict_node")

    return {
        "needs_approval": needs_approval,
        "approval_payload": approval_payload,
        "conflict_events": conflicts,
        "target_event": target_event,
        "blocked_downstream_events": blocked_downstream,
        "suggested_slot_iso": suggested_slot_iso,
        "capacity_proposal": capacity_proposal,
        "executed_nodes": executed,
        "node_timings_ms": timings,
    }


def route_after_guard(state: AgentState) -> str:
    return "approval_node" if state.get("needs_approval") else "persist_node"


async def approval_node(state: AgentState) -> AgentState:
    """HITL 人工审批节点：通过 LangGraph interrupt() 持久挂起状态机并等待用户决策恢复。"""
    payload = state.get("approval_payload") or {}
    decision_data = interrupt(payload)

    executed = list(state.get("executed_nodes") or [])
    executed.append("approval_node")

    return {
        "approval_decision": decision_data
        if isinstance(decision_data, dict)
        else {"decision": str(decision_data)},
        "executed_nodes": executed,
    }


async def _execute_persist(
    state: AgentState,
) -> tuple[dict[str, Any] | None, str, list[dict[str, Any]]]:
    """执行确定性落库逻辑（支持创建、替换冲突、改期、并行、高权审批、DAG 顺延、容量方案 A/B）。"""
    intent_dict = state.get("validated_intent")
    if not intent_dict:
        return None, "ignore", []

    payload = ParsedIntentPayload.model_validate(intent_dict)
    decision_info = state.get("approval_decision") or {}
    decision = str(decision_info.get("decision") or "")

    if decision == "reject":
        return None, "approval_rejected", []

    source_type = "image" if state.get("image_base64") else "text"
    content_hash = state.get("content_hash")
    owner = state.get("owner_username") or "admin"
    cascaded_events: list[dict[str, Any]] = []

    async with AsyncSessionLocal() as session:
        event_repo = EventRepository(session)
        ledger_repo = LedgerRepository(session)
        hash_repo = ContentHashRepository(session)

        if payload.action == EventAction.CREATE and payload.title:
            start_dt = payload.start_time
            end_dt = payload.end_time

            if decision == "replace":
                for conflict in state.get("conflict_events") or []:
                    c_ev = await event_repo.get_by_id(
                        uuid.UUID(str(conflict["id"])), owner_username=owner
                    )
                    if c_ev is not None:
                        old_snap = build_event_snapshot(c_ev)
                        cancelled = await event_repo.update_event_fields(
                            c_ev, {"status": "cancelled"}
                        )
                        await ledger_repo.append_version(
                            event=cancelled,
                            change_type="cancel",
                            old_snapshot=old_snap,
                            source_text=f"冲突审批替换为：{payload.title}",
                            actor="user-approved",
                        )
            elif decision == "reschedule":
                custom_start = decision_info.get("new_start_time") or state.get(
                    "suggested_slot_iso"
                )
                if custom_start:
                    start_dt = datetime.fromisoformat(str(custom_start))
                    end_dt = start_dt + timedelta(minutes=payload.estimated_minutes)
            elif decision == "capacity_plan_a":
                proposal = state.get("capacity_proposal") or {}
                for item in proposal.get("plan_a_defer_items") or []:
                    target_ev = await event_repo.get_by_id(
                        uuid.UUID(str(item["event_id"])), owner_username=owner
                    )
                    if target_ev is None:
                        continue
                    old_snap = build_event_snapshot(target_ev)
                    deferred = await event_repo.update_event_fields(
                        target_ev,
                        {
                            "start_time": datetime.fromisoformat(str(item["suggested_start_time"])),
                            "end_time": datetime.fromisoformat(str(item["suggested_end_time"])),
                            "reminder_sent_at": None,
                        },
                    )
                    await ledger_repo.append_version(
                        event=deferred,
                        change_type="update",
                        old_snapshot=old_snap,
                        source_text=(
                            f"容量超载方案 A：为「{payload.title}」释放带宽顺延至 "
                            f"{item.get('suggested_date', '')}"
                        ),
                        actor="capacity-plan-a",
                    )
                    cascaded_events.append(_serialize_event(deferred))

            created = await event_repo.create_event(
                owner_username=owner,
                title=payload.title,
                start_time=start_dt,
                end_time=end_dt,
                location=payload.location,
                source_type=source_type,
                source_text=state.get("user_text") or None,
                image_object_key=state.get("image_object_key"),
                notes=payload.notes,
                authority_level=payload.authority_level.value,
                is_hard_ddl=payload.is_hard_ddl,
                estimated_minutes=payload.estimated_minutes,
            )

            for dep_title in payload.depends_on_titles:
                upstream = await event_repo.find_latest_by_title(dep_title, owner_username=owner)
                if upstream is not None and upstream.id != created.id:
                    await event_repo.add_dependency(created.id, upstream.id)

            await ledger_repo.append_version(
                event=created,
                change_type="create",
                old_snapshot=None,
                source_text=state.get("user_text") or None,
                source_object_key=state.get("image_object_key"),
                actor="user-approved" if decision else "agent",
            )
            if content_hash:
                await hash_repo.register_hash(
                    owner_username=owner,
                    content_hash=content_hash,
                    source_type=source_type,
                    event_id=created.id,
                    raw_preview=state.get("user_text") or payload.title,
                )
            return _serialize_event(created), "create", cascaded_events

        if payload.action == EventAction.UPDATE and payload.title:
            target_meta = state.get("target_event")
            target = (
                await event_repo.get_by_id(uuid.UUID(str(target_meta["id"])), owner_username=owner)
                if target_meta
                else await event_repo.find_latest_by_title(payload.title, owner_username=owner)
            )
            if target is None:
                return None, "update", []

            old_snap = build_event_snapshot(target)
            updates: dict[str, Any] = {}
            if payload.start_time is not None:
                updates["start_time"] = payload.start_time
                updates["reminder_sent_at"] = None
            if payload.end_time is not None:
                updates["end_time"] = payload.end_time
            if payload.location is not None:
                updates["location"] = payload.location
            if payload.notes is not None:
                updates["notes"] = payload.notes
            if not updates:
                return _serialize_event(target), "update", []

            updated = await event_repo.update_event_fields(target, updates)
            await ledger_repo.append_version(
                event=updated,
                change_type="update",
                old_snapshot=old_snap,
                source_text=state.get("user_text") or None,
                source_object_key=state.get("image_object_key"),
                actor="user-approved" if decision else "agent",
            )

            blocked_list = state.get("blocked_downstream_events") or []
            for item in blocked_list:
                child = await event_repo.get_by_id(
                    uuid.UUID(str(item["id"])), owner_username=owner
                )
                if child is None:
                    continue
                c_old = build_event_snapshot(child)
                if decision == "cascade_shift":
                    c_upd = await event_repo.update_event_fields(
                        child,
                        {
                            "start_time": datetime.fromisoformat(item["suggested_start_time"]),
                            "end_time": datetime.fromisoformat(item["suggested_end_time"]),
                            "status": "pending",
                            "reminder_sent_at": None,
                        },
                    )
                    await ledger_repo.append_version(
                        event=c_upd,
                        change_type="update",
                        old_snapshot=c_old,
                        source_text=f"上游「{updated.title}」推迟触发级联顺延",
                        actor="dag-cascade",
                    )
                    cascaded_events.append(_serialize_event(c_upd))
                else:
                    c_upd = await event_repo.update_event_fields(child, {"status": "blocked"})
                    await ledger_repo.append_version(
                        event=c_upd,
                        change_type="update",
                        old_snapshot=c_old,
                        source_text=f"上游「{updated.title}」推迟导致下游阻塞标红",
                        actor="dag-cascade",
                    )
                    cascaded_events.append(_serialize_event(c_upd))

            return _serialize_event(updated), "update", cascaded_events

        if payload.action == EventAction.CANCEL and payload.title:
            target_meta = state.get("target_event")
            target = (
                await event_repo.get_by_id(uuid.UUID(str(target_meta["id"])), owner_username=owner)
                if target_meta
                else await event_repo.find_latest_by_title(payload.title, owner_username=owner)
            )
            if target is None:
                return None, "cancel", []
            old_snap = build_event_snapshot(target)
            cancelled = await event_repo.update_event_fields(target, {"status": "cancelled"})
            await ledger_repo.append_version(
                event=cancelled,
                change_type="cancel",
                old_snapshot=old_snap,
                source_text=state.get("user_text") or None,
                actor="user-approved" if decision else "agent",
            )
            return _serialize_event(cancelled), "cancel", []

    return None, payload.action.value, []


async def persist_node(state: AgentState) -> AgentState:
    t0 = time.perf_counter()
    saved_event, final_action, cascaded_events = await _execute_persist(state)

    elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
    timings = dict(state.get("node_timings_ms") or {})
    timings["persist_node"] = elapsed_ms
    executed = list(state.get("executed_nodes") or [])
    executed.append("persist_node")

    return {
        "saved_event": saved_event,
        "cascaded_events": cascaded_events,
        "final_action": final_action,
        "executed_nodes": executed,
        "node_timings_ms": timings,
    }


def _format_local_hhmm(raw: Any) -> str:
    if not raw:
        return "全天"
    try:
        dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        if dt.tzinfo is not None:
            dt = dt.astimezone(get_local_tz())
        return dt.strftime("%H:%M")
    except Exception:
        text = str(raw)
        return text[11:16] if len(text) >= 16 else "全天"


def _format_local_range(raw_start: Any, raw_end: Any = None) -> str:
    if not raw_start:
        return ""
    try:
        tz = get_local_tz()
        start_dt = datetime.fromisoformat(str(raw_start).replace("Z", "+00:00"))
        if start_dt.tzinfo is not None:
            start_dt = start_dt.astimezone(tz)
        start_str = f"{start_dt.month}月{start_dt.day}日 {start_dt.strftime('%H:%M')}"
        if not raw_end:
            return start_str
        end_dt = datetime.fromisoformat(str(raw_end).replace("Z", "+00:00"))
        if end_dt.tzinfo is not None:
            end_dt = end_dt.astimezone(tz)
        if end_dt.date() == start_dt.date():
            return f"{start_str} ~ {end_dt.strftime('%H:%M')}"
        return f"{start_str} ~ {end_dt.month}月{end_dt.day}日 {end_dt.strftime('%H:%M')}"
    except Exception:
        return f"{raw_start} ~ {raw_end}" if raw_end else str(raw_start)


async def reply_node(state: AgentState) -> AgentState:
    """最终回复节点：面向用户输出自然亲民的中文回复，底层追踪指标继续完整写入 agent_traces。"""
    t0 = time.perf_counter()
    dedup_hit = bool(state.get("dedup_hit"))
    existing = state.get("existing_event")
    route_intent = state.get("route_intent")
    is_valid = bool(state.get("is_valid"))
    saved = state.get("saved_event")
    cascaded = state.get("cascaded_events") or []
    intent = state.get("validated_intent") or {}
    errors = state.get("validation_errors") or []
    final_action = state.get("final_action") or ("dedup_hit" if dedup_hit else "failed")
    decision = str((state.get("approval_decision") or {}).get("decision") or "")
    communication_draft: dict[str, str] | None = None

    if dedup_hit and existing:
        existing_time = _format_local_range(existing.get("start_time"), existing.get("end_time"))
        reply = (
            f"这条安排之前已经帮你记过啦，为你保留原有日程，避免重复创建：\n"
            f"- 事项：**{existing['title']}**"
            + (f"\n- 时间：{existing_time}" if existing_time else "")
        )
    elif route_intent == "noise_chat":
        final_action = "noise_pruned"
        reply = "收到啦！有新的日程安排、提醒或想查的事，随时告诉我。"
    elif route_intent == "casual_chat":
        final_action = "casual_chat"
        reply = (
            str(state.get("casual_reply") or "").strip()
            or "我在听呢！随便聊聊也挺好，有需要帮忙安排的事随时告诉我。"
        )
    elif route_intent == "analytics_report":
        analytics = state.get("analytics_payload") or {}
        report = state.get("weekly_report_payload")
        overloaded = int(analytics.get("overloaded_days_count") or 0)
        cal = analytics.get("duration_calibration") or {}
        if report:
            reply = (
                f"已为你整理好 {report.get('week_start')} ~ {report.get('week_end')} 的周报草稿"
                f"（本周已完成 {report.get('completed_count', 0)} 项 · 关联进展 "
                f"{report.get('evidence_count', 0)} 条），可以直接点击下方复制："
            )
        else:
            cap_hours = round(float(analytics.get("daily_capacity_minutes", 480)) / 60, 1)
            reply = (
                f"为你整理了 {analytics.get('week_start')} ~ {analytics.get('week_end')} 的日程负荷分析：\n"
                f"- 偏满天数：**{overloaded}** 天（每日建议上限 {cap_hours} 小时）\n"
                f"- 节奏建议：{cal.get('pacing_advice', '样本还不多，继续记录几天后会越来越准')}"
            )
    elif route_intent == "workspace_query":
        final_action = "workspace_query"
        ws = state.get("workspace_query_payload") or {}
        bound = bool(ws.get("bound"))
        scope = str(ws.get("scope") or "status")
        since_label = str(ws.get("since_label") or "今天")
        gh_login = str(ws.get("github_login") or "").strip()
        repo = str(ws.get("repo") or "").strip()
        ws_error = ws.get("error")

        if not bound:
            reply = (
                "你还没有绑定 GitHub 账号哦。\n"
                "前往底栏 **「我的 → GitHub 代码关联」** 完成授权或填入个人访问令牌后，"
                "就可以直接问我今天的 commit 次数和代码进展啦！"
            )
        elif ws_error:
            reply = f"检测到你已绑定 GitHub{f'（@{gh_login}）' if gh_login else ''}，但本次查询遇到问题：{ws_error}"
        elif scope == "status":
            parts = [
                "你已经成功绑定 GitHub 啦！",
                f"- 绑定账号：{f'**@{gh_login}**' if gh_login else '已保存访问令牌'}",
            ]
            if repo:
                parts.append(f"- 默认追踪仓库：`{repo}`")
            parts.append("你可以直接问我「我今天 commit 了多少次」或「本周提交了多少代码」。")
            reply = "\n".join(parts)
        else:
            count = int(ws.get("commit_count") or 0)
            commits = list(ws.get("commits") or [])
            repo_breakdown = list(ws.get("repo_breakdown") or [])
            who = f"@{gh_login}" if gh_login else (repo or "当前账号")
            if count == 0:
                reply = (
                    f"{since_label}暂未在 GitHub（{who}）检测到新的 commit 记录。"
                    + (f"\n- 当前查询仓库：`{repo}`" if repo else "")
                )
            else:
                lines = [f"{since_label}你在 GitHub（{who}）共有 **{count}** 次 commit："]
                if repo_breakdown:
                    summary_parts = [
                        f"`{item['repo']}`（{item['count']} 次）"
                        for item in repo_breakdown[:5]
                        if item.get("repo") and item.get("count")
                    ]
                    if summary_parts:
                        lines.append("- 仓库分布：" + "、".join(summary_parts))
                shown = commits[:5]
                for idx, c in enumerate(shown, 1):
                    sha = f"`{c['sha']}` " if c.get("sha") else ""
                    rname = f"（{c['repo']}）" if c.get("repo") else ""
                    lines.append(f"{idx}. {sha}{c.get('message', '')}{rname}")
                if count > len(shown):
                    lines.append(f"...其余 {count - len(shown)} 次提交未全部展开。")
                reply = "\n".join(lines)
    elif route_intent == "weather_query":
        final_action = "weather_query"
        wq = state.get("weather_query_payload") or {}
        if not wq.get("configured"):
            reply = (
                "你还没有设置常用天气位置哦。\n"
                "前往底栏 **「我的 → 每日天气与定时提醒」** 定位或选择城市后，不仅能随时问我天气，每天 07:00 / 12:00 / 17:00 还会自动推送；"
                "现在也可以直接问我「上海今天天气怎么样」。"
            )
        elif wq.get("error"):
            reply = str(wq["error"])
        else:
            reply = format_weather_chat_reply(wq.get("snapshot") or {})
    elif route_intent == "device_probe":
        probe = state.get("device_probe_payload") or {}
        mode = probe.get("mode")
        if mode in {
            "unconfigured",
            "probe_failed",
            "launch",
            "launch_blocked",
            "device_action",
            "transfer",
        }:
            reply = str(probe.get("message") or "已完成操作检查。")
        elif state.get("device_action_result"):
            reply = format_device_action_reply(state["device_action_result"] or {})
        else:
            gpu = probe.get("gpu_summary") or "暂未读取到显卡状态"
            procs = probe.get("active_processes") or []
            reply = (
                f"已为你查看对端电脑最新状态：\n"
                f"- 显卡状态：{gpu}\n"
                f"- 运行中的进程：{len(procs)} 个"
            )
            if probe.get("has_error"):
                reply += f"\n- ⚠️ 设备日志发现异常提醒：{probe.get('error_summary', '')}"
    elif route_intent == "recall_knowledge":
        final_action = "knowledge_recall"
        recalled = state.get("recalled_reflections") or []
        if not recalled:
            reply = (
                "暂时还没有找到相关的历史复盘记录。"
                "你可以在日程详情里点「记录复盘」，把每次总结和待跟进的问题存下来。"
            )
        else:
            reply = state.get("recall_answer") or _format_fallback_recall_answer(recalled)
    elif route_intent == "query_schedule":
        final_action = "query_schedule"
        label = state.get("query_label") or "该时段"
        rows = state.get("query_results") or []
        active_rows = [r for r in rows if r.get("status") != "cancelled"]
        done_rows = [r for r in active_rows if r.get("status") == "done"]
        pending_rows = [r for r in active_rows if r.get("status") != "done"]
        if not active_rows:
            reply = f"{label}目前还没有安排日程，暂时没有待办事项。需要添加新安排直接告诉我即可。"
        else:
            if len(pending_rows) == 0:
                header = f"{label}共有 **{len(active_rows)}** 项安排，已经全部完成啦！"
            elif len(done_rows) > 0:
                header = (
                    f"{label}共有 **{len(active_rows)}** 项安排"
                    f"（已完成 {len(done_rows)} 项，待完成 {len(pending_rows)} 项）："
                )
            else:
                header = f"{label}共有 **{len(active_rows)}** 项待完成安排："
            lines = [header]
            for idx, r in enumerate(active_rows, 1):
                t_str = _format_local_hhmm(r.get("start_time"))
                loc = f" · {r['location']}" if r.get("location") else ""
                status_icon = "✅" if r.get("status") == "done" else "⚠️" if r.get("status") == "blocked" else "⏳"
                flag = "（待上游完成）" if r.get("status") == "blocked" else ""
                lines.append(f"{idx}. {status_icon} `{t_str}` **{r['title']}**{loc}{flag}")
            reply = "\n".join(lines)
    elif final_action == "approval_rejected":
        reply = "好的，已取消这次调整，原来的日程安排保持不变。"
    elif not is_valid:
        final_action = "validation_failed"
        reason_hint = errors[0] if errors else "时间或事项描述还不够完整"
        reply = (
            f"这条信息里的时间或事项还不太明确，我暂时没有帮你记下来。\n"
            f"- 原因提示：{reason_hint}\n"
            f"可以补充一下具体时间和事情名称，我马上帮你安排好。"
        )
    elif saved:
        authority_map = {"high": "重要", "medium": "常规", "low": "灵活"}
        auth_label = authority_map.get(saved.get("authority_level", "medium"), "常规")
        prefix_map = {
            "update": "已为你更新日程",
            "cancel": "已帮你取消日程",
        }
        prefix = prefix_map.get(final_action, "已为你记下日程")
        lines = [f"{prefix}：**{saved['title']}**（{auth_label}）"]
        time_range = _format_local_range(saved.get("start_time"), saved.get("end_time"))
        if time_range:
            lines.append(f"- 时间：{time_range}")
        if saved.get("location"):
            lines.append(f"- 地点：{saved['location']}")
        if decision == "capacity_plan_a" and cascaded:
            lines.append(
                f"- 已按方案 A 顺延 {len(cascaded)} 项低优先级事项为你腾出时间："
                + "、".join(f"《{c['title']}》" for c in cascaded)
            )
        elif decision == "capacity_plan_b":
            ot = (state.get("capacity_proposal") or {}).get("overtime_hours", 0)
            lines.append(f"- ⚠️ 已按方案 B 保留当日全部安排，预计需要多投入约 {ot} 小时。")
        elif cascaded:
            lines.append(
                f"- 已同步调整 {len(cascaded)} 个后续关联任务："
                + "、".join(c["title"] for c in cascaded)
            )
        reply = "\n".join(lines)

        if final_action in {"update", "cancel"} or decision in {
            "replace",
            "reschedule",
            "cascade_shift",
            "capacity_plan_a",
        }:
            raw_start = saved.get("start_time")
            proposed_dt = datetime.fromisoformat(str(raw_start)) if raw_start else None
            audience = "导师/相关同事" if saved.get("authority_level") == "high" else "相关伙伴"
            if decision == "capacity_plan_a" and cascaded:
                deferred_titles = "、".join(f"《{c['title']}》" for c in cascaded)
                scenario = f"当日安排较满，顺延 {deferred_titles} 以保障「{saved['title']}」"
            else:
                scenario = f"日程「{saved['title']}」有调整（{decision or final_action}）"
            draft_text = await generate_communication_draft(
                audience=audience,
                scenario=scenario,
                proposed_time=proposed_dt,
            )
            communication_draft = {"audience": audience, "draft_text": draft_text}
    else:
        action = intent.get("action", "ignore")
        final_action = action
        if action == "ignore":
            reply_hint = str(intent.get("reply_hint") or "").strip()
            user_text = (state.get("user_text") or "").strip()
            has_time_cue = bool(
                re.search(r"(?:\d{1,2}\s*[点:：]|(?:\d+|半)\s*(?:分钟|小时)后)", user_text)
            )
            if has_time_cue and not reply_hint:
                reply = (
                    f"你是想让我帮你记下「{user_text}」吗？\n"
                    f"如果是未来安排，可以直接说「提醒我 {user_text}」，我马上帮你添加。"
                )
            elif reply_hint:
                reply = reply_hint
            elif settings.llm_api_key and user_text and not _BUSINESS_GUARD_SIGNALS.search(user_text):
                try:
                    resp = await _invoke_llm(
                        [
                            SystemMessage(content=CASUAL_CHAT_SYSTEM_PROMPT),
                            HumanMessage(content=user_text),
                        ],
                        fast=True,
                    )
                    reply = (
                        resp.content.strip()
                        if isinstance(resp.content, str) and resp.content.strip()
                        else "我在听呢！有想聊的话题随时说，需要处理日程或电脑任务时也可以直接交给我。"
                    )
                except Exception:
                    reply = "我在听呢！有想聊的话题随时说，需要处理日程或电脑任务时也可以直接交给我。"
            else:
                reply = "收到啦！如果想添加日程、查今天任务进度或看电脑状态，随时直接跟我说。"
        else:
            reply = f"暂时没有在日程里找到「{intent.get('title') or ''}」，你可以核对一下标题再告诉我。"

    elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
    timings = dict(state.get("node_timings_ms") or {})
    timings["reply_node"] = elapsed_ms
    executed = list(state.get("executed_nodes") or [])
    executed.append("reply_node")

    total_duration_ms = sum(timings.values())
    trace_state: AgentState = {
        **state,
        "executed_nodes": executed,
        "node_timings_ms": timings,
    }
    trace_id = await _record_trace(
        trace_state, final_action=final_action, duration_ms=total_duration_ms
    )

    return {
        "reply_text": reply,
        "communication_draft": communication_draft,
        "final_action": final_action,
        "executed_nodes": executed,
        "node_timings_ms": timings,
        "trace_id": trace_id,
    }


def build_agent_graph(checkpointer: BaseCheckpointSaver[Any] | None = None):
    builder = StateGraph(AgentState)
    builder.add_node("dedup_node", dedup_node)
    builder.add_node("route_node", route_node)
    builder.add_node("casual_chat_node", casual_chat_node)
    builder.add_node("query_node", query_node)
    builder.add_node("workspace_query_node", workspace_query_node)
    builder.add_node("weather_query_node", weather_query_node)
    builder.add_node("knowledge_recall_node", knowledge_recall_node)
    builder.add_node("device_probe_node", device_probe_node)
    builder.add_node("device_approval_node", device_approval_node)
    builder.add_node("analytics_node", analytics_node)
    builder.add_node("parse_node", parse_node)
    builder.add_node("validate_node", validate_node)
    builder.add_node("guard_and_conflict_node", guard_and_conflict_node)
    builder.add_node("approval_node", approval_node)
    builder.add_node("persist_node", persist_node)
    builder.add_node("reply_node", reply_node)

    builder.add_edge(START, "dedup_node")
    builder.add_conditional_edges(
        "dedup_node",
        route_after_dedup,
        {"reply_node": "reply_node", "route_node": "route_node"},
    )
    builder.add_conditional_edges(
        "route_node",
        route_after_router,
        {
            "reply_node": "reply_node",
            "casual_chat_node": "casual_chat_node",
            "query_node": "query_node",
            "workspace_query_node": "workspace_query_node",
            "weather_query_node": "weather_query_node",
            "knowledge_recall_node": "knowledge_recall_node",
            "device_probe_node": "device_probe_node",
            "analytics_node": "analytics_node",
            "parse_node": "parse_node",
        },
    )
    builder.add_edge("casual_chat_node", "reply_node")
    builder.add_edge("query_node", "reply_node")
    builder.add_edge("workspace_query_node", "reply_node")
    builder.add_edge("weather_query_node", "reply_node")
    builder.add_edge("knowledge_recall_node", "reply_node")
    builder.add_conditional_edges(
      "device_probe_node",
      route_after_device_probe,
      {"device_approval_node": "device_approval_node", "reply_node": "reply_node"},
        )
    builder.add_edge("device_approval_node", "reply_node")
    builder.add_edge("analytics_node", "reply_node")
    builder.add_edge("parse_node", "validate_node")
    builder.add_conditional_edges(
        "validate_node",
        route_after_validate,
        {
            "guard_and_conflict_node": "guard_and_conflict_node",
            "query_node": "query_node",
            "workspace_query_node": "workspace_query_node",
            "parse_node": "parse_node",
            "reply_node": "reply_node",
        },
    )
    builder.add_conditional_edges(
        "guard_and_conflict_node",
        route_after_guard,
        {"approval_node": "approval_node", "persist_node": "persist_node"},
    )
    builder.add_edge("approval_node", "persist_node")
    builder.add_edge("persist_node", "reply_node")
    builder.add_edge("reply_node", END)

    return builder.compile(checkpointer=checkpointer)


_fallback_memory_saver = MemorySaver()
_runtime_graph: Any = None


def get_runtime_graph():
    """运行时优先使用已初始化的 PostgreSQL Checkpointer；离线测试自动降级为 MemorySaver。"""
    global _runtime_graph
    pg_saver = get_checkpointer()
    if pg_saver is not None:
        if _runtime_graph is None or getattr(_runtime_graph, "checkpointer", None) is not pg_saver:
            _runtime_graph = build_agent_graph(checkpointer=pg_saver)
        return _runtime_graph
    return build_agent_graph(checkpointer=_fallback_memory_saver)


# 兼容旧测试模块直接引用
agent_graph = build_agent_graph(checkpointer=_fallback_memory_saver)