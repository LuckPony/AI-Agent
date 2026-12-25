from __future__ import annotations

import asyncio
import base64
import json
import uuid
from collections.abc import AsyncGenerator
from typing import Any

from app.core.calendar_anchor import get_now
from app.core.hashing import compute_content_hash
from app.core.logging import get_logger, request_id_ctx_var
from app.core.storage import storage_service
from app.graph.agent_graph import MAX_SELF_CORRECTION_RETRIES, agent_graph
from app.graph.state import AgentState

logger = get_logger(__name__)


def format_sse(event_name: str, payload: dict[str, Any]) -> str:
    return f"event: {event_name}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


async def stream_chat_turn(
    *,
    text: str,
    image_bytes: bytes | None,
    image_filename: str | None,
    image_content_type: str | None,
) -> AsyncGenerator[str, None]:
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

    final_reply = ""
    saved_event: dict[str, Any] | None = None
    parse_error: str | None = None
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
        "trace_id": None,
    }

    try:
        async for chunk in agent_graph.astream(initial_state, stream_mode="updates"):
            for node_name, node_output in chunk.items():
                yield format_sse("node", {"node": node_name})

                if node_name == "dedup_node":
                    metrics["dedup_hit"] = bool(node_output.get("dedup_hit"))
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

                if "executed_nodes" in node_output:
                    metrics["executed_nodes"] = node_output["executed_nodes"]
                if "node_timings_ms" in node_output:
                    metrics["node_timings_ms"] = node_output["node_timings_ms"]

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

        logger.info(
            "chat_turn_completed",
            dedup_hit=metrics["dedup_hit"],
            saved=saved_event is not None,
            retry_count=metrics["retry_count"],
            total_tokens=metrics["total_tokens"],
            trace_id=metrics["trace_id"],
        )
        yield format_sse("done", {"parse_error": parse_error, "metrics": metrics})
    except Exception as exc:
        logger.exception("chat_turn_failed", error=str(exc))
        yield format_sse("error", {"message": str(exc)})