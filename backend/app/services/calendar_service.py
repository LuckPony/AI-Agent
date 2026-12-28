from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from app.core.calendar_anchor import get_local_tz, get_now
from app.models.event import Event
from app.schemas.event import EventRead
from app.schemas.schedule import WeeklyDayBucket, WeeklyPlanResponse

SUNDAY_FIRST_LABELS = ["周日", "周一", "周二", "周三", "周四", "周五", "周六"]


def get_sunday_week_bounds(
    now: datetime | None = None,
    week_offset: int = 0,
) -> tuple[date, date, datetime, datetime]:
    """严格按「周日 -> 周六」计算当周起止边界（对齐需求 1 周计划图谱要求）。"""
    tz = get_local_tz()
    current = now.astimezone(tz) if (now and now.tzinfo) else get_now()
    today = current.date()
    # Python weekday(): Mon=0..Sat=5, Sun=6 -> 距本周周日的天数 = (weekday + 1) % 7
    days_since_sunday = (today.weekday() + 1) % 7
    week_sunday = today - timedelta(days=days_since_sunday) + timedelta(weeks=week_offset)
    week_saturday = week_sunday + timedelta(days=6)

    start_dt = datetime(week_sunday.year, week_sunday.month, week_sunday.day, 0, 0, 0, tzinfo=tz)
    end_dt = start_dt + timedelta(days=7)
    return week_sunday, week_saturday, start_dt, end_dt


def assemble_weekly_plan(
    *,
    scheduled_events: list[EventRead],
    unscheduled_events: list[EventRead],
    now: datetime | None = None,
    week_offset: int = 0,
) -> WeeklyPlanResponse:
    tz = get_local_tz()
    current = now.astimezone(tz) if (now and now.tzinfo) else get_now()
    today = current.date()
    week_sunday, week_saturday, _, _ = get_sunday_week_bounds(current, week_offset)

    by_date: dict[date, list[EventRead]] = {
        week_sunday + timedelta(days=i): [] for i in range(7)
    }
    for ev in scheduled_events:
        if ev.start_time is None:
            continue
        local_date = ev.start_time.astimezone(tz).date()
        if local_date in by_date:
            by_date[local_date].append(ev)

    days: list[WeeklyDayBucket] = []
    total_events = 0
    total_minutes = 0
    for i in range(7):
        d = week_sunday + timedelta(days=i)
        day_events = sorted(
            by_date[d],
            key=lambda x: x.start_time or datetime.max.replace(tzinfo=tz),
        )
        day_mins = sum(e.estimated_minutes for e in day_events if e.status != "cancelled")
        total_events += len(day_events)
        total_minutes += day_mins
        days.append(
            WeeklyDayBucket(
                date=d.isoformat(),
                weekday_label=SUNDAY_FIRST_LABELS[i],
                is_today=(d == today),
                total_estimated_minutes=day_mins,
                events=day_events,
            )
        )

    return WeeklyPlanResponse(
        week_offset=week_offset,
        week_start=week_sunday.isoformat(),
        week_end=week_saturday.isoformat(),
        total_events=total_events,
        total_estimated_minutes=total_minutes,
        days=days,
        unscheduled=unscheduled_events,
    )


def _ics_escape(value: str) -> str:
    return (
        value.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
    )


def _format_ics_utc(dt: datetime) -> str:
    utc_dt = dt.astimezone(UTC) if dt.tzinfo else dt.replace(tzinfo=get_local_tz()).astimezone(UTC)
    return utc_dt.strftime("%Y%m%dT%H%M%SZ")


def _append_vevent_lines(lines: list[str], ev: Event, now_stamp: str) -> None:
    if ev.start_time is None or ev.status == "cancelled":
        return
    end_dt = ev.end_time or (ev.start_time + timedelta(minutes=ev.estimated_minutes or 60))
    desc_parts = [f"权威度: {ev.authority_level}", f"状态: {ev.status}", f"版本: v{ev.version}"]
    if ev.notes:
        desc_parts.append(f"备注: {ev.notes}")

    lines.extend(
        [
            "BEGIN:VEVENT",
            f"UID:{ev.id}@dongshi-assistant.app",
            f"DTSTAMP:{now_stamp}",
            f"SEQUENCE:{int(ev.version or 1)}",
            "STATUS:CONFIRMED",
            f"DTSTART:{_format_ics_utc(ev.start_time)}",
            f"DTEND:{_format_ics_utc(end_dt)}",
            f"SUMMARY:{_ics_escape(ev.title)}",
            f"DESCRIPTION:{_ics_escape(' | '.join(desc_parts))}",
        ]
    )
    if ev.location:
        lines.append(f"LOCATION:{_ics_escape(ev.location)}")
    lines.extend(
        [
            "BEGIN:VALARM",
            "ACTION:DISPLAY",
            f"DESCRIPTION:{_ics_escape(f'提前10分钟提醒：{ev.title}')}",
            "TRIGGER:-PT10M",
            "END:VALARM",
            "END:VEVENT",
        ]
    )


def build_ics_feed(events: list[Event], calendar_name: str = "懂事助手日程") -> str:
    """生成标准 RFC 5545/7986 iCalendar 订阅流，含 5 分钟刷新建议与提前 10 分钟 VALARM 提醒。"""
    now_stamp = _format_ics_utc(datetime.now(UTC))
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Dongshi Assistant//Personal Agent//CN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"NAME:{_ics_escape(calendar_name)}",
        f"X-WR-CALNAME:{_ics_escape(calendar_name)}",
        "X-WR-TIMEZONE:Asia/Shanghai",
        "REFRESH-INTERVAL;VALUE=DURATION:PT5M",
        "X-PUBLISHED-TTL:PT5M",
    ]
    for ev in events:
        _append_vevent_lines(lines, ev, now_stamp)
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"


def build_single_event_ics(event: Event) -> str:
    """生成单条日程的 .ics 文件，手机端点击即可立即写入原生系统日历并激活提前 10 分钟闹钟。"""
    now_stamp = _format_ics_utc(datetime.now(UTC))
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Dongshi Assistant//Personal Agent//CN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "X-WR-TIMEZONE:Asia/Shanghai",
    ]
    _append_vevent_lines(lines, event, now_stamp)
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"