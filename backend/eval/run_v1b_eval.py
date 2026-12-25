from __future__ import annotations

import asyncio
import json
import sys
import uuid
from datetime import datetime, timedelta
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.core.calendar_anchor import get_now  # noqa: E402
from app.core.database import AsyncSessionLocal, dispose_engine  # noqa: E402
from app.core.hashing import compute_content_hash  # noqa: E402
from app.graph.agent_graph import agent_graph  # noqa: E402
from app.repositories.event_repo import EventRepository  # noqa: E402


def compute_expected_date(item: dict, now: datetime) -> str | None:
    if "relative_day_offset" in item:
        return (now + timedelta(days=item["relative_day_offset"])).strftime("%Y-%m-%d")
    if "week_offset" in item and "weekday" in item:
        current_monday = now - timedelta(days=now.weekday())
        target_day = current_monday + timedelta(weeks=item["week_offset"], days=item["weekday"])
        return target_day.strftime("%Y-%m-%d")
    return None


async def main() -> None:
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
    total_retries = 0
    total_tokens_sum = 0
    details = []

    print(
        f"开始运行 V1b（防重 + 账本 + Trace）评测（共 {total_cases} 条，基准时间：{now.isoformat(timespec='seconds')}）...\n"
    )

    for item in dataset:
        content_hash = compute_content_hash(item["text"])
        result = await agent_graph.ainvoke(
            {
                "request_id": f"eval-v1b-{item['id']}-{uuid.uuid4().hex[:6]}",
                "user_text": item["text"],
                "content_hash": content_hash,
                "reference_now_iso": now.isoformat(),
                "max_retries": 3,
                "executed_nodes": [],
            }
        )

        dedup_hit = bool(result.get("dedup_hit"))
        is_valid = True if dedup_hit else bool(result.get("is_valid"))
        intent = result.get("validated_intent") or {}
        saved = result.get("saved_event")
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

        if dedup_hit:
            status_flag = "DEDUP_BLOCKED(0 tok)"
        elif not is_valid:
            status_flag = "SCHEMA_FAIL"
        elif item.get("category") == "past_time" and saved is not None:
            status_flag = "PAST_FALSE_CREATE"
        elif time_wrong:
            status_flag = f"TIME_ERR(期望 {expected_date}, 实际 {actual_start})"
        else:
            status_flag = f"OK({intent.get('action', 'none')})"

        print(
            f"[{item['id']:02d}/{total_cases}] {status_flag:<24} | retry={retries} | tokens={tokens:<4} | {item['text'][:24]}"
        )

        details.append(
            {
                "id": item["id"],
                "category": item["category"],
                "text": item["text"],
                "content_hash": content_hash[:12],
                "dedup_hit": dedup_hit,
                "expected_date": expected_date,
                "action": "dedup_hit" if dedup_hit else intent.get("action"),
                "actual_start_time": actual_start,
                "is_valid": is_valid,
                "retry_count": retries,
                "validation_error_history": result.get("validation_error_history") or [],
                "time_wrong": time_wrong,
                "is_duplicate": item.get("is_duplicate", False),
                "saved_event_id": saved["id"] if saved else None,
                "total_tokens": tokens,
                "trace_id": result.get("trace_id"),
            }
        )

    summary = {
        "stage": "V1b-dedup-ledger-trace",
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
        "avg_self_correction_retries": round(total_retries / total_cases, 2),
        "avg_tokens_per_turn": round(total_tokens_sum / total_cases, 1),
    }

    report_path = Path(__file__).resolve().parent / "v1b_eval_report.json"
    report_path.write_text(
        json.dumps({"summary": summary, "details": details}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print("\n================ V1b 评测汇总 ================")
    for k, v in summary.items():
        print(f"  {k}: {v}")
    print(f"详细报告已保存至: {report_path}")

    await dispose_engine()


if __name__ == "__main__":
    asyncio.run(main())