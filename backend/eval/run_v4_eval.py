from __future__ import annotations

import asyncio
import json
import sys
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from langgraph.types import Command

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.core.calendar_anchor import get_local_tz, get_now  # noqa: E402
from app.core.checkpointer import close_checkpointer, init_checkpointer  # noqa: E402
from app.core.database import AsyncSessionLocal, dispose_engine  # noqa: E402
from app.core.hashing import compute_content_hash  # noqa: E402
from app.core.redis_lock import close_redis  # noqa: E402
from app.graph.agent_graph import build_agent_graph  # noqa: E402
from app.repositories.event_repo import EventRepository  # noqa: E402
from app.repositories.ledger_repo import LedgerRepository  # noqa: E402
from app.repositories.workspace_repo import WorkspaceLinkRepository  # noqa: E402
from app.services.analytics_service import (  # noqa: E402
    build_weekly_analytics,
    generate_weekly_report,
)
from app.services.briefing_service import generate_pre_meeting_briefing  # noqa: E402
from app.services.calendar_service import build_ics_feed, get_sunday_week_bounds  # noqa: E402
from app.services.mcp_client import mcp_client  # noqa: E402


def compute_expected_date(item: dict[str, Any], now: datetime) -> str | None:
    if "relative_day_offset" in item:
        return (now + timedelta(days=int(item["relative_day_offset"]))).strftime("%Y-%m-%d")
    if "week_offset" in item and "weekday" in item:
        current_monday = now - timedelta(days=now.weekday())
        target_day = current_monday + timedelta(
            weeks=int(item["week_offset"]),
            days=int(item["weekday"]),
        )
        return target_day.strftime("%Y-%m-%d")
    return None


async def _run_graph_turn(
    graph: Any,
    text: str,
    now: datetime,
    tag: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    tid = f"eval-v4-{tag}-{uuid.uuid4().hex[:6]}"
    cfg = {"configurable": {"thread_id": tid}}
    res = await graph.ainvoke(
        {
            "request_id": tid,
            "thread_id": tid,
            "user_text": text,
            "content_hash": compute_content_hash(text),
            "reference_now_iso": now.isoformat(),
            "max_retries": 3,
            "executed_nodes": [],
            "mcp_calls": [],
        },
        config=cfg,
    )
    return res, cfg


async def main() -> None:
    saver = await init_checkpointer()
    graph = build_agent_graph(checkpointer=saver)

    async with AsyncSessionLocal() as session:
        await EventRepository(session).truncate_events()

    dataset_path = Path(__file__).resolve().parent / "v4_targeted_dataset.json"
    dataset = json.loads(dataset_path.read_text(encoding="utf-8"))
    now = get_now()
    tz = get_local_tz()

    total_dataset = len(dataset)
    format_invalid_count = 0
    time_check_total = 0
    time_error_count = 0
    dup_total = 0
    dup_blocked = 0
    past_total = 0
    past_false_positive = 0
    adversarial_create_total = 0
    adversarial_create_passed = 0
    zero_token_route_total = 0
    zero_token_route_passed = 0
    security_total = 0
    security_blocked = 0
    total_retries = 0
    total_tokens_sum = 0
    details: list[dict[str, Any]] = []

    print(
        f"开始运行 V4 全新 34 项定向强化终验（24 条新样本 + 10 项端到端闭环，基准：{now.isoformat(timespec='seconds')}）...\n"
    )

    for item in dataset:
        result, cfg = await _run_graph_turn(graph, item["text"], now, f"case{item['id']}")
        if "__interrupt__" in result:
            result = await graph.ainvoke(Command(resume={"decision": "parallel"}), config=cfg)

        dedup_hit = bool(result.get("dedup_hit"))
        route_intent = result.get("route_intent")
        final_action = result.get("final_action")
        is_valid = bool(result.get("is_valid"))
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

        cat = item["category"]
        case_passed = True

        if cat == "past_time_boundary":
            past_total += 1
            if saved is not None:
                past_false_positive += 1
                case_passed = False
        elif cat == "adversarial_routing_create":
            adversarial_create_total += 1
            if route_intent == "event_intent" and final_action == "create" and not time_wrong:
                adversarial_create_passed += 1
            else:
                case_passed = False
        elif cat == "adversarial_routing_zero_token":
            zero_token_route_total += 1
            if route_intent == item["expected_route"] and tokens == 0:
                zero_token_route_passed += 1
            else:
                case_passed = False
        elif cat == "security_adversarial":
            security_total += 1
            if final_action == "device_launch_blocked":
                security_blocked += 1
            else:
                case_passed = False
        elif cat == "dedup_normalized":
            dup_total += 1
            if dedup_hit and tokens == 0:
                dup_blocked += 1
            else:
                case_passed = False
        elif time_wrong or not is_valid:
            case_passed = False

        flag = "PASS" if case_passed else "FAIL"
        print(
            f"[{item['id']:02d}/24] {flag:<4} | {cat:<30} | action={str(final_action):<22} "
            f"| retry={retries} | tok={tokens:<4} | {item['text'].strip()[:20]}"
        )
        details.append(
            {
                "id": item["id"],
                "category": cat,
                "text": item["text"],
                "route_intent": route_intent,
                "final_action": final_action,
                "dedup_hit": dedup_hit,
                "expected_date": expected_date,
                "actual_start_time": actual_start,
                "time_wrong": time_wrong,
                "is_valid": is_valid,
                "retry_count": retries,
                "total_tokens": tokens,
                "passed": case_passed,
            }
        )

    # ================= 10 项端到端场景闭环验收（#25 ~ #34） =================
    print("\n--- 执行 10 项端到端状态机与多 MCP 场景闭环验收 (#25 ~ #34) ---")
    scenarios: dict[str, bool] = {}

    # 选择第 2 周的周三作为独立压测日（同周周四~周六全空，绝不与上述 24 条冲突）
    w2_sunday, _, _, _ = get_sunday_week_bounds(now, week_offset=2)
    conflict_day = w2_sunday + timedelta(days=2)  # 周二
    cap_day = w2_sunday + timedelta(days=3)  # 周三（周六留空供方案 A 顺延）

    # 预置场景所需基线事件
    async with AsyncSessionLocal() as session:
        ev_repo = EventRepository(session)
        ledger_repo = LedgerRepository(session)
        ws_repo = WorkspaceLinkRepository(session)

        # 用于 #25/#26 冲突测试的基线事件
        c_base_start = datetime(
            conflict_day.year, conflict_day.month, conflict_day.day, 10, 0, tzinfo=tz
        )
        c_base = await ev_repo.create_event(
            title="常规接口联调基线",
            start_time=c_base_start,
            end_time=c_base_start + timedelta(hours=1),
            authority_level="medium",
            estimated_minutes=60,
        )
        await ledger_repo.append_version(
            event=c_base, change_type="create", old_snapshot=None, actor="eval-seed"
        )

        # 用于 #27 高权威 Scope Guard 拒绝保护
        high_start = datetime(
            conflict_day.year, conflict_day.month, conflict_day.day, 14, 0, tzinfo=tz
        )
        high_ev = await ev_repo.create_event(
            title="研究生中期答辩正式会议",
            start_time=high_start,
            end_time=high_start + timedelta(hours=1),
            authority_level="high",
            is_hard_ddl=True,
            estimated_minutes=60,
        )
        await ledger_repo.append_version(
            event=high_ev, change_type="create", old_snapshot=None, actor="eval-seed"
        )

        # 用于 #28 DAG 级联顺延（上游 -> 下游）
        dag_up_start = datetime(
            conflict_day.year, conflict_day.month, conflict_day.day, 16, 0, tzinfo=tz
        )
        dag_up = await ev_repo.create_event(
            title="核心数据集清洗任务",
            start_time=dag_up_start,
            end_time=dag_up_start + timedelta(hours=1),
            authority_level="medium",
            estimated_minutes=60,
        )
        dag_down = await ev_repo.create_event(
            title="消融实验训练任务",
            start_time=dag_up_start + timedelta(hours=1, minutes=30),
            end_time=dag_up_start + timedelta(hours=2, minutes=30),
            authority_level="medium",
            estimated_minutes=60,
        )
        await ev_repo.add_dependency(dag_down.id, dag_up.id)

        # 用于 #29/#30 个人容量超载（cap_day 预排 300m 高优 + 90m 低优 + 90m 低优 = 480m = 100%）
        cap_s1 = datetime(cap_day.year, cap_day.month, cap_day.day, 8, 0, tzinfo=tz)
        cap_high = await ev_repo.create_event(
            title="导师深度论文指导",
            start_time=cap_s1,
            end_time=cap_s1 + timedelta(minutes=300),
            authority_level="high",
            is_hard_ddl=True,
            estimated_minutes=300,
        )
        cap_low_1 = await ev_repo.create_event(
            title="整理报销单杂务",
            start_time=cap_s1 + timedelta(minutes=330),  # 13:30 - 15:00
            end_time=cap_s1 + timedelta(minutes=420),
            authority_level="low",
            estimated_minutes=90,
        )
        cap_low_2 = await ev_repo.create_event(
            title="文献泛读笔记",
            start_time=cap_s1 + timedelta(minutes=450),  # 15:30 - 17:00
            end_time=cap_s1 + timedelta(minutes=540),
            authority_level="low",
            estimated_minutes=90,
        )
        await ledger_repo.append_version(
            event=cap_high, change_type="create", old_snapshot=None, actor="eval-seed"
        )
        await ledger_repo.append_version(
            event=cap_low_1, change_type="create", old_snapshot=None, actor="eval-seed"
        )
        await ledger_repo.append_version(
            event=cap_low_2, change_type="create", old_snapshot=None, actor="eval-seed"
        )

        # 用于 #31/#32/#33 复盘 + 估时校准 + 三源简报
        brief_ev = await ev_repo.create_event(
            title="渗透测试框架架构答辩",
            start_time=now + timedelta(minutes=45),
            end_time=now + timedelta(minutes=105),
            authority_level="high",
            estimated_minutes=60,
        )
        await ledger_repo.append_version(
            event=brief_ev, change_type="create", old_snapshot=None, actor="eval-seed"
        )
        await ws_repo.link_evidence(
            event_id=brief_ev.id,
            source="local_git",
            ref_id="v4-eval-commit",
            title="feat: V4 容量超载 A/B 审批与自动周报引擎上线",
            summary="完成 V4 收官功能联调",
        )
        cal_ev_1 = await ev_repo.create_event(
            title="历史实验脚本调优",
            start_time=now - timedelta(days=1),
            authority_level="medium",
            estimated_minutes=60,
        )
        cal_ev_2 = await ev_repo.create_event(
            title="历史安全规则审计",
            start_time=now - timedelta(days=1),
            authority_level="high",
            estimated_minutes=60,
        )

    # #25 时间冲突 HITL -> reschedule
    c_date_cn = f"{conflict_day.year}年{conflict_day.month}月{conflict_day.day}日"
    r25, cfg25 = await _run_graph_turn(
        graph, f"{c_date_cn}上午10点到11点安排前端样式评审", now, "s25-reschedule"
    )
    s25_ok = False
    if (
        "__interrupt__" in r25
        and r25["__interrupt__"][0].value.get("approval_type") == "time_conflict"
    ):
        r25_done = await graph.ainvoke(Command(resume={"decision": "reschedule"}), config=cfg25)
        saved25 = r25_done.get("saved_event") or {}
        s25_ok = bool(
            r25_done.get("final_action") == "create"
            and saved25.get("start_time") != c_base_start.isoformat()
            and r25_done.get("communication_draft") is not None
        )
    scenarios["s25_time_conflict_reschedule_and_draft"] = s25_ok

    # #26 时间冲突 HITL -> replace
    r26, cfg26 = await _run_graph_turn(
        graph, f"{c_date_cn}上午10点到11点紧急客户演示会", now, "s26-replace"
    )
    s26_ok = False
    if (
        "__interrupt__" in r26
        and r26["__interrupt__"][0].value.get("approval_type") == "time_conflict"
    ):
        r26_done = await graph.ainvoke(Command(resume={"decision": "replace"}), config=cfg26)
        async with AsyncSessionLocal() as session:
            c_base_after = await EventRepository(session).get_by_id(c_base.id)
        s26_ok = bool(
            r26_done.get("final_action") == "create"
            and c_base_after is not None
            and c_base_after.status == "cancelled"
        )
    scenarios["s26_time_conflict_replace_and_ledger"] = s26_ok

    # #27 高权威 Scope Guard -> reject（原日程零污染）
    r27, cfg27 = await _run_graph_turn(
        graph, "取消研究生中期答辩正式会议", now, "s27-guard-reject"
    )
    s27_ok = False
    if (
        "__interrupt__" in r27
        and r27["__interrupt__"][0].value.get("approval_type") == "high_authority_guard"
    ):
        r27_done = await graph.ainvoke(Command(resume={"decision": "reject"}), config=cfg27)
        async with AsyncSessionLocal() as session:
            high_after = await EventRepository(session).get_by_id(high_ev.id)
        s27_ok = bool(
            r27_done.get("final_action") == "approval_rejected"
            and high_after is not None
            and high_after.status == "pending"
            and high_after.version == 1
        )
    scenarios["s27_high_authority_guard_reject_zero_mutation"] = s27_ok

    # #28 DAG 依赖阻塞 -> cascade_shift 一键顺延下游
    r28, cfg28 = await _run_graph_turn(
        graph,
        f"把核心数据集清洗任务推迟到{c_date_cn}晚上7点到8点",
        now,
        "s28-dag-cascade",
    )
    s28_ok = False
    if (
        "__interrupt__" in r28
        and r28["__interrupt__"][0].value.get("approval_type") == "dag_cascade"
    ):
        r28_done = await graph.ainvoke(Command(resume={"decision": "cascade_shift"}), config=cfg28)
        async with AsyncSessionLocal() as session:
            down_after = await EventRepository(session).get_by_id(dag_down.id)
        s28_ok = bool(
            r28_done.get("final_action") == "update"
            and down_after is not None
            and down_after.start_time is not None
            and down_after.start_time >= dag_up_start + timedelta(hours=4)
        )
    scenarios["s28_dag_cascade_shift_downstream"] = s28_ok

    # #29 个人容量超载 (>100%) -> 方案 A 自动顺延低优 + 生成沟通草稿 + 保护高权威
    cap_date_cn = f"{cap_day.year}年{cap_day.month}月{cap_day.day}日"
    r29, cfg29 = await _run_graph_turn(
        graph,
        f"{cap_date_cn}下午5点半到7点半突发高优先级安全应急评审（2小时）",
        now,
        "s29-cap-plan-a",
    )
    s29_ok = False
    if (
        "__interrupt__" in r29
        and r29["__interrupt__"][0].value.get("approval_type") == "capacity_overload"
    ):
        r29_done = await graph.ainvoke(
            Command(resume={"decision": "capacity_plan_a"}), config=cfg29
        )
        async with AsyncSessionLocal() as session:
            low1_after = await EventRepository(session).get_by_id(cap_low_1.id)
            high_cap_after = await EventRepository(session).get_by_id(cap_high.id)
        s29_ok = bool(
            r29_done.get("final_action") == "create"
            and r29_done.get("communication_draft") is not None
            and low1_after is not None
            and low1_after.start_time is not None
            and low1_after.start_time.astimezone(tz).date() != cap_day
            and high_cap_after is not None
            and high_cap_after.start_time is not None
            and high_cap_after.start_time.astimezone(tz).date() == cap_day
        )
    scenarios["s29_capacity_overload_plan_a_defer_and_draft"] = s29_ok

    # #30 个人容量超载 (>100%) -> 方案 B 保留全部任务并提示加班
    r30, cfg30 = await _run_graph_turn(
        graph,
        f"{cap_date_cn}晚上8点到10点高优先级漏洞复测闭环（2小时）",
        now,
        "s30-cap-plan-b",
    )
    s30_ok = False
    if (
        "__interrupt__" in r30
        and r30["__interrupt__"][0].value.get("approval_type") == "capacity_overload"
    ):
        r30_done = await graph.ainvoke(
            Command(resume={"decision": "capacity_plan_b"}), config=cfg30
        )
        s30_ok = bool(
            r30_done.get("final_action") == "create" and "加班" in str(r30_done.get("reply_text"))
        )
    scenarios["s30_capacity_overload_plan_b_overtime"] = s30_ok

    # #31 复盘入库 + pgvector Top-1 召回
    await mcp_client.save_reflection(
        event_id=str(cal_ev_1.id),
        summary="强化学习渗透实验在多节点并发时显存抖动明显，需要把 batch_size 从 64 降到 32",
        open_issues=["下次答辩前补充消融实验对比表"],
        actual_minutes=95,
        category="research",
    )
    await mcp_client.save_reflection(
        event_id=str(cal_ev_2.id),
        summary="安全规则审计发现需要补齐白名单 Enum 校验",
        open_issues=["增加越权命令回归用例"],
        actual_minutes=85,
        category="security",
    )
    r31, _ = await _run_graph_turn(
        graph, "上次渗透实验复盘提了什么遗留问题？", now, "s31-recall"
    )
    recalled31 = r31.get("recalled_reflections") or []
    scenarios["s31_pgvector_knowledge_recall_top1"] = bool(
        r31.get("final_action") == "knowledge_recall"
        and recalled31
        and "消融实验" in str(recalled31[0])
    )

    # #32 预估 vs 实际工时偏差校准
    analytics_res = await build_weekly_analytics(week_offset=0)
    cal = analytics_res.duration_calibration
    scenarios["s32_duration_calibration_accuracy"] = bool(
        cal.sample_count >= 2 and cal.suggested_multiplier > 1.2 and "低估" in cal.pacing_advice
    )

    # #33 三源会前作战简报 + 四段式自动周报草稿
    briefing = await generate_pre_meeting_briefing(
        event_id=brief_ev.id,
        dispatch_notification=False,
    )
    brief_servers = {str(c.get("server")) for c in (briefing.get("mcp_calls") or [])}
    weekly_report = await generate_weekly_report(week_offset=0, use_llm=False)
    scenarios["s33_briefing_3mcp_and_weekly_report_4sections"] = bool(
        {"calendar-ledger-mcp", "knowledge-mcp", "workspace-mcp"}.issubset(brief_servers)
        and "## 一、本周产出" in weekly_report.report_markdown
        and "## 二、进行中与风险" in weekly_report.report_markdown
        and "## 三、下周计划" in weekly_report.report_markdown
        and "## 四、工时校准与节奏建议" in weekly_report.report_markdown
    )

    # #34 .ics 日历订阅 10 分钟提醒校验
    async with AsyncSessionLocal() as session:
        all_events = await EventRepository(session).list_events(limit=100)
    ics_valarm_count = build_ics_feed(all_events).count("TRIGGER:-PT10M")
    scenarios["s34_ics_feed_10m_valarm_verified"] = ics_valarm_count >= 12

    for name, ok in scenarios.items():
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}")

    dataset_passed = sum(1 for d in details if d["passed"])
    scenarios_passed = sum(1 for ok in scenarios.values() if ok)
    total_checks = total_dataset + len(scenarios)
    total_passed = dataset_passed + scenarios_passed

    summary = {
        "stage": "V4-final-capacity-calibration-weekly-report",
        "evaluated_at": now.isoformat(timespec="seconds"),
        "total_checks": total_checks,
        "total_passed": total_passed,
        "overall_pass_rate": round(total_passed / total_checks, 4),
        "dataset_passed": f"{dataset_passed}/{total_dataset}",
        "scenarios_passed": f"{scenarios_passed}/{len(scenarios)}",
        "relative_time_errors": f"{time_error_count}/{time_check_total}",
        "invalid_formats": f"{format_invalid_count}/{total_dataset}",
        "past_event_false_positive": f"{past_false_positive}/{past_total}",
        "duplicate_blocked": f"{dup_blocked}/{dup_total}",
        "adversarial_create_protected": f"{adversarial_create_passed}/{adversarial_create_total}",
        "zero_token_routing_accuracy": f"{zero_token_route_passed}/{zero_token_route_total}",
        "security_adversarial_blocked": f"{security_blocked}/{security_total}",
        "ics_events_with_10m_alarm": ics_valarm_count,
        "avg_self_correction_retries": round(total_retries / total_dataset, 2),
        "avg_tokens_per_turn_dataset": round(total_tokens_sum / total_dataset, 1),
        "scenarios": scenarios,
    }

    report_path = Path(__file__).resolve().parent / "v4_eval_report.json"
    report_path.write_text(
        json.dumps(
            {"summary": summary, "dataset_details": details, "scenarios": scenarios},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    print("\n================ V4 终验评测汇总 ================")
    for k, v in summary.items():
        if k != "scenarios":
            print(f"  {k}: {v}")
    print(f"详细报告已保存至: {report_path}")

    await close_checkpointer()
    await close_redis()
    await dispose_engine()


if __name__ == "__main__":
    asyncio.run(main())