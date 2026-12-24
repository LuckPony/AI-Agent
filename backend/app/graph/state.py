from __future__ import annotations

from typing import Any, TypedDict


class BaselineState(TypedDict, total=False):
    # 输入层（保持全部可 JSON 序列化，为后续 Postgres Checkpointer 做好准备）
    user_text: str
    image_base64: str | None
    image_mime: str | None
    image_object_key: str | None

    # 解析节点输出（V0 刻意不做 Pydantic 强校验与自纠）
    raw_llm_output: str
    parsed_event: dict[str, Any] | None
    parse_error: str | None

    # 入库节点输出
    saved_event: dict[str, Any] | None

    # 回复节点输出
    reply_text: str

    # 基础观测指标（用于 V0 基线统计）
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    executed_nodes: list[str]