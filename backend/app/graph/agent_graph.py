from __future__ import annotations

import json
import re
import time
import uuid
from datetime import datetime
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from langgraph.graph import END, START, StateGraph
from pydantic import SecretStr, ValidationError

from app.core.calendar_anchor import build_anchored_calendar_table, get_now
from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.core.hashing import compute_content_hash, compute_watermark_ratio, count_tokens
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
from app.schemas.agent_intent import (
    EventAction,
    ParsedIntentPayload,
    validate_intent_semantics,
)

logger = get_logger(__name__)

MAX_SELF_CORRECTION_RETRIES = 3

# 精简版 System Prompt：保持强语义边界，同时压降每轮基础 Token 消耗
SYSTEM_PROMPT_TEMPLATE = """你是日程解析引擎。严格查下方锚定周历表，仅输出 1 个合法 JSON 对象（禁止多余文本）：
{calendar_table}

规则：
1. action: "create"|"update"|"cancel"|"ignore"
   - 闲聊、感谢、纯查询日程、已完成过去事件、或今天已过且未要求改期的时刻 -> 必须 "ignore"（严禁私自篡改日期）。
   - 明确未来日程/DDL/无具体时间待办 -> "create"；明确要求修改已有日程 -> "update"。
2. 字段：title(string|null)、start_time/end_time(带+08:00的ISO-8601或null)、location/notes(string|null)、authority_level("high"|"medium"|"low")、is_hard_ddl(bool)、estimated_minutes(int 5~720,默认60)、depends_on_titles(string[])、reason(string)。
   - high: 正式答辩/导师会议/面试/教务硬截止；medium: 常规任务；low: 杂事/闲聊。
"""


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
        "version": ev.version,
        "created_at": ev.created_at.isoformat(timespec="seconds"),
        "updated_at": ev.updated_at.isoformat(timespec="seconds"),
    }


def _get_llm() -> ChatOpenAI:
    if not settings.llm_api_key:
        raise RuntimeError("未配置 LLM_API_KEY，请检查 backend/.env 文件。")
    return ChatOpenAI(
        base_url=settings.llm_base_url,
        api_key=SecretStr(settings.llm_api_key),
        model=settings.llm_model,
        temperature=settings.llm_temperature,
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


async def _invoke_llm(messages: list[SystemMessage | HumanMessage]) -> Any:
    llm = _get_llm()
    return await llm.ainvoke(messages)


async def _lookup_content_hash(content_hash: str) -> tuple[int, dict[str, Any]] | None:
    async with AsyncSessionLocal() as session:
        repo = ContentHashRepository(session)
        found = await repo.find_and_touch(content_hash)
        if found is None:
            return None
        record, event = found
        return record.hit_count, _serialize_event(event)


async def _record_trace(state: AgentState, final_action: str, duration_ms: float) -> str | None:
    try:
        saved = state.get("saved_event") or state.get("existing_event")
        event_uuid = uuid.UUID(str(saved["id"])) if saved and saved.get("id") else None
        async with AsyncSessionLocal() as session:
            repo = TraceRepository(session)
            trace = await repo.create_trace(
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
    """入口节点 0：基于 SHA-256 content_hash 拦截重复投递，命中时零 Token 直接短路。"""
    t0 = time.perf_counter()
    content_hash = state.get("content_hash") or compute_content_hash(
        state.get("user_text") or ""
    )

    hit_info = await _lookup_content_hash(content_hash)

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
    return "reply_node" if state.get("dedup_hit") else "parse_node"


async def parse_node(state: AgentState) -> AgentState:
    """节点 1：注入精简锚定周历表解析意图；自纠轮次自动回喂历史校验报错。"""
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

    response = await _invoke_llm([SystemMessage(content=system_prompt), human_msg])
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

    if watermark >= settings.token_watermark_warn_ratio:
        logger.warning(
            "token_watermark_high",
            total_tokens=new_total_tokens,
            ratio=watermark,
        )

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
        return "persist_node"

    retry_count = int(state.get("retry_count") or 0)
    max_retries = int(state.get("max_retries") or MAX_SELF_CORRECTION_RETRIES)
    if retry_count < max_retries:
        return "parse_node"
    return "reply_node"


async def persist_node(state: AgentState) -> AgentState:
    """节点 3：写入 PostgreSQL 事件主表 + Commitment Ledger 版本快照 + content_hash 防重表。"""
    t0 = time.perf_counter()
    intent_dict = state.get("validated_intent")
    saved_event: dict[str, Any] | None = None
    final_action = "ignore"

    if intent_dict:
        payload = ParsedIntentPayload.model_validate(intent_dict)
        final_action = payload.action.value
        source_type = "image" if state.get("image_base64") else "text"
        content_hash = state.get("content_hash")

        if payload.action == EventAction.CREATE and payload.title:
            async with AsyncSessionLocal() as session:
                event_repo = EventRepository(session)
                ledger_repo = LedgerRepository(session)
                hash_repo = ContentHashRepository(session)

                created = await event_repo.create_event(
                    title=payload.title,
                    start_time=payload.start_time,
                    end_time=payload.end_time,
                    location=payload.location,
                    source_type=source_type,
                    source_text=state.get("user_text") or None,
                    image_object_key=state.get("image_object_key"),
                    notes=payload.notes,
                    authority_level=payload.authority_level.value,
                    is_hard_ddl=payload.is_hard_ddl,
                    estimated_minutes=payload.estimated_minutes,
                )
                await ledger_repo.append_version(
                    event=created,
                    change_type="create",
                    old_snapshot=None,
                    source_text=state.get("user_text") or None,
                    source_object_key=state.get("image_object_key"),
                    actor="agent",
                )
                if content_hash:
                    await hash_repo.register_hash(
                        content_hash=content_hash,
                        source_type=source_type,
                        event_id=created.id,
                        raw_preview=state.get("user_text") or payload.title,
                    )
                saved_event = _serialize_event(created)

        elif payload.action == EventAction.UPDATE and payload.title:
            async with AsyncSessionLocal() as session:
                event_repo = EventRepository(session)
                ledger_repo = LedgerRepository(session)

                target = await event_repo.find_latest_by_title(payload.title)
                if target is not None:
                    old_snap = build_event_snapshot(target)
                    updates: dict[str, Any] = {}
                    if payload.start_time is not None:
                        updates["start_time"] = payload.start_time
                    if payload.end_time is not None:
                        updates["end_time"] = payload.end_time
                    if payload.location is not None:
                        updates["location"] = payload.location
                    if payload.notes is not None:
                        updates["notes"] = payload.notes
                    if updates:
                        updated = await event_repo.update_event_fields(target, updates)
                        await ledger_repo.append_version(
                            event=updated,
                            change_type="update",
                            old_snapshot=old_snap,
                            source_text=state.get("user_text") or None,
                            source_object_key=state.get("image_object_key"),
                            actor="agent",
                        )
                        saved_event = _serialize_event(updated)

    elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
    timings = dict(state.get("node_timings_ms") or {})
    timings["persist_node"] = elapsed_ms
    executed = list(state.get("executed_nodes") or [])
    executed.append("persist_node")

    return {
        "saved_event": saved_event,
        "final_action": final_action,
        "executed_nodes": executed,
        "node_timings_ms": timings,
    }


async def reply_node(state: AgentState) -> AgentState:
    """节点 4：生成回复并持久化本次全链路 AgentTrace。"""
    t0 = time.perf_counter()
    dedup_hit = bool(state.get("dedup_hit"))
    existing = state.get("existing_event")
    is_valid = bool(state.get("is_valid"))
    saved = state.get("saved_event")
    intent = state.get("validated_intent") or {}
    retry_count = int(state.get("retry_count") or 0)
    errors = state.get("validation_errors") or []
    final_action = state.get("final_action") or ("dedup_hit" if dedup_hit else "failed")

    if dedup_hit and existing:
        hit_count = int(state.get("dedup_hit_count") or 2)
        reply = (
            f"检测到重复投递（SHA-256 防重命中第 {hit_count} 次），已自动拦截未重复建单（本次消耗 0 Token）。\n"
            f"- 复用已有日程：**{existing['title']}**（v{existing.get('version', 1)}）"
            + (f"\n- 时间：{existing['start_time']}" if existing.get("start_time") else "")
        )
    elif not is_valid:
        final_action = "validation_failed"
        err_text = "\n".join(f"- {e}" for e in errors)
        reply = (
            f"经过 {retry_count} 轮 Schema 与语义自纠后，仍无法确认合法日程，已安全拦截（未写入脏数据）。\n"
            f"校验未通过原因：\n{err_text}"
        )
    elif saved:
        authority_map = {"high": "高权威", "medium": "常规", "low": "低优"}
        auth_label = authority_map.get(saved.get("authority_level", "medium"), "常规")
        ver = saved.get("version", 1)
        prefix = "已更新日程并记入承诺账本" if final_action == "update" else "已为你记录日程"
        lines = [f"{prefix}：**{saved['title']}**（{auth_label} · v{ver}）"]
        if saved.get("start_time"):
            time_range = saved["start_time"]
            if saved.get("end_time"):
                time_range += f" ~ {saved['end_time']}"
            lines.append(f"- 时间：{time_range}")
        if saved.get("location"):
            lines.append(f"- 地点：{saved['location']}")
        lines.append(
            f"- 预估耗时：{saved.get('estimated_minutes', 60)} 分钟"
            + (" · 硬 DDL" if saved.get("is_hard_ddl") else "")
        )
        if saved.get("notes"):
            lines.append(f"- 备注：{saved['notes']}")
        if retry_count > 0:
            lines.append(f"\n（本次经过 {retry_count} 轮 Schema 自动纠错后通过校验）")
        reply = "\n".join(lines)
    else:
        action = intent.get("action", "ignore")
        final_action = action
        reason = intent.get("reason")
        if action == "ignore":
            reply = f"收到！本次未写入日程表。{f'（原因：{reason}）' if reason else ''}"
        elif action == "update":
            reply = f"未在账本中找到标题匹配「{intent.get('title') or ''}」的既有日程，请确认事项名称或先新建。"
        else:
            reply = (
                f"已识别到 `{action}` 意图（{intent.get('title') or '未命名'}），"
                "高权威取消门禁与冲突审批将在 V2a 阶段正式接入。"
            )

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
    trace_id = await _record_trace(trace_state, final_action=final_action, duration_ms=total_duration_ms)

    return {
        "reply_text": reply,
        "final_action": final_action,
        "executed_nodes": executed,
        "node_timings_ms": timings,
        "trace_id": trace_id,
    }


def build_agent_graph():
    builder = StateGraph(AgentState)
    builder.add_node("dedup_node", dedup_node)
    builder.add_node("parse_node", parse_node)
    builder.add_node("validate_node", validate_node)
    builder.add_node("persist_node", persist_node)
    builder.add_node("reply_node", reply_node)

    builder.add_edge(START, "dedup_node")
    builder.add_conditional_edges(
        "dedup_node",
        route_after_dedup,
        {
            "reply_node": "reply_node",
            "parse_node": "parse_node",
        },
    )
    builder.add_edge("parse_node", "validate_node")
    builder.add_conditional_edges(
        "validate_node",
        route_after_validate,
        {
            "persist_node": "persist_node",
            "parse_node": "parse_node",
            "reply_node": "reply_node",
        },
    )
    builder.add_edge("persist_node", "reply_node")
    builder.add_edge("reply_node", END)
    return builder.compile()


agent_graph = build_agent_graph()