from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any

import tiktoken
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from langgraph.graph import END, START, StateGraph

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.graph.state import BaselineState
from app.repositories.event_repo import EventRepository

# V0 刻意保持极简 Prompt：仅给出当前时间戳，不注入锚定周历表、不做强 Schema 约束
BASELINE_SYSTEM_PROMPT = """你是一个个人日程与提醒助手。
请从用户输入的文字或图片中提取日程/提醒事项，并仅输出一个 JSON 对象，包含字段：
- is_event: boolean（是否包含需要记录的日程或提醒）
- title: string（事项标题）
- start_time: string 或 null（尽量使用 YYYY-MM-DD HH:MM 格式）
- end_time: string 或 null（尽量使用 YYYY-MM-DD HH:MM 格式）
- location: string 或 null（地点）
- notes: string 或 null（补充备注）

不要输出除 JSON 以外的多余解释。"""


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
        api_key=settings.llm_api_key,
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
        raise ValueError("LLM 输出不是 JSON 对象")
    return data


async def parse_node(state: BaselineState) -> BaselineState:
    """节点 1：调用多模态大模型解析用户输入（V0 基线，无强校验与自纠环）。"""
    llm = _get_llm()
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    user_text = (state.get("user_text") or "").strip()
    image_base64 = state.get("image_base64")
    image_mime = state.get("image_mime") or "image/png"

    prompt_text = (
        f"当前时间：{now_str}\n"
        f"用户输入：{user_text or '（用户仅上传了图片，请从图片中提取日程/提醒）'}"
    )

    if image_base64:
        human_msg = HumanMessage(
            content=[
                {"type": "text", "text": prompt_text},
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:{image_mime};base64,{image_base64}"},
                },
            ]
        )
    else:
        human_msg = HumanMessage(content=prompt_text)

    response = await llm.ainvoke([SystemMessage(content=BASELINE_SYSTEM_PROMPT), human_msg])
    raw_content = (
        response.content
        if isinstance(response.content, str)
        else json.dumps(response.content, ensure_ascii=False)
    )

    usage = getattr(response, "usage_metadata", None) or {}
    prompt_tokens = int(
        usage.get("input_tokens") or _estimate_tokens(BASELINE_SYSTEM_PROMPT + prompt_text)
    )
    completion_tokens = int(usage.get("output_tokens") or _estimate_tokens(raw_content))
    total_tokens = int(usage.get("total_tokens") or (prompt_tokens + completion_tokens))

    parsed_event: dict[str, Any] | None = None
    parse_error: str | None = None
    try:
        parsed_event = _extract_json_block(raw_content)
    except Exception as exc:
        parse_error = f"JSON 解析失败: {exc}"

    executed = list(state.get("executed_nodes") or [])
    executed.append("parse_node")

    return {
        "raw_llm_output": raw_content,
        "parsed_event": parsed_event,
        "parse_error": parse_error,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": total_tokens,
        "executed_nodes": executed,
    }


async def persist_node(state: BaselineState) -> BaselineState:
    """节点 2：通过 SQLAlchemy 2.0 Async + Repository 写入 PostgreSQL（V0 无防重/冲突/门禁）。"""
    parsed = state.get("parsed_event")
    saved_event: dict[str, Any] | None = None

    if parsed and parsed.get("is_event") and parsed.get("title"):
        source_type = "image" if state.get("image_base64") else "text"
        async with AsyncSessionLocal() as session:
            repo = EventRepository(session)
            created = await repo.create_event(
                title=str(parsed.get("title")).strip(),
                start_time=str(parsed.get("start_time")) if parsed.get("start_time") else None,
                end_time=str(parsed.get("end_time")) if parsed.get("end_time") else None,
                location=str(parsed.get("location")) if parsed.get("location") else None,
                source_type=source_type,
                source_text=state.get("user_text") or None,
                image_object_key=state.get("image_object_key"),
                notes=str(parsed.get("notes")) if parsed.get("notes") else None,
            )
            saved_event = {
                "id": str(created.id),
                "title": created.title,
                "start_time": created.start_time,
                "end_time": created.end_time,
                "location": created.location,
                "source_type": created.source_type,
                "source_text": created.source_text,
                "image_object_key": created.image_object_key,
                "image_url": None,
                "notes": created.notes,
                "created_at": created.created_at.isoformat(timespec="seconds"),
            }

    executed = list(state.get("executed_nodes") or [])
    executed.append("persist_node")

    return {
        "saved_event": saved_event,
        "executed_nodes": executed,
    }


async def reply_node(state: BaselineState) -> BaselineState:
    """节点 3：生成面向用户的回复文本。"""
    parse_error = state.get("parse_error")
    saved = state.get("saved_event")

    if parse_error:
        reply = (
            f"抱歉，V0 基线解析时格式出了点问题（{parse_error}），本次未能入库。\n"
            f"模型原始输出：\n{state.get('raw_llm_output', '')}"
        )
    elif saved:
        lines = [f"已为你记录日程：**{saved['title']}**"]
        if saved.get("start_time"):
            time_range = saved["start_time"]
            if saved.get("end_time"):
                time_range += f" ~ {saved['end_time']}"
            lines.append(f"- 时间：{time_range}")
        if saved.get("location"):
            lines.append(f"- 地点：{saved['location']}")
        if saved.get("notes"):
            lines.append(f"- 备注：{saved['notes']}")
        lines.append("\n（当前为 V0 工程基线：未启用强时间校验、防重与冲突审批）")
        reply = "\n".join(lines)
    else:
        reply = "收到！这条消息里暂未识别到需要写入日程表的明确事项。"

    executed = list(state.get("executed_nodes") or [])
    executed.append("reply_node")

    return {
        "reply_text": reply,
        "executed_nodes": executed,
    }


def build_baseline_graph():
    builder = StateGraph(BaselineState)
    builder.add_node("parse_node", parse_node)
    builder.add_node("persist_node", persist_node)
    builder.add_node("reply_node", reply_node)

    builder.add_edge(START, "parse_node")
    builder.add_edge("parse_node", "persist_node")
    builder.add_edge("persist_node", "reply_node")
    builder.add_edge("reply_node", END)
    return builder.compile()


baseline_graph = build_baseline_graph()