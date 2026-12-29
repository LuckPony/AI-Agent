from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from pydantic import SecretStr
from sqlalchemy import select

from app.core.calendar_anchor import get_local_tz, get_now
from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.core.logging import get_logger
from app.models.event import Event
from app.models.knowledge import EventReflection
from app.repositories.event_repo import EventRepository
from app.repositories.user_repo import UserRepository
from app.repositories.workspace_repo import WorkspaceLinkRepository
from app.schemas.analytics import (
    CapacityDeferCandidate,
    CapacityTradeoffProposal,
    CategoryBreakdownItem,
    DayCapacitySummary,
    DurationCalibrationItem,
    DurationCalibrationReport,
    RadarDimension,
    SmartInsightItem,
    SmartWellbeingSummary,
    TimeSlotDistribution,
    WeeklyAnalyticsResponse,
    WeeklyReportResponse,
)
from app.services.calendar_service import get_sunday_week_bounds
from app.services.github_query_service import has_user_github_binding
from app.services.mcp_client import mcp_client

logger = get_logger(__name__)

WEEKDAY_CN = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
AUTHORITY_RANK = {"low": 0, "medium": 1, "high": 2}
ACTIVE_STATUSES = {"pending", "in_progress", "blocked"}

_POSITIVE_MOOD_WORDS = (
    "顺利",
    "搞定",
    "完成",
    "开心",
    "突破",
    "收获",
    "满意",
    "轻松",
    "清晰",
    "高效",
    "棒",
    "成功",
    "通过",
)
_STRESS_MOOD_WORDS = (
    "累",
    "疲惫",
    "焦虑",
    "压力",
    "卡壳",
    "阻塞",
    "延期",
    "加班",
    "崩溃",
    "报错",
    "失败",
    "难",
    "烦",
    "oom",
    "bug",
    "超时",
)


def _clamp_score(val: float, low: int = 0, high: int = 100) -> int:
    return max(low, min(high, int(round(val))))


def _text_mood_delta(texts: list[str]) -> int:
    """基于复盘感悟与备注文本的轻量情感倾向微调（-18 ~ +15）。"""
    if not texts:
        return 0
    combined = " ".join(texts).lower()
    pos = sum(1 for kw in _POSITIVE_MOOD_WORDS if kw in combined)
    neg = sum(1 for kw in _STRESS_MOOD_WORDS if kw in combined)
    return max(-18, min(15, pos * 5 - neg * 6))


def _mood_label_from_scores(mood_score: int, stress_score: int, event_count: int) -> str:
    if event_count == 0:
        return "轻松惬意"
    if stress_score >= 78:
        return "压力较大"
    if mood_score >= 82:
        return "干劲满满"
    if mood_score >= 66:
        return "节奏平稳"
    return "略感疲惫"

WEEKLY_REPORT_SYSTEM_PROMPT = """你是用户的懂事助手。
请基于下方已经确定性统计好的真实周报数据，润色生成一份结构清晰、可直接发给导师或组长的 Markdown 周报草稿。
严格约束：
1. 必须保留四个固定二级标题：
   - ## 一、本周产出
   - ## 二、进行中与风险
   - ## 三、下周计划
   - ## 四、工时校准与节奏建议
2. 严禁编造未在原始数据中出现的事件、Commit 或文档；
3. 语言简洁务实、数据准确。"""


def _parse_iso_dt(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    text = str(value).strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def _event_local_date(ev: dict[str, Any]) -> date | None:
    dt = _parse_iso_dt(ev.get("start_time"))
    if dt is None:
        return None
    tz = get_local_tz()
    local_dt = dt.astimezone(tz) if dt.tzinfo else dt.replace(tzinfo=tz)
    return local_dt.date()


def _serialize_event_for_capacity(ev: Event) -> dict[str, Any]:
    return {
        "id": str(ev.id),
        "title": ev.title,
        "start_time": ev.start_time.isoformat() if ev.start_time else None,
        "end_time": ev.end_time.isoformat() if ev.end_time else None,
        "status": ev.status,
        "authority_level": ev.authority_level,
        "is_hard_ddl": ev.is_hard_ddl,
        "estimated_minutes": int(ev.estimated_minutes or 60),
    }


def _pick_destination_date(
    *,
    target_date: date,
    duration_minutes: int,
    week_days: list[date],
    day_loads: dict[date, int],
    daily_capacity_minutes: int,
) -> date:
    """优先顺延至周六（若周六容量足够），其次选择 target_date 之后最空闲的一天。"""
    later_days = [d for d in week_days if d > target_date]
    saturday = next((d for d in later_days if d.weekday() == 5), None)
    if saturday is not None and day_loads.get(saturday, 0) + duration_minutes <= (
        daily_capacity_minutes
    ):
        return saturday

    candidates = later_days if later_days else [target_date + timedelta(days=1)]
    fitting = [d for d in candidates if day_loads.get(d, 0) + duration_minutes <= daily_capacity_minutes]
    pool = fitting if fitting else candidates
    return min(pool, key=lambda d: (day_loads.get(d, 0), d))


def evaluate_day_capacity_overload(
    *,
    target_date: date,
    incoming_title: str,
    incoming_minutes: int,
    incoming_authority: str,
    week_events: list[dict[str, Any]],
    week_start: date,
    daily_capacity_minutes: int = 480,
) -> CapacityTradeoffProposal | None:
    """确定性个人带宽容量超载评估：超过 100% 时产出可执行的方案 A / 方案 B 取舍建议。"""
    tz = get_local_tz()
    week_days = [week_start + timedelta(days=i) for i in range(7)]
    day_loads: dict[date, int] = {d: 0 for d in week_days}
    target_active_events: list[dict[str, Any]] = []

    for ev in week_events:
        if str(ev.get("status") or "pending") not in ACTIVE_STATUSES:
            continue
        ev_date = _event_local_date(ev)
        if ev_date is None:
            continue
        est = int(ev.get("estimated_minutes") or 60)
        day_loads[ev_date] = day_loads.get(ev_date, 0) + est
        if ev_date == target_date:
            target_active_events.append(ev)

    existing_minutes = day_loads.get(target_date, 0)
    projected_minutes = existing_minutes + max(0, incoming_minutes)
    if projected_minutes <= daily_capacity_minutes:
        return None

    overload_minutes = projected_minutes - daily_capacity_minutes
    overtime_hours = round(overload_minutes / 60.0, 1)
    load_ratio = round(projected_minutes / max(1, daily_capacity_minutes), 2)
    weekday_label = WEEKDAY_CN[target_date.weekday()]

    # 筛选可顺延候选：绝不自动顺延高权威任务或硬 DDL；若新任务为高优，可动用 low -> medium
    incoming_rank = AUTHORITY_RANK.get(incoming_authority, 1)
    deferrable = [
        ev
        for ev in target_active_events
        if not bool(ev.get("is_hard_ddl"))
        and AUTHORITY_RANK.get(str(ev.get("authority_level") or "medium"), 1) < 2
        and (
            AUTHORITY_RANK.get(str(ev.get("authority_level") or "medium"), 1) == 0
            or incoming_rank >= 1
            or incoming_minutes == 0
        )
    ]
    deferrable.sort(
        key=lambda ev: (
            AUTHORITY_RANK.get(str(ev.get("authority_level") or "medium"), 1),
            -int(ev.get("estimated_minutes") or 60),
        )
    )

    simulated_loads = dict(day_loads)
    simulated_loads[target_date] = projected_minutes
    defer_items: list[CapacityDeferCandidate] = []
    freed_minutes = 0
    next_slot_hour: dict[date, int] = {}

    for ev in deferrable:
        if freed_minutes >= overload_minutes:
            break
        est = int(ev.get("estimated_minutes") or 60)
        dest_date = _pick_destination_date(
            target_date=target_date,
            duration_minutes=est,
            week_days=week_days,
            day_loads=simulated_loads,
            daily_capacity_minutes=daily_capacity_minutes,
        )
        start_hour = next_slot_hour.get(dest_date, 10)
        if start_hour >= 20:
            start_hour = 10
        suggested_start = datetime(
            dest_date.year, dest_date.month, dest_date.day, start_hour, 0, tzinfo=tz
        )
        suggested_end = suggested_start + timedelta(minutes=est)
        next_slot_hour[dest_date] = min(21, start_hour + max(1, (est + 59) // 60))

        defer_items.append(
            CapacityDeferCandidate(
                event_id=str(ev["id"]),
                title=str(ev["title"]),
                authority_level=str(ev.get("authority_level") or "medium"),
                estimated_minutes=est,
                original_start_time=str(ev.get("start_time")) if ev.get("start_time") else None,
                suggested_date=dest_date.isoformat(),
                suggested_start_time=suggested_start.isoformat(),
                suggested_end_time=suggested_end.isoformat(),
            )
        )
        freed_minutes += est
        simulated_loads[target_date] = max(0, simulated_loads[target_date] - est)
        simulated_loads[dest_date] = simulated_loads.get(dest_date, 0) + est

    if defer_items:
        titles_str = "、".join(f"《{item.title}》" for item in defer_items)
        dest_labels = list(
            dict.fromkeys(
                WEEKDAY_CN[date.fromisoformat(item.suggested_date).weekday()]
                for item in defer_items
            )
        )
        dest_text = "/".join(dest_labels)
        plan_a_summary = (
            f"方案 A：将低/常规优先级任务 {titles_str} 顺延至{dest_text}"
            f"（共释放 {freed_minutes} 分钟），保障核心安排且不加班。"
        )
    else:
        plan_a_summary = (
            "方案 A：当日现有任务均为高权威或硬 DDL，暂无可安全顺延的低优事项；"
            "建议将新任务改期至其他空闲时段。"
        )

    incoming_hint = f"并排入「{incoming_title}」" if incoming_minutes > 0 else ""
    plan_b_summary = (
        f"方案 B：保留{weekday_label}全部任务{incoming_hint}，"
        f"但当日需加班约 {overtime_hours} 小时（预计总负载 {round(projected_minutes / 60.0, 1)}h）。"
    )

    return CapacityTradeoffProposal(
        target_date=target_date.isoformat(),
        weekday_label=weekday_label,
        capacity_minutes=daily_capacity_minutes,
        existing_minutes=existing_minutes,
        incoming_minutes=incoming_minutes,
        projected_minutes=projected_minutes,
        overload_minutes=overload_minutes,
        load_ratio=load_ratio,
        plan_a_summary=plan_a_summary,
        plan_a_defer_items=defer_items,
        plan_b_summary=plan_b_summary,
        overtime_hours=overtime_hours,
    )


def compute_duration_calibration(events: list[Event]) -> DurationCalibrationReport:
    """对比预估工时 vs 复盘实际耗时，输出个性化排期校准系数与节奏建议。"""
    sampled = [
        ev for ev in events if ev.actual_minutes is not None and int(ev.actual_minutes) > 0
    ]
    if not sampled:
        return DurationCalibrationReport(
            sample_count=0,
            avg_estimated_minutes=0.0,
            avg_actual_minutes=0.0,
            avg_bias_ratio=0.0,
            suggested_multiplier=1.0,
            pacing_advice=(
                "暂无已记录实际耗时的复盘样本。"
                "在承诺账本中完成事项并填写「实际耗时」后，系统将自动学习你的真实节奏。"
            ),
            by_authority={},
            samples=[],
        )

    items: list[DurationCalibrationItem] = []
    est_sum = 0
    act_sum = 0
    authority_buckets: dict[str, list[tuple[int, int]]] = {}

    for ev in sampled:
        est = max(1, int(ev.estimated_minutes or 60))
        act = int(ev.actual_minutes or est)
        delta = act - est
        bias = round(delta / est, 3)
        est_sum += est
        act_sum += act
        authority_buckets.setdefault(ev.authority_level, []).append((est, act))
        items.append(
            DurationCalibrationItem(
                event_id=str(ev.id),
                title=ev.title,
                authority_level=ev.authority_level,
                estimated_minutes=est,
                actual_minutes=act,
                delta_minutes=delta,
                bias_ratio=bias,
            )
        )

    count = len(sampled)
    avg_est = round(est_sum / count, 1)
    avg_act = round(act_sum / count, 1)
    avg_bias = round((avg_act - avg_est) / max(1.0, avg_est), 3)
    raw_mult = avg_act / max(1.0, avg_est)
    suggested_mult = round(max(0.6, min(2.0, raw_mult)), 2)

    by_authority: dict[str, dict[str, float | int]] = {}
    for auth, pairs in authority_buckets.items():
        n = len(pairs)
        a_est = round(sum(p[0] for p in pairs) / n, 1)
        a_act = round(sum(p[1] for p in pairs) / n, 1)
        by_authority[auth] = {
            "count": n,
            "avg_estimated_minutes": a_est,
            "avg_actual_minutes": a_act,
            "suggested_multiplier": round(max(0.6, min(2.0, a_act / max(1.0, a_est))), 2),
        }

    pct = round(abs(avg_bias) * 100)
    if avg_bias > 0.15:
        advice = (
            f"基于 {count} 条复盘样本，你平均低估了约 {pct}% 的耗时"
            f"（预估均值 {avg_est}m vs 实际均值 {avg_act}m）。"
            f"建议后续新任务排期预留系数 ×{suggested_mult}，降低连环拖延风险。"
        )
    elif avg_bias < -0.15:
        advice = (
            f"基于 {count} 条复盘样本，你的实际完成效率高于预期约 {pct}%"
            f"（预估均值 {avg_est}m vs 实际均值 {avg_act}m）。"
            f"可适度按 ×{suggested_mult} 紧凑排期，腾出更多深度学习带宽。"
        )
    else:
        advice = (
            f"基于 {count} 条复盘样本，你的工时预估较为准确（偏差 {round(avg_bias * 100, 1)}%），"
            f"可维持当前节奏（校准系数 ×{suggested_mult}）。"
        )

    items.sort(key=lambda item: abs(item.delta_minutes), reverse=True)
    return DurationCalibrationReport(
        sample_count=count,
        avg_estimated_minutes=avg_est,
        avg_actual_minutes=avg_act,
        avg_bias_ratio=avg_bias,
        suggested_multiplier=suggested_mult,
        pacing_advice=advice,
        by_authority=by_authority,
        samples=items[:15],
    )


async def build_weekly_analytics(
    week_offset: int = 0,
    *,
    owner_username: str = "admin",
) -> WeeklyAnalyticsResponse:
    """汇总本周（周日~周六）每日个人带宽负载、超载 A/B 建议以及历史估时校准报告。"""
    now = get_now()
    tz = get_local_tz()
    today = now.astimezone(tz).date()
    week_start, week_end, start_dt, end_dt = get_sunday_week_bounds(now, week_offset)
    daily_cap = max(60, int(settings.daily_capacity_minutes))
    warn_ratio = float(settings.capacity_overload_warn_ratio)

    async with AsyncSessionLocal() as session:
        user = await UserRepository(session).get_by_username(owner_username)
        if user is not None:
            daily_cap = max(60, int(user.daily_capacity_minutes))
        repo = EventRepository(session)
        week_rows = await repo.list_events_in_range(
            start_dt, end_dt, owner_username=owner_username
        )
        all_rows = await repo.list_events(limit=200, owner_username=owner_username)

        # 按租户严格隔离查询本周日程关联的复盘感悟（用于真实情绪与节奏分析）
        week_event_ids = [ev.id for ev in week_rows]
        reflections_by_event: dict[str, list[EventReflection]] = {}
        if week_event_ids and hasattr(session, "scalars"):
            refl_stmt = (
                select(EventReflection)
                .join(Event, EventReflection.event_id == Event.id)
                .where(
                    Event.owner_username == owner_username,
                    EventReflection.event_id.in_(week_event_ids),
                )
            )
            for ref in (await session.scalars(refl_stmt)).all():
                reflections_by_event.setdefault(str(ref.event_id), []).append(ref)

    week_dicts = [_serialize_event_for_capacity(ev) for ev in week_rows]
    days: list[DayCapacitySummary] = []
    overloaded_count = 0

    for i in range(7):
        cur_date = week_start + timedelta(days=i)
        day_all_rows = [
            ev
            for ev in week_rows
            if ev.status != "cancelled"
            and ev.start_time is not None
            and (
                ev.start_time.astimezone(tz)
                if ev.start_time.tzinfo
                else ev.start_time.replace(tzinfo=tz)
            ).date()
            == cur_date
        ]
        day_active = [
            ev
            for ev in week_dicts
            if _event_local_date(ev) == cur_date
            and str(ev.get("status") or "pending") in ACTIVE_STATUSES
        ]
        day_done = [ev for ev in day_all_rows if ev.status == "done"]
        day_blocked = [ev for ev in day_all_rows if ev.status == "blocked"]
        day_high = [ev for ev in day_all_rows if ev.authority_level == "high" or ev.is_hard_ddl]
        late_night = [
            ev
            for ev in day_all_rows
            if ev.start_time is not None
            and (
                ev.start_time.astimezone(tz)
                if ev.start_time.tzinfo
                else ev.start_time.replace(tzinfo=tz)
            ).hour
            >= 21
        ]

        scheduled_mins = sum(int(ev.get("estimated_minutes") or 60) for ev in day_active)
        ratio = round(scheduled_mins / daily_cap, 2)
        proposal: CapacityTradeoffProposal | None = None
        if scheduled_mins > daily_cap:
            status = "overloaded"
            overloaded_count += 1
            proposal = evaluate_day_capacity_overload(
                target_date=cur_date,
                incoming_title="当日已排期任务",
                incoming_minutes=0,
                incoming_authority="high",
                week_events=week_dicts,
                week_start=week_start,
                daily_capacity_minutes=daily_cap,
            )
        elif ratio >= warn_ratio:
            status = "warning"
        else:
            status = "healthy"

        # 每日压力指数（0~100）：由当日排期负荷、重要/硬DDL数量、阻塞数、深夜任务共同决定
        day_total_mins = sum(int(ev.estimated_minutes or 60) for ev in day_all_rows)
        day_total_ratio = day_total_mins / max(1, daily_cap)
        raw_stress = (
            min(72.0, day_total_ratio * 62.0)
            + len(day_high) * 9.0
            + len(day_blocked) * 14.0
            + len(late_night) * 7.0
        )
        if not day_all_rows:
            stress_score = 12
        else:
            stress_score = _clamp_score(raw_stress, 15, 98)

        # 每日情绪/状态值（0~100）：由完成成就感 + 压力余量 + 复盘/备注情感倾向合成
        day_texts: list[str] = []
        open_issue_cnt = 0
        for ev in day_all_rows:
            ev_notes = getattr(ev, "notes", None)
            if ev_notes:
                day_texts.append(str(ev_notes))
            for ref in reflections_by_event.get(str(ev.id), []):
                if ref.summary:
                    day_texts.append(ref.summary)
                open_issue_cnt += len(ref.open_issues or [])

        if not day_all_rows:
            mood_score = 84
        else:
            done_ratio = len(day_done) / max(1, len(day_all_rows))
            raw_mood = (
                74.0
                + done_ratio * 18.0
                - max(0.0, stress_score - 55.0) * 0.55
                - len(day_blocked) * 10.0
                - min(10.0, open_issue_cnt * 2.5)
                + _text_mood_delta(day_texts)
            )
            mood_score = _clamp_score(raw_mood, 25, 98)

        mood_label = _mood_label_from_scores(mood_score, stress_score, len(day_all_rows))

        days.append(
            DayCapacitySummary(
                date=cur_date.isoformat(),
                weekday_label=WEEKDAY_CN[cur_date.weekday()],
                is_today=(cur_date == today),
                capacity_minutes=daily_cap,
                scheduled_minutes=scheduled_mins,
                load_ratio=ratio,
                status=status,
                event_count=len(day_active),
                completed_count=len(day_done),
                high_priority_count=len(day_high),
                stress_score=stress_score,
                mood_score=mood_score,
                mood_label=mood_label,
                overload_proposal=proposal,
            )
        )

    calibration = compute_duration_calibration(all_rows)
    wellbeing = _build_smart_wellbeing(
        week_rows=week_rows,
        days=days,
        calibration=calibration,
        overloaded_count=overloaded_count,
    )
    return WeeklyAnalyticsResponse(
        week_offset=week_offset,
        week_start=week_start.isoformat(),
        week_end=week_end.isoformat(),
        daily_capacity_minutes=daily_cap,
        overloaded_days_count=overloaded_count,
        days=days,
        duration_calibration=calibration,
        wellbeing=wellbeing,
    )


def _build_smart_wellbeing(
    *,
    week_rows: list[Event],
    days: list[DayCapacitySummary],
    calibration: DurationCalibrationReport,
    overloaded_count: int,
) -> SmartWellbeingSummary:
    """把日程负荷、完成进度、时段分布、估时手感与复盘情感合成通俗易懂的智能状态报告。"""
    tz = get_local_tz()
    valid_events = [ev for ev in week_rows if ev.status != "cancelled"]
    total_events = len(valid_events)
    completed_events = [ev for ev in valid_events if ev.status == "done"]
    blocked_events = [ev for ev in valid_events if ev.status == "blocked"]
    completion_rate = round(len(completed_events) / total_events, 2) if total_events > 0 else 0.0

    active_days = [d for d in days if (d.event_count + d.completed_count) > 0]
    if active_days:
        avg_stress = sum(d.stress_score for d in active_days) / len(active_days)
        peak_stress = max(d.stress_score for d in active_days)
        overall_stress = _clamp_score(avg_stress * 0.65 + peak_stress * 0.35, 10, 98)
        overall_mood = _clamp_score(
            sum(d.mood_score for d in active_days) / len(active_days), 30, 98
        )
    else:
        overall_stress = 16
        overall_mood = 86

    if overall_stress >= 78:
        stress_level = "高压"
    elif overall_stress >= 58:
        stress_level = "偏忙"
    elif overall_stress >= 32:
        stress_level = "适中"
    else:
        stress_level = "轻松"

    if overall_mood >= 82 and overall_stress < 68:
        mood_weather, mood_emoji = "心情晴朗", "☀️"
    elif overall_mood >= 68 and overall_stress < 78:
        mood_weather, mood_emoji = "节奏平稳", "🌤️"
    elif overall_stress >= 78 or overall_mood < 52:
        mood_weather, mood_emoji = "记得歇一歇", "🌧️"
    else:
        mood_weather, mood_emoji = "略微紧绷", "⛅"

    # 1. 时段精力分布（清晨 / 上午 / 下午 / 晚上）
    slot_defs = [
        ("early", "清晨 6-9点"),
        ("morning", "上午 9-12点"),
        ("afternoon", "下午 12-18点"),
        ("evening", "晚上 18-24点"),
    ]
    slot_counts = {k: 0 for k, _ in slot_defs}
    slot_mins = {k: 0 for k, _ in slot_defs}
    for ev in valid_events:
        if ev.start_time is None:
            continue
        local_dt = (
            ev.start_time.astimezone(tz)
            if ev.start_time.tzinfo
            else ev.start_time.replace(tzinfo=tz)
        )
        hr = local_dt.hour
        key = (
            "early"
            if hr < 9
            else "morning"
            if hr < 12
            else "afternoon"
            if hr < 18
            else "evening"
        )
        slot_counts[key] += 1
        slot_mins[key] += int(ev.estimated_minutes or 60)

    total_slot_mins = max(1, sum(slot_mins.values()))
    time_slots = [
        TimeSlotDistribution(
            key=k,
            label=lbl,
            count=slot_counts[k],
            minutes=slot_mins[k],
            ratio=round(slot_mins[k] / total_slot_mins, 2) if sum(slot_mins.values()) > 0 else 0.0,
        )
        for k, lbl in slot_defs
    ]
    top_slot = max(time_slots, key=lambda s: (s.minutes, s.count))
    peak_time_slot = (
        top_slot.label.split(" ")[0] if top_slot.count > 0 else "自由安排"
    )

    # 2. 任务构成（重要攻坚 / 日常推进 / 轻松杂事）
    cat_specs = [
        ("high", "重要攻坚", "#F43F5E"),
        ("medium", "日常推进", "#3B82F6"),
        ("low", "轻松杂事", "#10B981"),
    ]
    category_breakdown: list[CategoryBreakdownItem] = []
    for key, label, color in cat_specs:
        matched = [ev for ev in valid_events if (ev.authority_level or "medium") == key]
        category_breakdown.append(
            CategoryBreakdownItem(
                key=key,
                label=label,
                count=len(matched),
                minutes=sum(int(ev.estimated_minutes or 60) for ev in matched),
                color=color,
            )
        )

    # 3. 五维状态雷达（完成度 / 轻松度 / 准时感 / 专注度 / 好心情）
    completion_dim = _clamp_score(completion_rate * 100 if total_events > 0 else 78, 20, 100)
    ease_dim = _clamp_score(105 - overall_stress, 20, 100)
    punctual_dim = (
        _clamp_score(100 - abs(calibration.avg_bias_ratio) * 110, 35, 98)
        if calibration.sample_count > 0
        else 80
    )
    high_ratio = (
        category_breakdown[0].count / total_events if total_events > 0 else 0.3
    )
    focus_dim = _clamp_score(68 + min(26, high_ratio * 45) - len(blocked_events) * 10, 30, 98)
    mood_dim = overall_mood

    radar = [
        RadarDimension(
            label="完成度",
            score=completion_dim,
            hint=f"本周已完成 {len(completed_events)}/{total_events} 项"
            if total_events > 0
            else "本周还没排满，随时可开新任务",
        ),
        RadarDimension(
            label="轻松度",
            score=ease_dim,
            hint=f"当前压力{stress_level}（{overall_stress}分）",
        ),
        RadarDimension(
            label="时间手感",
            score=punctual_dim,
            hint="估时挺准的"
            if abs(calibration.avg_bias_ratio) <= 0.15
            else "留一点缓冲时间会更从容",
        ),
        RadarDimension(
            label="专注度",
            score=focus_dim,
            hint=f"高光时段在{peak_time_slot}",
        ),
        RadarDimension(
            label="好心情",
            score=mood_dim,
            hint=mood_weather,
        ),
    ]

    wellness_score = _clamp_score(
        completion_dim * 0.22
        + ease_dim * 0.25
        + punctual_dim * 0.15
        + focus_dim * 0.15
        + mood_dim * 0.23,
        35,
        99,
    )

    # 4. 通俗亲民的一句话总结 + 3~4 条贴心生活化洞察
    busiest_day = max(days, key=lambda d: d.stress_score) if days else None
    if total_events == 0:
        headline = "这周暂时空空的，趁着轻松可以慢慢规划几件真正想做的事。"
    elif overloaded_count > 0 and busiest_day:
        headline = (
            f"这周{busiest_day.weekday_label}稍微有点赶，把不急的小事往后挪一挪会舒服很多。"
        )
    elif completion_rate >= 0.7:
        headline = f"这周推进得真漂亮！已完成 {len(completed_events)} 件事，整体节奏很稳。"
    else:
        headline = f"整体压力{stress_level}、{mood_weather}，把重点事放在{peak_time_slot}做最高效。"

    insights: list[SmartInsightItem] = []
    if overloaded_count > 0 and busiest_day:
        insights.append(
            SmartInsightItem(
                tone="warning",
                title=f"{busiest_day.weekday_label}压力峰值提醒",
                detail=f"{busiest_day.weekday_label}排期压力达到 {busiest_day.stress_score} 分，建议把不太紧急的事顺延到空闲那天，给自己留点喘息空间。",
            )
        )
    else:
        insights.append(
            SmartInsightItem(
                tone="positive",
                title="节奏松紧刚刚好",
                detail=f"这周没有爆满的日子，综合压力 {overall_stress} 分（{stress_level}），保持这个步调很棒。",
            )
        )

    if top_slot.count > 0:
        insights.append(
            SmartInsightItem(
                tone="info",
                title=f"{peak_time_slot}是你的黄金专注时段",
                detail=f"本周约 {round(top_slot.ratio * 100)}% 的安排集中在{peak_time_slot}，需要深度动脑的硬骨头优先放在这个时间段。",
            )
        )

    if calibration.sample_count > 0:
        diff_pct = round(abs(calibration.avg_bias_ratio) * 100)
        if calibration.avg_bias_ratio > 0.15:
            insights.append(
                SmartInsightItem(
                    tone="info",
                    title="给时间多留一点弹性",
                    detail=f"平时实际完成会比预想多花大约 {diff_pct}% 的时间，以后排日程多留 15~20 分钟缓冲就不容易赶场啦。",
                )
            )
        elif calibration.avg_bias_ratio < -0.15:
            insights.append(
                SmartInsightItem(
                    tone="positive",
                    title="执行力比你想象的更强",
                    detail=f"你实际做完比预估快了约 {diff_pct}%，可以更放心地把腾出的时间用来休息或冲刺重点目标。",
                )
            )
        else:
            insights.append(
                SmartInsightItem(
                    tone="positive",
                    title="时间预估手感很准",
                    detail="你对每件事需要多久拿捏得很到位，计划和实际基本吻合。",
                )
            )
    else:
        insights.append(
            SmartInsightItem(
                tone="info",
                title="记录一次实际用时解锁时间手感",
                detail="每完成一件事随手点一下「复盘」记下实际花了多久，我就能越来越懂你的真实节奏。",
            )
        )

    if blocked_events:
        insights.append(
            SmartInsightItem(
                tone="warning",
                title=f"有 {len(blocked_events)} 件事目前卡住了",
                detail=f"比如「{blocked_events[0].title}」，趁早拆小一步或者找人对齐，解开后心情会瞬间轻松不少。",
            )
        )

    return SmartWellbeingSummary(
        wellness_score=wellness_score,
        overall_stress_score=overall_stress,
        stress_level=stress_level,
        overall_mood_score=overall_mood,
        mood_weather=mood_weather,
        mood_emoji=mood_emoji,
        completion_rate=completion_rate,
        completed_count=len(completed_events),
        total_week_events=total_events,
        blocked_count=len(blocked_events),
        peak_time_slot=peak_time_slot,
        headline_summary=headline,
        time_slots=time_slots,
        radar=radar,
        category_breakdown=category_breakdown,
        smart_insights=insights[:4],
    )


def _render_deterministic_weekly_report(
    *,
    week_start: date,
    week_end: date,
    completed: list[Event],
    in_progress: list[Event],
    blocked: list[Event],
    next_week_events: list[Event],
    evidence_items: list[dict[str, str]],
    calibration: DurationCalibrationReport,
    overloaded_days: list[DayCapacitySummary],
) -> str:
    lines: list[str] = [
        f"# 个人周报草稿（{week_start.isoformat()} ~ {week_end.isoformat()}）",
        "",
        "## 一、本周产出",
    ]
    if completed:
        for ev in completed:
            dur = (
                f"（预估 {ev.estimated_minutes}m / 实际 {ev.actual_minutes}m）"
                if ev.actual_minutes is not None
                else f"（预估 {ev.estimated_minutes}m）"
            )
            lines.append(f"- ✅ **{ev.title}** {dur}")
    else:
        lines.append("- 本周暂无已核销完成的承诺记录。")

    if evidence_items:
        lines.append("")
        lines.append("**关联代码 Commit 与文档改动：**")
        for item in evidence_items[:10]:
            lines.append(f"- `[{item['source']}]` {item['title']}")

    lines.extend(["", "## 二、进行中与风险"])
    if blocked:
        for ev in blocked:
            lines.append(f"- 🔴 **[阻塞]** {ev.title}")
    if overloaded_days:
        for d in overloaded_days:
            lines.append(
                f"- ⚠️ **[容量超载]** {d.date}（{d.weekday_label}）"
                f"负载 {round(d.load_ratio * 100)}%（{d.scheduled_minutes}m / {d.capacity_minutes}m）"
            )
    if in_progress:
        for ev in in_progress[:10]:
            when = ev.start_time.strftime("%m-%d %H:%M") if ev.start_time else "未排期"
            lines.append(f"- ⏳ `{when}` {ev.title}（{ev.authority_level}）")
    if not blocked and not overloaded_days and not in_progress:
        lines.append("- 当前无阻塞项与超载风险。")

    lines.extend(["", "## 三、下周计划"])
    if next_week_events:
        for ev in next_week_events[:12]:
            when = ev.start_time.strftime("%m-%d %H:%M") if ev.start_time else "待定"
            tag = " [高权威]" if ev.authority_level == "high" else ""
            lines.append(f"- `{when}` **{ev.title}**{tag}（预估 {ev.estimated_minutes}m）")
    else:
        lines.append("- 下周暂未排入具体日程。")

    lines.extend(
        [
            "",
            "## 四、工时校准与节奏建议",
            f"- {calibration.pacing_advice}",
        ]
    )
    return "\n".join(lines)


async def generate_weekly_report(
    *,
    week_offset: int = 0,
    use_llm: bool = True,
    owner_username: str = "admin",
) -> WeeklyReportResponse:
    """复用 Commitment Ledger + workspace-mcp Commit/文档证据 + 工时校准生成自动周报草稿。"""
    now = get_now()
    week_start, week_end, start_dt, end_dt = get_sunday_week_bounds(now, week_offset)
    _, _, next_start_dt, next_end_dt = get_sunday_week_bounds(now, week_offset + 1)

    async with AsyncSessionLocal() as session:
        event_repo = EventRepository(session)
        ws_repo = WorkspaceLinkRepository(session)
        this_week_events = await event_repo.list_events_in_range(
            start_dt, end_dt, owner_username=owner_username
        )
        next_week_events = await event_repo.list_events_in_range(
            next_start_dt, next_end_dt, owner_username=owner_username
        )
        all_events = await event_repo.list_events(limit=200, owner_username=owner_username)
        linked_rows = await ws_repo.list_recent(limit=20, owner_username=owner_username)

    completed = [e for e in this_week_events if e.status == "done"]
    blocked = [e for e in this_week_events if e.status == "blocked"]
    in_progress = [e for e in this_week_events if e.status in {"pending", "in_progress"}]

    evidence_items: list[dict[str, str]] = [
        {"source": row.source, "title": row.title} for row in linked_rows
    ]
    seen_titles = {item["title"] for item in evidence_items}
    mcp_calls: list[dict[str, Any]] = []

    is_admin = owner_username == settings.admin_username
    try:
        if await has_user_github_binding(owner_username):
            gh_data, gh_trace = await mcp_client.fetch_github_commits(
                since_days=7,
                max_items=15,
                owner_username=owner_username,
            )
            mcp_calls.append(gh_trace)
            for item in gh_data.get("items") or []:
                title = str(item.get("title") or "").strip()
                if title and title not in seen_titles:
                    seen_titles.add(title)
                    evidence_items.append({"source": "github", "title": title})
        elif is_admin:
            git_data, git_trace = await mcp_client.scan_local_git_commits(since_days=7, max_items=10)
            mcp_calls.append(git_trace)
            for item in git_data.get("items") or []:
                title = str(item.get("title") or "").strip()
                if title and title not in seen_titles:
                    seen_titles.add(title)
                    evidence_items.append({"source": "local_git", "title": title})
    except Exception as exc:
        logger.warning("weekly_report_git_scan_skipped", error=str(exc))

    if is_admin:
        try:
            doc_data, doc_trace = await mcp_client.scan_local_docs(since_days=7, max_items=8)
            mcp_calls.append(doc_trace)
            for item in doc_data.get("items") or []:
                title = str(item.get("title") or "").strip()
                if title and title not in seen_titles:
                    seen_titles.add(title)
                    evidence_items.append({"source": "local_file", "title": title})
        except Exception as exc:
            logger.warning("weekly_report_doc_scan_skipped", error=str(exc))

    analytics = await build_weekly_analytics(week_offset=week_offset, owner_username=owner_username)
    overloaded_days = [d for d in analytics.days if d.status == "overloaded"]
    calibration = compute_duration_calibration(all_events)

    markdown = _render_deterministic_weekly_report(
        week_start=week_start,
        week_end=week_end,
        completed=completed,
        in_progress=in_progress,
        blocked=blocked,
        next_week_events=next_week_events,
        evidence_items=evidence_items,
        calibration=calibration,
        overloaded_days=overloaded_days,
    )

    if use_llm and settings.llm_api_key:
        try:
            llm = ChatOpenAI(
                base_url=settings.llm_base_url,
                api_key=SecretStr(settings.llm_api_key),
                model=settings.llm_fast_model,
                temperature=0.2,
                max_completion_tokens=700,
            )
            resp = await llm.ainvoke(
                [
                    SystemMessage(content=WEEKLY_REPORT_SYSTEM_PROMPT),
                    HumanMessage(content=markdown),
                ]
            )
            if isinstance(resp.content, str) and "## 一、本周产出" in resp.content:
                markdown = resp.content.strip()
        except Exception as exc:
            logger.warning("weekly_report_llm_polish_fallback", error=str(exc))

    return WeeklyReportResponse(
        week_offset=week_offset,
        week_start=week_start.isoformat(),
        week_end=week_end.isoformat(),
        completed_count=len(completed),
        in_progress_count=len(in_progress),
        blocked_count=len(blocked),
        next_week_count=len(next_week_events),
        evidence_count=len(evidence_items),
        report_markdown=markdown,
        mcp_calls=mcp_calls,
        generated_at=now.isoformat(timespec="seconds"),
    )