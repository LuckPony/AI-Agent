from __future__ import annotations

import json
import uuid
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command

from app.graph import agent_graph as graph_mod
from app.main import app
from app.models.event import Event
from app.services.analytics_service import (
    _render_deterministic_weekly_report,
    compute_duration_calibration,
    evaluate_day_capacity_overload,
)

CST = timezone(timedelta(hours=8))


def _make_fake_event(
    *,
    title: str,
    authority_level: str = "medium",
    estimated_minutes: int = 60,
    actual_minutes: int | None = None,
    status: str = "done",
    start_time: datetime | None = None,
) -> Event:
    return Event(
        id=uuid.uuid4(),
        title=title,
        authority_level=authority_level,
        estimated_minutes=estimated_minutes,
        actual_minutes=actual_minutes,
        status=status,
        start_time=start_time,
    )


def test_capacity_overload_triggers_ab_proposal_and_protects_high_authority() -> None:
    week_start = date(2026, 12, 27)  # 周日
    thursday = date(2026, 12, 31)  # 周四
    week_events = [
        {
            "id": str(uuid.uuid4()),
            "title": "导师一对一答辩评审",
            "start_time": "2026-12-31T09:00:00+08:00",
            "status": "pending",
            "authority_level": "high",
            "is_hard_ddl": True,
            "estimated_minutes": 300,
        },
        {
            "id": str(uuid.uuid4()),
            "title": "整理报销单",
            "start_time": "2026-12-31T14:30:00+08:00",
            "status": "pending",
            "authority_level": "low",
            "is_hard_ddl": False,
            "estimated_minutes": 90,
        },
        {
            "id": str(uuid.uuid4()),
            "title": "文献泛读",
            "start_time": "2026-12-31T16:30:00+08:00",
            "status": "pending",
            "authority_level": "low",
            "is_hard_ddl": False,
            "estimated_minutes": 90,
        },
    ]

    proposal = evaluate_day_capacity_overload(
        target_date=thursday,
        incoming_title="突发线上安全复核",
        incoming_minutes=150,
        incoming_authority="high",
        week_events=week_events,
        week_start=week_start,
        daily_capacity_minutes=480,
    )

    assert proposal is not None
    assert proposal.overload_minutes == 150
    assert proposal.overtime_hours == 2.5
    assert proposal.load_ratio > 1.0
    deferred_titles = [item.title for item in proposal.plan_a_defer_items]
    assert "整理报销单" in deferred_titles
    assert "文献泛读" in deferred_titles
    assert "导师一对一答辩评审" not in deferred_titles
    assert all(item.suggested_date == "2027-01-02" for item in proposal.plan_a_defer_items)


def test_capacity_under_limit_returns_none() -> None:
    week_start = date(2026, 12, 27)
    tuesday = date(2026, 12, 29)
    proposal = evaluate_day_capacity_overload(
        target_date=tuesday,
        incoming_title="常规讨论",
        incoming_minutes=60,
        incoming_authority="medium",
        week_events=[
            {
                "id": str(uuid.uuid4()),
                "title": "写实验脚本",
                "start_time": "2026-12-29T10:00:00+08:00",
                "status": "pending",
                "authority_level": "medium",
                "is_hard_ddl": False,
                "estimated_minutes": 180,
            }
        ],
        week_start=week_start,
        daily_capacity_minutes=480,
    )
    assert proposal is None


def test_duration_calibration_underestimate_and_overestimate() -> None:
    empty_report = compute_duration_calibration([])
    assert empty_report.sample_count == 0
    assert empty_report.suggested_multiplier == 1.0

    under_events = [
        _make_fake_event(
            title="消融实验调参", authority_level="high", estimated_minutes=60, actual_minutes=90
        ),
        _make_fake_event(
            title="代码联调", authority_level="medium", estimated_minutes=60, actual_minutes=84
        ),
    ]
    under_report = compute_duration_calibration(under_events)
    assert under_report.sample_count == 2
    assert under_report.suggested_multiplier > 1.3
    assert "低估" in under_report.pacing_advice

    over_events = [
        _make_fake_event(
            title="资料整理", authority_level="low", estimated_minutes=120, actual_minutes=60
        ),
    ]
    over_report = compute_duration_calibration(over_events)
    assert over_report.suggested_multiplier < 0.8
    assert "高于预期" in over_report.pacing_advice


def test_analytics_and_report_routing_precision_adversarial() -> None:
    assert graph_mod._is_analytics_or_report("分析一下本周负载和工时偏差") is True
    assert graph_mod._is_analytics_or_report("帮我生成本周周报草稿") is True
    assert graph_mod._is_analytics_or_report("看看预估和实际工时对比") is True
    assert graph_mod._is_analytics_or_report("周报草稿。") is True

    # 对抗用例：含“周报/计划/复盘/GPU”，但属于未来排期建单，绝不能误杀！
    assert graph_mod._is_analytics_or_report("下周五下午5点前提交实习周报") is False
    assert graph_mod._is_analytics_or_report("明天下午3点整理下周计划和实验复盘") is False
    assert graph_mod._is_query_schedule("明天下午3点整理下周计划和实验复盘") is False
    assert graph_mod._is_device_probe("后天上午10点检查电脑GPU显存并重启训练") is False
    assert graph_mod._is_knowledge_recall("下周一晚上8点复盘今天模拟面试的遗留问题") is False


@pytest.mark.asyncio
async def test_graph_capacity_overload_interrupt_plan_a_and_draft(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = datetime(2026, 12, 28, 9, 0, tzinfo=CST)
    target_start = datetime(2026, 12, 31, 18, 0, tzinfo=CST)

    fake_llm_json = json.dumps(
        {
            "action": "create",
            "title": "突发安全架构复核",
            "start_time": target_start.isoformat(),
            "end_time": (target_start + timedelta(hours=2)).isoformat(),
            "location": "二楼会议室",
            "notes": None,
            "authority_level": "high",
            "is_hard_ddl": False,
            "estimated_minutes": 120,
            "depends_on_titles": [],
            "reason": "",
        },
        ensure_ascii=False,
    )

    async def fake_lookup(_: str):
        return None

    async def fake_llm(_messages, fast: bool = False):
        _ = fast
        return SimpleNamespace(
            content=fake_llm_json,
            usage_metadata={"input_tokens": 100, "output_tokens": 50, "total_tokens": 150},
        )

    async def fake_overlaps(_s, _e, exclude_event_id=None):
        _ = exclude_event_id
        return []

    async def fake_capacity(**_kwargs):
        return {
            "target_date": "2026-12-31",
            "weekday_label": "周四",
            "capacity_minutes": 480,
            "existing_minutes": 480,
            "incoming_minutes": 120,
            "projected_minutes": 600,
            "overload_minutes": 120,
            "load_ratio": 1.25,
            "plan_a_summary": "方案 A：顺延《整理报销单》至周六",
            "plan_a_defer_items": [
                {
                    "event_id": str(uuid.uuid4()),
                    "title": "整理报销单",
                    "authority_level": "low",
                    "estimated_minutes": 120,
                    "original_start_time": "2026-12-31T15:00:00+08:00",
                    "suggested_date": "2027-01-02",
                    "suggested_start_time": "2027-01-02T10:00:00+08:00",
                    "suggested_end_time": "2027-01-02T12:00:00+08:00",
                }
            ],
            "plan_b_summary": "方案 B：保留全部任务，加班 2.0 小时",
            "overtime_hours": 2.0,
        }

    async def fake_persist(state):
        decision = (state.get("approval_decision") or {}).get("decision")
        assert decision == "capacity_plan_a"
        created = {
            "id": str(uuid.uuid4()),
            "title": "突发安全架构复核",
            "start_time": target_start.isoformat(),
            "end_time": (target_start + timedelta(hours=2)).isoformat(),
            "authority_level": "high",
            "version": 1,
        }
        cascaded = [{"id": str(uuid.uuid4()), "title": "整理报销单"}]
        return created, "create", cascaded

    async def fake_draft(**_kwargs):
        return "您好，因周四突发安全架构复核，报销单整理顺延至周六，谢谢理解！"

    async def fake_trace(*_args, **_kwargs):
        return "trace-v4-a"

    monkeypatch.setattr(graph_mod, "_lookup_content_hash", fake_lookup)
    monkeypatch.setattr(graph_mod, "_invoke_llm", fake_llm)
    monkeypatch.setattr(graph_mod, "_find_overlapping_events", fake_overlaps)
    monkeypatch.setattr(graph_mod, "_evaluate_capacity_for_event", fake_capacity)
    monkeypatch.setattr(graph_mod, "_execute_persist", fake_persist)
    monkeypatch.setattr(graph_mod, "generate_communication_draft", fake_draft)
    monkeypatch.setattr(graph_mod, "_record_trace", fake_trace)

    graph = graph_mod.build_agent_graph(checkpointer=MemorySaver())
    cfg = {"configurable": {"thread_id": f"test-cap-a-{uuid.uuid4().hex[:6]}"}}

    first = await graph.ainvoke(
        {
            "request_id": "req-cap-a",
            "thread_id": cfg["configurable"]["thread_id"],
            "user_text": "周四晚上6点到8点增加突发安全架构复核",
            "content_hash": "hash-cap-a",
            "reference_now_iso": now.isoformat(),
            "executed_nodes": [],
            "mcp_calls": [],
        },
        config=cfg,
    )
    assert "__interrupt__" in first
    int_payload = first["__interrupt__"][0].value
    assert int_payload["approval_type"] == "capacity_overload"

    resumed = await graph.ainvoke(Command(resume={"decision": "capacity_plan_a"}), config=cfg)
    assert resumed["final_action"] == "create"
    assert "方案 A" in resumed["reply_text"]
    assert resumed["communication_draft"] is not None
    assert "周六" in resumed["communication_draft"]["draft_text"]


@pytest.mark.asyncio
async def test_graph_capacity_overload_interrupt_plan_b_overtime(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = datetime(2026, 12, 28, 9, 0, tzinfo=CST)
    target_start = datetime(2026, 12, 31, 18, 0, tzinfo=CST)

    fake_llm_json = json.dumps(
        {
            "action": "create",
            "title": "突发实验代码抢修",
            "start_time": target_start.isoformat(),
            "end_time": (target_start + timedelta(hours=2)).isoformat(),
            "location": None,
            "notes": None,
            "authority_level": "high",
            "is_hard_ddl": False,
            "estimated_minutes": 120,
            "depends_on_titles": [],
            "reason": "",
        },
        ensure_ascii=False,
    )

    async def fake_lookup(_: str):
        return None

    async def fake_llm(_messages, fast: bool = False):
        _ = fast
        return SimpleNamespace(
            content=fake_llm_json,
            usage_metadata={"input_tokens": 90, "output_tokens": 45, "total_tokens": 135},
        )

    async def fake_overlaps(_s, _e, exclude_event_id=None):
        _ = exclude_event_id
        return []

    async def fake_capacity(**_kwargs):
        return {
            "target_date": "2026-12-31",
            "weekday_label": "周四",
            "capacity_minutes": 480,
            "existing_minutes": 480,
            "incoming_minutes": 120,
            "projected_minutes": 600,
            "overload_minutes": 120,
            "load_ratio": 1.25,
            "plan_a_summary": "方案 A",
            "plan_a_defer_items": [],
            "plan_b_summary": "方案 B：加班 2.0 小时",
            "overtime_hours": 2.0,
        }

    async def fake_persist(state):
        assert (state.get("approval_decision") or {}).get("decision") == "capacity_plan_b"
        created = {
            "id": str(uuid.uuid4()),
            "title": "突发实验代码抢修",
            "start_time": target_start.isoformat(),
            "end_time": (target_start + timedelta(hours=2)).isoformat(),
            "authority_level": "high",
            "version": 1,
        }
        return created, "create", []

    async def fake_trace(*_args, **_kwargs):
        return "trace-v4-b"

    monkeypatch.setattr(graph_mod, "_lookup_content_hash", fake_lookup)
    monkeypatch.setattr(graph_mod, "_invoke_llm", fake_llm)
    monkeypatch.setattr(graph_mod, "_find_overlapping_events", fake_overlaps)
    monkeypatch.setattr(graph_mod, "_evaluate_capacity_for_event", fake_capacity)
    monkeypatch.setattr(graph_mod, "_execute_persist", fake_persist)
    monkeypatch.setattr(graph_mod, "_record_trace", fake_trace)

    graph = graph_mod.build_agent_graph(checkpointer=MemorySaver())
    cfg = {"configurable": {"thread_id": f"test-cap-b-{uuid.uuid4().hex[:6]}"}}

    first = await graph.ainvoke(
        {
            "request_id": "req-cap-b",
            "thread_id": cfg["configurable"]["thread_id"],
            "user_text": "周四晚上6点抢修实验代码",
            "content_hash": "hash-cap-b",
            "reference_now_iso": now.isoformat(),
            "executed_nodes": [],
            "mcp_calls": [],
        },
        config=cfg,
    )
    assert "__interrupt__" in first
    resumed = await graph.ainvoke(Command(resume={"decision": "capacity_plan_b"}), config=cfg)
    assert resumed["final_action"] == "create"
    assert "加班 2.0 小时" in resumed["reply_text"]


def test_deterministic_weekly_report_structure() -> None:
    completed = [
        _make_fake_event(
            title="完成渗透测试MCP集成",
            authority_level="high",
            estimated_minutes=90,
            actual_minutes=110,
            status="done",
        )
    ]
    blocked = [_make_fake_event(title="等待服务器GPU解锁", status="blocked")]
    next_week = [
        _make_fake_event(
            title="中期答辩汇报",
            authority_level="high",
            status="pending",
            start_time=datetime(2027, 1, 4, 10, 0, tzinfo=CST),
        )
    ]
    calibration = compute_duration_calibration(completed)
    md = _render_deterministic_weekly_report(
        week_start=date(2026, 12, 27),
        week_end=date(2027, 1, 2),
        completed=completed,
        in_progress=[],
        blocked=blocked,
        next_week_events=next_week,
        evidence_items=[{"source": "local_git", "title": "feat: add v4 capacity engine"}],
        calibration=calibration,
        overloaded_days=[],
    )
    assert "## 一、本周产出" in md
    assert "## 二、进行中与风险" in md
    assert "## 三、下周计划" in md
    assert "## 四、工时校准与节奏建议" in md
    assert "完成渗透测试MCP集成" in md
    assert "feat: add v4 capacity engine" in md


@pytest.mark.asyncio
async def test_analytics_api_endpoints_require_auth() -> None:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        r1 = await client.get("/api/analytics/weekly")
        r2 = await client.post("/api/analytics/weekly-report")
    assert r1.status_code == 401
    assert r2.status_code == 401