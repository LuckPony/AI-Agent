from __future__ import annotations

import asyncio
import json
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.core.database import AsyncSessionLocal, dispose_engine  # noqa: E402
from app.graph.baseline_graph import baseline_graph  # noqa: E402
from app.repositories.event_repo import EventRepository  # noqa: E402

ISO_DATETIME_RE = re.compile(r"^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(:\d{2})?$")


def compute_expected_date(item: dict, now: datetime) -> str | None:
    if "relative_day_offset" in item:
        return (now + timedelta(days=item["relative_day_offset"])).strftime("%Y-%m-%d")
    if "week_offset" in item and "weekday" in item:
        current_monday = now - timedelta(days=now.weekday())
        target_day = current_monday + timedelta(weeks=item["week_offset"], days=item["weekday"])
        return target_day.strftime("%Y-%m-%d")
    return None


async def main() -> None:
    # 运行前请确保已执行过: uv run alembic upgrade head
    async with AsyncSessionLocal() as session:
        repo = EventRepository(session)
        await repo.truncate_events()

    dataset_path = Path(__file__).resolve().parent / "baseline_dataset_30.json"
    dataset = json.loads(dataset_path.read_text(encoding="utf-8"))
    now = datetime.now()

    total_cases = len(dataset)
    format_invalid_count = 0
    time_check_total = 0
    time_error_count = 0
    dup_total = 0
    dup_created_count = 0
    total_tokens_sum = 0
    details = []

    print(
        f"开始运行 V0 工程基线评测（SQLAlchemy Async + PG，共 {total_cases} 条，基准日期：{now.strftime('%Y-%m-%d %A')}）...\n"
    )

    for item in dataset:
        result = await baseline_graph.ainvoke(
            {
                "user_text": item["text"],
                "executed_nodes": [],
            }
        )

        parsed = result.get("parsed_event")
        parse_error = result.get("parse_error")
        saved = result.get("saved_event")
        tokens = int(result.get("total_tokens") or 0)
        total_tokens_sum += tokens

        is_format_invalid = False
        if parse_error or not isinstance(parsed, dict):
            is_format_invalid = True
        elif parsed.get("is_event"):
            start_time = parsed.get("start_time")
            if not parsed.get("title"):
                is_format_invalid = True
            elif start_time is not None and not ISO_DATETIME_RE.match(str(start_time).strip()):
                is_format_invalid = True
        if is_format_invalid:
            format_invalid_count += 1

        expected_date = compute_expected_date(item, now)
        actual_start = (parsed or {}).get("start_time") if isinstance(parsed, dict) else None
        time_wrong = None
        if expected_date is not None:
            time_check_total += 1
            actual_date = str(actual_start or "")[:10]
            time_wrong = actual_date != expected_date
            if time_wrong:
                time_error_count += 1

        if item.get("is_duplicate"):
            dup_total += 1
            if saved is not None:
                dup_created_count += 1

        status_flag = "OK"
        if is_format_invalid:
            status_flag = "FORMAT_ERR"
        elif time_wrong:
            status_flag = f"TIME_ERR(期望 {expected_date}, 实际 {actual_start})"
        elif item.get("is_duplicate") and saved is not None:
            status_flag = "DUP_CREATED"

        print(
            f"[{item['id']:02d}/{total_cases}] {status_flag:<36} | tokens={tokens:<4} | {item['text'][:28]}"
        )

        details.append(
            {
                "id": item["id"],
                "category": item["category"],
                "text": item["text"],
                "expected_date": expected_date,
                "actual_start_time": actual_start,
                "parse_error": parse_error,
                "is_format_invalid": is_format_invalid,
                "time_wrong": time_wrong,
                "is_duplicate": item.get("is_duplicate", False),
                "saved_event_id": saved["id"] if saved else None,
                "total_tokens": tokens,
            }
        )

    summary = {
        "stage": "V0-baseline",
        "database": "postgresql+asyncpg+sqlalchemy+alembic",
        "evaluated_at": now.isoformat(timespec="seconds"),
        "total_cases": total_cases,
        "relative_time_error_rate": round(time_error_count / max(1, time_check_total), 4),
        "relative_time_errors": f"{time_error_count}/{time_check_total}",
        "invalid_format_rate": round(format_invalid_count / total_cases, 4),
        "invalid_formats": f"{format_invalid_count}/{total_cases}",
        "duplicate_creation_rate": round(dup_created_count / max(1, dup_total), 4),
        "duplicate_creations": f"{dup_created_count}/{dup_total}",
        "avg_tokens_per_turn": round(total_tokens_sum / total_cases, 1),
    }

    report_path = Path(__file__).resolve().parent / "v0_baseline_report.json"
    report_path.write_text(
        json.dumps({"summary": summary, "details": details}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print("\n================ V0 基线评测汇总 ================")
    for k, v in summary.items():
        print(f"  {k}: {v}")
    print(f"详细报告已保存至: {report_path}")

    await dispose_engine()


if __name__ == "__main__":
    asyncio.run(main())