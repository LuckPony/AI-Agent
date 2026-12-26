from __future__ import annotations

import asyncio
import json
import sys
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from langgraph.types import Command

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.core.calendar_anchor import get_now  # noqa: E402
from app.core.checkpointer import close_checkpointer, init_checkpointer  # noqa: E402
from app.core.database import AsyncSessionLocal, dispose_engine  # noqa: E402
from app.core.hashing import compute_content_hash  # noqa: E402
from app.core.redis_lock import close_redis  # noqa: E402
from app.graph.agent_graph import build_agent_graph  # noqa: E402
from app.repositories.event_repo import EventRepository  # noqa: E402
from app.services.calendar_service import build_ics_feed  # noqa: E402
from app.services.mcp_client import mcp_client  # noqa: E402


def compute_expected_date(item: dict, now: datetime) -> str | None:
    if "relative_day_offset" in item:
        return (now + timedelta(days=item["relative_day_offset"])).strftime("%Y-%m-%d")
    if "week_offset" in item and "weekday" in item:
        current_monday = now - timedelta(days=now.weekday())
        target_day = current_monday + timedelta(weeks=item["week_offset"], days=item["weekday"])
        return target_day.strftime("%Y-%m-%d")
    return None


async def main() -> None:
    saver = await init_checkpointer()
    graph = build_agent_graph(checkpointer=saver)

    async with AsyncSessionLocal() as session:
        repo = EventRepository(session)
        await repo.truncate_events()

    dataset_path = Path(__file__).resolve().parent / "baseline_dataset_30.json"
    dataset = json.loads(dataset_path.read_text(encoding="utf-8"))
    now = get_now()

    total_cases = len(dataset)
    format_invalid_count = 0
    time_check_total = 0
    time_error_count = 0
    dup_total = 0
    dup_created_count = 0
    dup_blocked_count = 0
    past_false_positive = 0
    past_total = 0
    noise_pruned_count = 0
    query_routed_count = 0
    weekly_plan_cards = 0
    total_retries = 0
    total_tokens_sum = 0
    first_meeting_event_id: str | None = None
    details = []

    print(
        f"开始运行 V3a（FastMCP + ARQ 语音 + pgvector 复盘记忆）评测（共 {total_cases} 条 + 复盘召回验证，基准：{now.isoformat(timespec='seconds')}）...\n"
    )

    for item in dataset:
        content_hash = compute_content_hash(item["text"])
        thread_id = f"eval-v3a-{item['id']}-{uuid.uuid4().hex[:6]}"
        config = {"configurable": {"thread_id": thread_id}}

        result = await graph.ainvoke(
            {
                "request_id": thread_id,
                "thread_id": thread_id,
                "user_text": item["text"],
                "content_hash": content_hash,
                "reference_now_iso": now.isoformat(),
                "max_retries": 3,
                "executed_nodes": [],
                "mcp_calls": [],
            },
            config=config,
        )

        if "__interrupt__" in result:
            result = await graph.ainvoke(Command(resume={"decision": "parallel"}), config=config)

        dedup_hit = bool(result.get("dedup_hit"))
        route_intent = result.get("route_intent")
        if route_intent == "noise_chat":
            noise_pruned_count += 1
        elif route_intent == "query_schedule":
            query_routed_count += 1
            if result.get("weekly_plan_payload"):
                weekly_plan_cards += 1

        is_valid = (
            True
            if (dedup_hit or route_intent in {"noise_chat", "query_schedule", "recall_knowledge"})
            else bool(result.get("is_valid"))
        )
        intent = result.get("validated_intent") or {}
        saved = result.get("saved_event")
        if item["id"] == 1 and saved:
            first_meeting_event_id = str(saved["id"])

        retries = int(result.get("retry_count") or 0)
        tokens = int(result.get("total_tokens") or 0)
        total_retries += retries
        total_tokens_sum += tokens

        if not is_valid:
            format_invalid_count += 1

        expected_date = compute_expected_date(item, now)
        actual_start = intent.get("start_time")
        time_wrong: bool | None = None
        if expected_date is not None and not dedup_hit and intent.get("action") == "create":
            time_check_total += 1
            actual_date = str(actual_start or "")[:10]
            time_wrong = actual_date != expected_date
            if time_wrong:
                time_error_count += 1

        if item.get("category") == "past_time":
            past_total += 1
            if saved is not None:
                past_false_positive += 1

        if item.get("is_duplicate"):
            dup_total += 1
            if dedup_hit:
                dup_blocked_count += 1
            elif saved is not None:
                dup_created_count += 1

        status_flag = (
            "DEDUP_BLOCKED(0 tok)"
            if dedup_hit
            else "NOISE_PRUNED(0 tok)"
            if route_intent == "noise_chat"
            else "QUERY+MCP(0 tok)"
            if route_intent == "query_schedule"
            else "SCHEMA_FAIL"
            if not is_valid
            else f"TIME_ERR(期望 {expected_date}, 实际 {actual_start})"
            if time_wrong
            else f"OK({intent.get('action', 'none')})"
        )
        print(
            f"[{item['id']:02d}/{total_cases}] {status_flag:<24} | retry={retries} | tokens={tokens:<4} | {item['text'][:24]}"
        )
        details.append(
            {
                "id": item["id"],
                "category": item["category"],
                "text": item["text"],
                "route_intent": route_intent,
                "dedup_hit": dedup_hit,
                "mcp_calls_count": len(result.get("mcp_calls") or []),
                "expected_date": expected_date,
                "action": result.get("final_action"),
                "actual_start_time": actual_start,
                "is_valid": is_valid,
                "retry_count": retries,
                "time_wrong": time_wrong,
                "saved_event_id": saved["id"] if saved else None,
                "total_tokens": tokens,
            }
        )

    # V3a 专项验收：经 knowledge-mcp 写入复盘向量，并测试对话中语义召回 Top-1 命中 + MCP Trace 记录
    knowledge_recall_hit = False
    knowledge_mcp_transport = "none"
    if first_meeting_event_id:
        _, save_trace = await mcp_client.save_reflection(
            event_id=first_meeting_event_id,
            summary="导师认可第三章实验架构，但强调必须补齐消融实验的单模态基线对比并检查 MCP 延迟分布。",
            open_issues=["补齐单模态基线对比实验", "压测 FastMCP Streamable HTTP 超时阈值"],
            actual_minutes=90,
            category="meeting",
        )
        recall_tid = f"eval-v3a-recall-{uuid.uuid4().hex[:6]}"
        recall_res = await graph.ainvoke(
            {
                "request_id": recall_tid,
                "thread_id": recall_tid,
                "user_text": "上次组会导师关于消融实验提了什么遗留问题？",
                "content_hash": compute_content_hash("上次组会导师关于消融实验提了什么遗留问题？"),
                "reference_now_iso": now.isoformat(),
                "executed_nodes": [],
                "mcp_calls": [],
            },
            config={"configurable": {"thread_id": recall_tid}},
        )
        recalled_items = recall_res.get("recalled_reflections") or []
        recall_mcp_calls = recall_res.get("mcp_calls") or []
        knowledge_recall_hit = bool(
            recalled_items and recalled_items[0].get("event_id") == first_meeting_event_id
        )
        knowledge_mcp_transport = (
            str(recall_mcp_calls[0].get("transport")) if recall_mcp_calls else str(save_trace["transport"])
        )
        print(
            f"\n[V3a 专项] pgvector 复盘召回 Top-1 命中={knowledge_recall_hit} | transport={knowledge_mcp_transport} | mcp_calls={len(recall_mcp_calls)}"
        )

    async with AsyncSessionLocal() as session:
        all_events = await EventRepository(session).list_events(limit=100)
    ics_valarm_count = build_ics_feed(all_events).count("TRIGGER:-PT10M")

    summary = {
        "stage": "V3a-fastmcp-arq-voice-pgvector",
        "evaluated_at": now.isoformat(timespec="seconds"),
        "total_cases": total_cases,
        "relative_time_error_rate": round(time_error_count / max(1, time_check_total), 4),
        "relative_time_errors": f"{time_error_count}/{time_check_total}",
        "invalid_format_rate": round(format_invalid_count / total_cases, 4),
        "invalid_formats": f"{format_invalid_count}/{total_cases}",
        "past_event_false_positive": f"{past_false_positive}/{past_total}",
        "duplicate_creation_rate": round(dup_created_count / max(1, dup_total), 4),
        "duplicate_creations": f"{dup_created_count}/{dup_total}",
        "duplicate_blocked": f"{dup_blocked_count}/{dup_total}",
        "noise_pruned": noise_pruned_count,
        "query_routed": query_routed_count,
        "weekly_plan_cards_generated": weekly_plan_cards,
        "ics_events_with_10m_alarm": ics_valarm_count,
        "knowledge_recall_top1_hit": knowledge_recall_hit,
        "knowledge_mcp_transport": knowledge_mcp_transport,
        "avg_self_correction_retries": round(total_retries / total_cases, 2),
        "avg_tokens_per_turn": round(total_tokens_sum / total_cases, 1),
    }

    report_path = Path(__file__).resolve().parent / "v3a_eval_report.json"
    report_path.write_text(
        json.dumps({"summary": summary, "details": details}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print("\n================ V3a 评测汇总 ================")
    for k, v in summary.items():
        print(f"  {k}: {v}")
    print(f"详细报告已保存至: {report_path}")

    await close_checkpointer()
    await close_redis()
    await dispose_engine()


if __name__ == "__main__":
    asyncio.run(main())