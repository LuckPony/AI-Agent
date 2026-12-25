from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

WEEKDAY_ZH = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]


def get_local_tz(tz_name: str = "Asia/Shanghai") -> timezone | ZoneInfo:
    try:
        return ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        return timezone(timedelta(hours=8))


def get_now(tz_name: str = "Asia/Shanghai") -> datetime:
    return datetime.now(tz=get_local_tz(tz_name))


def build_anchored_calendar_table(now: datetime | None = None) -> str:
    """生成带精确时区与星期几的 14 天（本周 + 下周）锚定周历表，消除模型日期心算偏差。"""
    current = now if now is not None else get_now()
    if current.tzinfo is None:
        current = current.replace(tzinfo=get_local_tz())

    today = current.date()
    monday_this_week = today - timedelta(days=today.weekday())

    shortcuts = {
        today: "今天",
        today + timedelta(days=1): "明天",
        today + timedelta(days=2): "后天",
        today + timedelta(days=3): "大后天",
    }

    lines = [
        f"当前精确时间：{current.isoformat(timespec='seconds')}（{WEEKDAY_ZH[today.weekday()]}）",
        "快捷相对日期锚点：",
        f"- 今天 = {today.isoformat()}（{WEEKDAY_ZH[today.weekday()]}）",
        f"- 明天 = {(today + timedelta(days=1)).isoformat()}（{WEEKDAY_ZH[(today + timedelta(days=1)).weekday()]}）",
        f"- 后天 = {(today + timedelta(days=2)).isoformat()}（{WEEKDAY_ZH[(today + timedelta(days=2)).weekday()]}）",
        f"- 大后天 = {(today + timedelta(days=3)).isoformat()}（{WEEKDAY_ZH[(today + timedelta(days=3)).weekday()]}）",
        "",
        "本周与下周完整锚定日历（所有相对星期几必须严格查此表，禁止心算）：",
    ]

    for week_idx, week_label in ((0, "本周"), (1, "下周")):
        row_items: list[str] = []
        for day_offset in range(7):
            d = monday_this_week + timedelta(weeks=week_idx, days=day_offset)
            tag = f"/{shortcuts[d]}" if d in shortcuts else ""
            day_short = WEEKDAY_ZH[day_offset].removeprefix("周")
            row_items.append(f"{week_label}{day_short}={d.isoformat()}{tag}")
        lines.append(f"- {week_label}：{' | '.join(row_items)}")

    return "\n".join(lines)