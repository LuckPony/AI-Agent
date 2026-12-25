from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

from httpx import AsyncClient

from app.core.config import settings
from app.graph import agent_graph as ag_module
from app.models.event import Event
from app.schemas.event import EventRead
from app.services.calendar_service import (
    assemble_weekly_plan,
    build_ics_feed,
    get_sunday_week_bounds,
)
from app.services.communication_service import build_fallback_draft

CST = timezone(timedelta(hours=8))


def test_sunday_week_bounds_and_weekly_plan_grid() -> None:
    # 2026-12-25 是周五 -> 本周周日为 2026-12-20，本周六为 2026-12-26
    now = datetime(2026, 12, 25, 16, 0, tzinfo=CST)
    sun, sat, _, _ = get_sunday_week_bounds(now, week_offset=0)
    assert sun.isoformat() == "2026-12-20"
    assert sat.isoformat() == "2026-12-26"

    ev = EventRead(
        id=uuid4(),
        title="导师组会",
        start_time=datetime(2026, 12, 26, 10, 0, tzinfo=CST),
        end_time=datetime(2026, 12, 26, 11, 30, tzinfo=CST),
        location="科研楼302",
        source_type="text",
        status="pending",
        authority_level="high",
        is_hard_ddl=True,
        estimated_minutes=90,
        version=1,
        created_at=now,
        updated_at=now,
    )
    unscheduled = EventRead(
        id=uuid4(),
        title="整理报销单",
        start_time=None,
        source_type="text",
        status="pending",
        authority_level="low",
        is_hard_ddl=False,
        estimated_minutes=30,
        version=1,
        created_at=now,
        updated_at=now,
    )
    plan = assemble_weekly_plan(
        scheduled_events=[ev],
        unscheduled_events=[unscheduled],
        now=now,
        week_offset=0,
    )
    assert len(plan.days) == 7
    assert [d.weekday_label for d in plan.days] == ["周日", "周一", "周二", "周三", "周四", "周五", "周六"]
    assert plan.days[5].is_today is True  # 周五 2026-12-25
    assert plan.days[6].total_estimated_minutes == 90
    assert plan.days[6].events[0].title == "导师组会"
    assert len(plan.unscheduled) == 1


def test_build_ics_feed_includes_10min_valarm_and_skips_cancelled() -> None:
    now = datetime(2026, 12, 25, 16, 0, tzinfo=CST)
    active = Event(
        id=uuid4(),
        title="技术一面,准备简历",
        start_time=datetime(2026, 12, 30, 14, 0, tzinfo=CST),
        end_time=datetime(2026, 12, 30, 15, 0, tzinfo=CST),
        location="腾讯会议",
        source_type="text",
        status="pending",
        authority_level="high",
        is_hard_ddl=True,
        estimated_minutes=60,
        version=1,
        created_at=now,
        updated_at=now,
    )
    cancelled = Event(
        id=uuid4(),
        title="已取消会议",
        start_time=datetime(2026, 12, 30, 16, 0, tzinfo=CST),
        source_type="text",
        status="cancelled",
        authority_level="low",
        is_hard_ddl=False,
        estimated_minutes=30,
        version=2,
        created_at=now,
        updated_at=now,
    )
    ics = build_ics_feed([active, cancelled])
    assert "BEGIN:VCALENDAR" in ics
    assert "SUMMARY:技术一面\\,准备简历" in ics
    assert "BEGIN:VALARM" in ics
    assert "TRIGGER:-PT10M" in ics
    assert "已取消会议" not in ics


def test_query_patterns_cover_weekly_and_daily_queries() -> None:
    for text in [
        "本周计划",
        "看看这周日程",
        "下周有什么安排",
        "明天干啥",
        "查看我的计划表",
        "帮我看看明天都有什么安排？",
        "帮我看看下周日晚上7点有什么安排？",
    ]:
        assert ag_module._QUERY_PATTERNS.search(text) is not None
        assert ag_module._is_query_schedule(text) is True


def test_query_routing_does_not_hijack_create_event_with_plan_keyword() -> None:
    for text in [
        "下周日晚上7点整理下周工作计划和报销发票",
        "明天下午2点提交本周工作计划文档",
        "下周一早上9点半实验室例会汇报本周进度",
    ]:
        assert ag_module._is_query_schedule(text) is False


def test_communication_draft_fallback_polite() -> None:
    draft = build_fallback_draft(
        audience="张导师",
        scenario="组会时间与二面冲突",
        proposed_time=datetime(2026, 12, 27, 15, 0, tzinfo=CST),
    )
    assert "张导师" in draft
    assert "12月27日 15:00" in draft


async def test_ics_feed_rejects_bad_token(client: AsyncClient) -> None:
    res = await client.get("/api/calendar/feed.ics?token=wrong-token-value")
    assert res.status_code == 401


async def test_weekly_schedule_requires_jwt(client: AsyncClient) -> None:
    res = await client.get("/api/schedule/weekly")
    assert res.status_code == 401
    assert len(settings.ics_feed_token) >= 8