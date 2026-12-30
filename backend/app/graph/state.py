from __future__ import annotations

from typing import Any, TypedDict


class AgentState(TypedDict, total=False):
    # 输入层（全部保持可 JSON 序列化，适配 langgraph-checkpoint-postgres）
    request_id: str
    thread_id: str
    owner_username: str
    user_text: str
    image_base64: str | None
    image_mime: str | None
    image_object_key: str | None
    content_hash: str
    reference_now_iso: str

    # 入口防重、噪音剪枝、查询、知识召回、跨设备巡检与周度分析/周报路由
    dedup_hit: bool
    dedup_hit_count: int
    existing_event: dict[str, Any] | None
    route_intent: str  # noise_chat | casual_chat | query_schedule | workspace_query | weather_query | recall_knowledge | device_probe | analytics_report | event_intent
    casual_reply: str | None
    query_label: str
    query_results: list[dict[str, Any]]
    weekly_plan_payload: dict[str, Any] | None
    recalled_reflections: list[dict[str, Any]]
    recall_answer: str
    device_probe_payload: dict[str, Any] | None
    device_action_plan: dict[str, Any] | None
    device_action_result: dict[str, Any] | None
    workspace_query_payload: dict[str, Any] | None
    weather_query_payload: dict[str, Any] | None
    analytics_payload: dict[str, Any] | None
    weekly_report_payload: dict[str, Any] | None
    communication_draft: dict[str, str] | None

    # 解析与双层校验自纠环状态
    raw_llm_output: str
    validated_intent: dict[str, Any] | None
    is_valid: bool
    validation_errors: list[str]
    validation_error_history: list[dict[str, Any]]
    retry_count: int
    max_retries: int
    parse_error: str | None

    # Scope Guard 门禁 + 时间冲突 + DAG 阻塞 + 容量超载 A/B 审批 + 对端电脑操作审批
    needs_approval: bool
    approval_payload: dict[str, Any] | None
    approval_decision: dict[str, Any] | None
    conflict_events: list[dict[str, Any]]
    target_event: dict[str, Any] | None
    blocked_downstream_events: list[dict[str, Any]]
    suggested_slot_iso: str | None
    capacity_proposal: dict[str, Any] | None

    # 入库节点输出
    saved_event: dict[str, Any] | None
    cascaded_events: list[dict[str, Any]]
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