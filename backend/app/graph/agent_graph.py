from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any

import tiktoken
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from langgraph.graph import END, START, StateGraph
from pydantic import SecretStr, ValidationError

from app.core.calendar_anchor import build_anchored_calendar_table, get_now
from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.graph.state import AgentState
from app.repositories.event_repo import EventRepository
from app.schemas.agent_intent import (
    EventAction,
    ParsedIntentPayload,
    validate_intent_semantics,
)

MAX_SELF_CORRECTION_RETRIES = 3

SYSTEM_PROMPT_TEMPLATE = """你是「AI 首席幕僚」的日程语义解析引擎。
请严格根据下方【锚定周历表】解析用户输入的文字或图片，并**仅输出一个合法 JSON 对象**（不要输出多余解释）：

{calendar_table}

输出 JSON 必须严格符合以下字段规范：
- action: "create" | "update" | "cancel" | "ignore"
  * 闲聊、情绪吐槽、感谢、纯查询日程问题（如“明天有什么安排？”）、以及**已经完成的过去事件**（如“昨天已经汇报完了”），必须输出 "ignore"。
  * 若用户提到的时间点在今天已经过去（早于当前精确时间），且用户没有明确要求顺延到明天，也必须输出 "ignore"，并在 reason 中提醒时间已过，**严禁私自篡改日期**。
  * 明确的未来日程、DDL、待办事项（含无具体时间的模糊待办，如“整理报销单”）输出 "create"。
- title: string 或 null（action 为 create/update/cancel 时必填，简洁明确）
- start_time: string 或 null（必须使用带 +08:00 时区的 ISO-8601 格式，如 "2026-12-25T10:00:00+08:00"；若为无明确时间的模糊待办则为 null）
- end_time: string 或 null（ISO-8601 带 +08:00 时区；未指定结束时间则为 null）
- location: string 或 null
- notes: string 或 null
- authority_level: "high" | "medium" | "low"（正式答辩/导师会议/面试/教务硬截止选 high；日常任务选 medium；买文具/吃饭/可灵活调整琐事选 low）
- is_hard_ddl: boolean（正式会议、面试、逾期关闭的提交截止选 true，其余选 false）
- estimated_minutes: integer（预估耗时分钟数，范围 5~720，默认 60）
- depends_on_titles: string[]（若明确提到依赖某前置任务则填入前置任务名，否则 []）
- reason: string（简短说明解析或忽略原因）
"""


def _estimate_tokens(text: str) -> int:
    try:
        enc = tiktoken.get_encoding("cl100k_base")
        return len(enc.encode(text or ""))
    except Exception:
        return max(1, len(text or "") // 2)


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
    """独立封装 LLM 调用，便于单元测试通过 monkeypatch 注入 Mock 响应。"""
    llm = _get_llm()
    return await llm.ainvoke(messages)


async def parse_node(state: AgentState) -> AgentState:
    """节点 1：注入锚定周历表解析意图；若处于自纠轮次，回喂上轮校验报错。"""
    now_iso = state.get("reference_now_iso")
    now_dt = datetime.fromisoformat(now_iso) if now_iso else get_now()

    calendar_table = build_anchored_calendar_table(now_dt)
    system_prompt = SYSTEM_PROMPT_TEMPLATE.format(calendar_table=calendar_table)

    user_text = (state.get("user_text") or "").strip()
    image_base64 = state.get("image_base64")
    image_mime = state.get("image_mime") or "image/png"
    prev_errors = state.get("validation_errors") or []
    prev_raw = state.get("raw_llm_output") or ""

    prompt_parts = [
        f"用户输入：{user_text or '（用户仅上传了图片，请从图片中提取日程/提醒）'}"
    ]
    if prev_errors:
        err_lines = "\n".join(f"- {e}" for e in prev_errors)
        prompt_parts.append(
            f"\n【上轮输出校验失败，请严格修正以下错误并重新仅输出合法 JSON】\n"
            f"错误清单：\n{err_lines}\n"
            f"你上轮的原始输出：\n{prev_raw}"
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
        usage.get("input_tokens") or _estimate_tokens(system_prompt + prompt_text)
    )
    turn_completion_tokens = int(usage.get("output_tokens") or _estimate_tokens(raw_content))
    turn_total_tokens = int(
        usage.get("total_tokens") or (turn_prompt_tokens + turn_completion_tokens)
    )

    executed = list(state.get("executed_nodes") or [])
    executed.append("parse_node")

    return {
        "reference_now_iso": now_dt.isoformat(),
        "raw_llm_output": raw_content,
        "prompt_tokens": int(state.get("prompt_tokens") or 0) + turn_prompt_tokens,
        "completion_tokens": int(state.get("completion_tokens") or 0) + turn_completion_tokens,
        "total_tokens": int(state.get("total_tokens") or 0) + turn_total_tokens,
        "executed_nodes": executed,
    }


async def validate_node(state: AgentState) -> AgentState:
    """节点 2：Pydantic v2 双层校验（结构校验 + 领域语义校验）。"""
    raw_output = state.get("raw_llm_output") or ""
    now_iso = state.get("reference_now_iso")
    now_dt = datetime.fromisoformat(now_iso) if now_iso else get_now()
    retry_count = int(state.get("retry_count") or 0)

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
    next_retry = retry_count if is_valid else retry_count + 1

    executed = list(state.get("executed_nodes") or [])
    executed.append("validate_node")

    return {
        "is_valid": is_valid,
        "validation_errors": errors,
        "validated_intent": validated_dict,
        "retry_count": next_retry,
        "parse_error": None if is_valid else "; ".join(errors),
        "executed_nodes": executed,
    }


def route_after_validate(state: AgentState) -> str:
    """条件边路由：通过 -> persist_node；未通过且未超上限 -> parse_node 自纠；超上限 -> reply_node 降级。"""
    if state.get("is_valid"):
        return "persist_node"

    retry_count = int(state.get("retry_count") or 0)
    max_retries = int(state.get("max_retries") or MAX_SELF_CORRECTION_RETRIES)
    if retry_count < max_retries:
        return "parse_node"
    return "reply_node"


async def persist_node(state: AgentState) -> AgentState:
    """节点 3：将通过双层校验的合法意图写入 PostgreSQL（强类型 TIMESTAMPTZ）。"""
    intent_dict = state.get("validated_intent")
    saved_event: dict[str, Any] | None = None

    if intent_dict:
        payload = ParsedIntentPayload.model_validate(intent_dict)
        if payload.action == EventAction.CREATE and payload.title:
            source_type = "image" if state.get("image_base64") else "text"
            async with AsyncSessionLocal() as session:
                repo = EventRepository(session)
                created = await repo.create_event(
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
                saved_event = {
                    "id": str(created.id),
                    "title": created.title,
                    "start_time": created.start_time.isoformat() if created.start_time else None,
                    "end_time": created.end_time.isoformat() if created.end_time else None,
                    "location": created.location,
                    "source_type": created.source_type,
                    "source_text": created.source_text,
                    "image_object_key": created.image_object_key,
                    "image_url": None,
                    "notes": created.notes,
                    "status": created.status,
                    "authority_level": created.authority_level,
                    "is_hard_ddl": created.is_hard_ddl,
                    "estimated_minutes": created.estimated_minutes,
                    "actual_minutes": created.actual_minutes,
                    "version": created.version,
                    "created_at": created.created_at.isoformat(timespec="seconds"),
                    "updated_at": created.updated_at.isoformat(timespec="seconds"),
                }

    executed = list(state.get("executed_nodes") or [])
    executed.append("persist_node")

    return {
        "saved_event": saved_event,
        "executed_nodes": executed,
    }


async def reply_node(state: AgentState) -> AgentState:
    """节点 4：生成最终回复（成功入库 / 忽略说明 / 超上限安全降级）。"""
    is_valid = bool(state.get("is_valid"))
    saved = state.get("saved_event")
    intent = state.get("validated_intent") or {}
    retry_count = int(state.get("retry_count") or 0)
    errors = state.get("validation_errors") or []

    if not is_valid:
        err_text = "\n".join(f"- {e}" for e in errors)
        reply = (
            f"经过 {retry_count} 轮 Schema 与语义自纠后，仍无法确认合法日程，已安全拦截（未写入脏数据）。\n"
            f"校验未通过原因：\n{err_text}"
        )
    elif saved:
        authority_map = {"high": "高权威", "medium": "常规", "low": "低优"}
        auth_label = authority_map.get(saved.get("authority_level", "medium"), "常规")
        lines = [f"已为你记录日程：**{saved['title']}**（{auth_label}）"]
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
        reason = intent.get("reason")
        if action == "ignore":
            reply = f"收到！本次未写入日程表。{f'（原因：{reason}）' if reason else ''}"
        else:
            reply = (
                f"已识别到 `{action}` 意图（{intent.get('title') or '未命名'}），"
                "变更/取消审批与账本版本追踪将在 V1b/V2a 阶段正式接入。"
            )

    executed = list(state.get("executed_nodes") or [])
    executed.append("reply_node")

    return {
        "reply_text": reply,
        "executed_nodes": executed,
    }


def build_agent_graph():
    builder = StateGraph(AgentState)
    builder.add_node("parse_node", parse_node)
    builder.add_node("validate_node", validate_node)
    builder.add_node("persist_node", persist_node)
    builder.add_node("reply_node", reply_node)

    builder.add_edge(START, "parse_node")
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