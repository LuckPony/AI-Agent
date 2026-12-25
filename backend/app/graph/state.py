from __future__ import annotations

from typing import Any, TypedDict


class AgentState(TypedDict, total=False):
    # 输入层（保持 100% 可 JSON 序列化，适配后续 langgraph-checkpoint-postgres）
    request_id: str
    user_text: str
    image_base64: str | None
    image_mime: str | None
    image_object_key: str | None
    content_hash: str
    reference_now_iso: str

    # 入口防重状态
    dedup_hit: bool
    dedup_hit_count: int
    existing_event: dict[str, Any] | None

    # 解析与双层校验自纠环状态
    raw_llm_output: str
    validated_intent: dict[str, Any] | None
    is_valid: bool
    validation_errors: list[str]
    validation_error_history: list[dict[str, Any]]
    retry_count: int
    max_retries: int
    parse_error: str | None

    # 入库节点输出
    saved_event: dict[str, Any] | None
    final_action: str

    # 回复节点输出
    reply_text: str

    # 全链路可观测指标
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    context_watermark_ratio: float
    executed_nodes: list[str]
    node_timings_ms: dict[str, float]
    mcp_calls: list[dict[str, Any]]
    trace_id: str | None