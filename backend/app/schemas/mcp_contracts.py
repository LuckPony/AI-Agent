from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, Field

from app.schemas.agent_intent import AuthorityLevel, EventStatus

# ==============================================================================
# 全局硬契约锁定：四组 FastMCP Server 工具输入 / 输出规范（V1a 前置锁定，V2~V4 复用）
# ==============================================================================


# --- 组 1: calendar-ledger-mcp（日程与承诺账本组）---
class CalendarCreateEventInput(BaseModel):
    title: str = Field(min_length=1, max_length=500)
    start_time: datetime | None = None
    end_time: datetime | None = None
    location: str | None = None
    authority_level: AuthorityLevel = AuthorityLevel.MEDIUM
    is_hard_ddl: bool = False
    estimated_minutes: int = Field(default=60, ge=5, le=720)
    depends_on_ids: list[UUID] = Field(default_factory=list)
    source_object_key: str | None = None
    notes: str | None = None


class CalendarConflictCheckInput(BaseModel):
    start_time: datetime
    end_time: datetime
    exclude_event_id: UUID | None = None


class CalendarConflictItem(BaseModel):
    event_id: UUID
    title: str
    start_time: datetime
    end_time: datetime
    authority_level: AuthorityLevel
    status: EventStatus


class CalendarUndoInput(BaseModel):
    event_id: UUID
    target_version: int | None = None


# --- 组 2: knowledge-mcp（长期记忆与复盘组，pgvector）---
class ReflectionCreateInput(BaseModel):
    event_id: UUID
    summary: str = Field(min_length=1, max_length=4000)
    open_issues: list[str] = Field(default_factory=list)
    actual_minutes: int | None = Field(default=None, ge=1, le=1440)
    category: str = Field(default="general", max_length=64)


class ReflectionSearchInput(BaseModel):
    query: str = Field(min_length=1, max_length=1000)
    event_id: UUID | None = None
    category: str | None = None
    days_back: int = Field(default=90, ge=1, le=365)
    top_k: int = Field(default=3, ge=1, le=5)


class ReflectionSearchItem(BaseModel):
    reflection_id: UUID
    event_id: UUID
    summary: str
    open_issues: list[str]
    actual_minutes: int | None
    score: float
    created_at: datetime


# --- 组 3: workspace-mcp（工作区证据关联组）---
class WorkspaceCommitsInput(BaseModel):
    repo: str = Field(min_length=1, max_length=200)
    since_days: int = Field(default=7, ge=1, le=30)
    max_items: int = Field(default=20, ge=1, le=50)


class WorkspaceLocalDocInput(BaseModel):
    relative_path: str = Field(min_length=1, max_length=500)
    max_chars: int = Field(default=3000, ge=200, le=8000)


class WorkspaceEvidenceItem(BaseModel):
    source: str  # github | notion | local_file
    ref_id: str
    title: str
    summary: str
    updated_at: datetime


# --- 组 4: device-probe-mcp（跨设备只读巡检与受限白名单控制组）---
class AllowedLaunchApp(StrEnum):
    """安全红线：严禁自由传参启动程序或执行 Shell，仅开放显式枚举白名单。"""

    SUNLOGIN = "sunlogin"


class ExperimentLogProbeInput(BaseModel):
    log_alias: str = Field(min_length=1, max_length=64)
    tail_lines: int = Field(default=40, ge=5, le=120)


class DeviceProbeSummary(BaseModel):
    gpu_summary: str
    active_processes: list[str]
    log_tail: str
    has_error: bool
    checked_at: datetime


class WhitelistedAppLaunchInput(BaseModel):
    app: AllowedLaunchApp
    reason: str = Field(min_length=1, max_length=300)