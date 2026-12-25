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
    """生成紧凑版 14 天（本周 + 下周）锚定周历表，兼顾 100% 精度与低 Token 消耗。"""
    current = now if now is not None else get_now()
    if current.tzinfo is None:
        current = current.replace(tzinfo=get_local_tz())

    today = current.date()
    monday_this_week = today - timedelta(days=today.weekday())

    t1 = today + timedelta(days=1)
    t2 = today + timedelta(days=2)
    t3 = today + timedelta(days=3)

    lines = [
        f"当前时间：{current.isoformat(timespec='seconds')}（{WEEKDAY_ZH[today.weekday()]}）",
        f"今天 = {today.isoformat()}（{WEEKDAY_ZH[today.weekday()]}） | "
        f"明天 = {t1.isoformat()}（{WEEKDAY_ZH[t1.weekday()]}） | "
        f"后天 = {t2.isoformat()}（{WEEKDAY_ZH[t2.weekday()]}） | "
        f"大后天 = {t3.isoformat()}（{WEEKDAY_ZH[t3.weekday()]}）",
    ]

    for week_idx, week_label in ((0, "本周"), (1, "下周")):
        row_items: list[str] = []
        for day_offset in range(7):
            d = monday_this_week + timedelta(weeks=week_idx, days=day_offset)
            day_short = WEEKDAY_ZH[day_offset].removeprefix("周")
            row_items.append(f"{week_label}{day_short}={d.isoformat()}")
        lines.append(f"{week_label}：{' | '.join(row_items)}")

    return "\n".join(lines)