from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field


class ApprovalType(StrEnum):
    TIME_CONFLICT = "time_conflict"
    HIGH_AUTHORITY_GUARD = "high_authority_guard"
    DAG_CASCADE = "dag_cascade"
    CAPACITY_OVERLOAD = "capacity_overload"
    DEVICE_ACTION = "device_action"


class ApprovalDecisionEnum(StrEnum):
    REPLACE = "replace"
    RESCHEDULE = "reschedule"
    PARALLEL = "parallel"
    APPROVE_CHANGE = "approve_change"
    CASCADE_SHIFT = "cascade_shift"
    MARK_BLOCKED = "mark_blocked"
    CAPACITY_PLAN_A = "capacity_plan_a"
    CAPACITY_PLAN_B = "capacity_plan_b"
    APPROVE_DEVICE_ACTION = "approve_device_action"
    REJECT = "reject"


class ApprovalResumeRequest(BaseModel):
    thread_id: str = Field(min_length=1, max_length=128)
    checkpoint_id: str = Field(min_length=1, max_length=128)
    decision: ApprovalDecisionEnum
    new_start_time: datetime | None = Field(
        default=None,
        description="当 decision=reschedule 时可选指定的新开始时间；省略则采用系统建议空闲时段",
    )


class DependencyCreateRequest(BaseModel):
    depends_on_event_id: UUID


class DependencyRead(BaseModel):
    id: UUID
    event_id: UUID
    depends_on_event_id: UUID
    upstream_title: str | None = None
    upstream_status: str | None = None


class DependencyListResponse(BaseModel):
    event_id: UUID
    dependencies: list[DependencyRead]
    downstream_blocked: list[dict[str, Any]] = Field(default_factory=list)