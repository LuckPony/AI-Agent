from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, Field

from app.schemas.event import EventRead


class WeeklyDayBucket(BaseModel):
    date: str  # YYYY-MM-DD
    weekday_label: str  # 周日 ~ 周六
    is_today: bool
    total_estimated_minutes: int
    events: list[EventRead]


class WeeklyPlanResponse(BaseModel):
    week_offset: int
    week_start: str  # 周日 YYYY-MM-DD
    week_end: str  # 周六 YYYY-MM-DD
    total_events: int
    total_estimated_minutes: int
    days: list[WeeklyDayBucket]
    unscheduled: list[EventRead] = Field(default_factory=list)


class MonthlyDaySummary(BaseModel):
    date: str  # YYYY-MM-DD
    event_count: int
    total_estimated_minutes: int
    has_high_authority: bool = False


class MonthlyCalendarResponse(BaseModel):
    year: int
    month: int
    days: list[MonthlyDaySummary]


class CalendarSubscribeInfo(BaseModel):
    ics_path: str
    reminder_minutes_before: int = 10
    note: str


class RolloverActionEnum(StrEnum):
    POSTPONE_TOMORROW = "postpone_tomorrow"
    COMPLETE = "complete"
    CANCEL = "cancel"


class RolloverActionRequest(BaseModel):
    event_id: UUID
    action: RolloverActionEnum


class RolloverResponse(BaseModel):
    date: str
    unfinished_count: int
    events: list[EventRead]


class CommunicationDraftRequest(BaseModel):
    event_id: UUID | None = None
    audience: str = Field(default="导师", max_length=64)
    scenario: str = Field(min_length=1, max_length=500)
    proposed_time: datetime | None = None


class CommunicationDraftResponse(BaseModel):
    audience: str
    draft_text: str
    safety_notice: str = "安全边界：仅生成沟通文案草稿，系统绝不自动代发，请人工确认后手动复制发送。"


class PushSubscribeRequest(BaseModel):
    endpoint: str = Field(min_length=10)
    p256dh: str = Field(min_length=10)
    auth: str = Field(min_length=6)
    user_agent: str | None = Field(default=None, max_length=300)