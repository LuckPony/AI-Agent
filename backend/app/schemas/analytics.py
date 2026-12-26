from __future__ import annotations

from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field


class CapacityDeferCandidate(BaseModel):
    event_id: str
    title: str
    authority_level: str
    estimated_minutes: int
    original_start_time: str | None = None
    suggested_date: str
    suggested_start_time: str
    suggested_end_time: str


class CapacityTradeoffProposal(BaseModel):
    target_date: str
    weekday_label: str
    capacity_minutes: int
    existing_minutes: int
    incoming_minutes: int
    projected_minutes: int
    overload_minutes: int
    load_ratio: float
    plan_a_summary: str
    plan_a_defer_items: list[CapacityDeferCandidate] = Field(default_factory=list)
    plan_b_summary: str
    overtime_hours: float


class DayCapacitySummary(BaseModel):
    date: str
    weekday_label: str
    is_today: bool
    capacity_minutes: int
    scheduled_minutes: int
    load_ratio: float
    status: str  # healthy | warning | overloaded
    event_count: int
    overload_proposal: CapacityTradeoffProposal | None = None


class DurationCalibrationItem(BaseModel):
    event_id: str
    title: str
    authority_level: str
    estimated_minutes: int
    actual_minutes: int
    delta_minutes: int
    bias_ratio: float


class DurationCalibrationReport(BaseModel):
    sample_count: int
    avg_estimated_minutes: float
    avg_actual_minutes: float
    avg_bias_ratio: float
    suggested_multiplier: float
    pacing_advice: str
    by_authority: dict[str, dict[str, float | int]] = Field(default_factory=dict)
    samples: list[DurationCalibrationItem] = Field(default_factory=list)


class WeeklyAnalyticsResponse(BaseModel):
    week_offset: int
    week_start: str
    week_end: str
    daily_capacity_minutes: int
    overloaded_days_count: int
    days: list[DayCapacitySummary]
    duration_calibration: DurationCalibrationReport


class WeeklyReportResponse(BaseModel):
    week_offset: int
    week_start: str
    week_end: str
    completed_count: int
    in_progress_count: int
    blocked_count: int
    next_week_count: int
    evidence_count: int
    report_markdown: str
    mcp_calls: list[dict[str, Any]] = Field(default_factory=list)
    generated_at: str


class ApplyPlanAItem(BaseModel):
    event_id: UUID
    suggested_start_time: str
    suggested_end_time: str


class ApplyPlanARequest(BaseModel):
    target_date: str
    items: list[ApplyPlanAItem] = Field(min_length=1)


class ApplyPlanAResponse(BaseModel):
    updated_count: int
    updated_titles: list[str]
    communication_draft: dict[str, str] | None = None