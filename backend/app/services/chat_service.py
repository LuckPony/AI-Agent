from __future__ import annotations

import asyncio
import base64
import json
import uuid
from collections.abc import AsyncGenerator
from typing import Any

from langgraph.types import Command

from app.core.calendar_anchor import get_now
from app.core.hashing import compute_content_hash
from app.core.logging import get_logger, request_id_ctx_var
from app.core.storage import storage_service
from app.graph.agent_graph import MAX_SELF_CORRECTION_RETRIES, get_runtime_graph
from app.graph.state import AgentState

logger = get_logger(__name__)


def format_sse(event_name: str, payload: dict[str, Any]) -> str:
    return f"event: {event_name}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


async def _drive_graph_stream(
    graph: Any,
    graph_input: Any,
    thread_id: str,
) -> AsyncGenerator[str, None]:
    config = {"configurable": {"thread_id": thread_id}}
    final_reply = ""
    saved_event: dict[str, Any] | None = None
    weekly_plan_payload: dict[str, Any] | None = None
    recalled_reflections: list[dict[str, Any]] = []
    device_probe_payload: dict[str, Any] | None = None
    analytics_payload: dict[str, Any] | None = None
    weekly_report_payload: dict[str, Any] | None = None
    communication_draft: dict[str, str] | None = None
    parse_error: str | None = None
    interrupted_payload: dict[str, Any] | None = None
    metrics: dict[str, Any] = {
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "total_tokens": 0,
        "context_watermark_ratio": 0.0,
        "retry_count": 0,
        "dedup_hit": False,
        "validation_errors": [],
        "validation_error_history": [],
        "executed_nodes": [],
        "node_timings_ms": {},
        "mcp_calls": [],
        "trace_id": None,
        "thread_id": thread_id,
    }

    try:
        async for chunk in graph.astream(graph_input, config=config, stream_mode="updates"):
            for node_name, node_output in chunk.items():
                if node_name == "__interrupt__":
                    if isinstance(node_output, tuple | list) and node_output:
                        first_int = node_output[0]
                        interrupted_payload = (
                            first_int.value if hasattr(first_int, "value") else dict(first_int)
                        )
                    continue

                yield format_sse("node", {"node": node_name})

                if not isinstance(node_output, dict):
                    continue

                if node_name == "dedup_node":
                    metrics["dedup_hit"] = bool(node_output.get("dedup_hit"))
                elif node_name == "query_node":
                    weekly_plan_payload = node_output.get("weekly_plan_payload")
                elif node_name == "device_probe_node":
                    probe = node_output.get("device_probe_payload")
                    if isinstance(probe, dict) and probe.get("mode") == "probe":
                        device_probe_payload = probe
                elif node_name == "analytics_node":
                    analytics_payload = node_output.get("analytics_payload")
                    weekly_report_payload = node_output.get("weekly_report_payload")
                elif node_name == "knowledge_recall_node":
                    recalled_reflections = list(node_output.get("recalled_reflections") or [])
                    metrics["prompt_tokens"] = node_output.get("prompt_tokens", 0)
                    metrics["completion_tokens"] = node_output.get("completion_tokens", 0)
                    metrics["total_tokens"] = node_output.get("total_tokens", 0)
                    metrics["context_watermark_ratio"] = node_output.get(
                        "context_watermark_ratio", 0.0
                    )
                elif node_name == "parse_node":
                    metrics["prompt_tokens"] = node_output.get("prompt_tokens", 0)
                    metrics["completion_tokens"] = node_output.get("completion_tokens", 0)
                    metrics["total_tokens"] = node_output.get("total_tokens", 0)
                    metrics["context_watermark_ratio"] = node_output.get(
                        "context_watermark_ratio", 0.0
                    )
                elif node_name == "validate_node":
                    parse_error = node_output.get("parse_error")
                    metrics["retry_count"] = node_output.get("retry_count", 0)
                    metrics["validation_errors"] = node_output.get("validation_errors", [])
                    metrics["validation_error_history"] = node_output.get(
                        "validation_error_history", []
                    )
                elif node_name == "persist_node":
                    saved_event = node_output.get("saved_event")
                elif node_name == "reply_node":
                    final_reply = node_output.get("reply_text", "")
                    metrics["trace_id"] = node_output.get("trace_id")
                    communication_draft = node_output.get("communication_draft")

                if "executed_nodes" in node_output:
                    metrics["executed_nodes"] = node_output["executed_nodes"]
                if "node_timings_ms" in node_output:
                    metrics["node_timings_ms"] = node_output["node_timings_ms"]
                if "mcp_calls" in node_output:
                    metrics["mcp_calls"] = node_output["mcp_calls"]

        if interrupted_payload is not None:
            snapshot = await graph.aget_state(config)
            checkpoint_id = (
                snapshot.config.get("configurable", {}).get("checkpoint_id")
                if snapshot and snapshot.config
                else uuid.uuid4().hex
            )
            yield format_sse(
                "approval_required",
                {
                    "thread_id": thread_id,
                    "checkpoint_id": str(checkpoint_id),
                    "payload": interrupted_payload,
                },
            )
            yield format_sse("done", {"parse_error": None, "metrics": metrics})
            return

        chunk_size = 6
        for idx in range(0, len(final_reply), chunk_size):
            yield format_sse("delta", {"content": final_reply[idx : idx + chunk_size]})
            await asyncio.sleep(0.015)

        if saved_event is not None:
            obj_key = saved_event.get("image_object_key")
            if obj_key:
                try:
                    saved_event["image_url"] = await storage_service.presign_get_url(obj_key)
                except Exception as exc:
                    logger.warning("presign_url_failed", object_key=obj_key, error=str(exc))
            yield format_sse("event_created", {"event": saved_event})

        if weekly_plan_payload is not None:
            yield format_sse("weekly_plan", {"plan": weekly_plan_payload})

        if recalled_reflections:
            yield format_sse("knowledge_recalled", {"items": recalled_reflections})

        if device_probe_payload is not None:
            yield format_sse("device_probe", {"probe": device_probe_payload})

        if analytics_payload is not None:
            yield format_sse("analytics_card", {"analytics": analytics_payload})

        if weekly_report_payload is not None:
            yield format_sse("weekly_report_card", {"report": weekly_report_payload})

        if communication_draft is not None:
            yield format_sse("communication_draft", communication_draft)

        yield format_sse("done", {"parse_error": parse_error, "metrics": metrics})
    except Exception as exc:
        logger.exception("chat_turn_failed", error=str(exc))
        yield format_sse("error", {"message": str(exc)})


async def stream_chat_turn(
    *,
    text: str,
    image_bytes: bytes | None,
    image_filename: str | None,
    image_content_type: str | None,
    thread_id: str | None = None,
    owner_username: str = "admin",
) -> AsyncGenerator[str, None]:
    active_thread_id = thread_id or f"thr-{uuid.uuid4().hex}"
    content_hash = compute_content_hash(text, image_bytes)
    image_base64: str | None = None
    image_mime: str | None = None
    image_object_key: str | None = None

    if image_bytes:
        image_mime = image_content_type or "image/png"
        image_object_key = await storage_service.upload_bytes(
            data=image_bytes,
            content_type=image_mime,
            filename=image_filename,
            prefix="chat-images",
        )
        image_base64 = base64.b64encode(image_bytes).decode("utf-8")
        logger.info("chat_image_uploaded", object_key=image_object_key, size=len(image_bytes))

    initial_state: AgentState = {
        "request_id": request_id_ctx_var.get() or uuid.uuid4().hex,
        "thread_id": active_thread_id,
        "owner_username": owner_username,
        "user_text": text.strip(),
        "image_base64": image_base64,
        "image_mime": image_mime,
        "image_object_key": image_object_key,
        "content_hash": content_hash,
        "reference_now_iso": get_now().isoformat(),
        "max_retries": MAX_SELF_CORRECTION_RETRIES,
        "executed_nodes": [],
        "node_timings_ms": {},
        "mcp_calls": [],
    }

    graph = get_runtime_graph()
    async for frame in _drive_graph_stream(graph, initial_state, active_thread_id):
        yield frame


async def stream_approval_resume(
    *,
    thread_id: str,
    decision: str,
    new_start_time_iso: str | None = None,
) -> AsyncGenerator[str, None]:
    graph = get_runtime_graph()
    resume_payload: dict[str, Any] = {"decision": decision}
    if new_start_time_iso:
        resume_payload["new_start_time"] = new_start_time_iso
    async for frame in _drive_graph_stream(graph, Command(resume=resume_payload), thread_id):
        yield frame