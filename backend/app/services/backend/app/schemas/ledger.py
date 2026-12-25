from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.agent_intent import AuthorityLevel, EventStatus
from app.schemas.event import EventRead


class EventUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=500)
    start_time: datetime | None = None
    end_time: datetime | None = None
    location: str | None = Field(default=None, max_length=300)
    notes: str | None = Field(default=None, max_length=2000)
    status: EventStatus | None = None
    authority_level: AuthorityLevel | None = None
    is_hard_ddl: bool | None = None
    estimated_minutes: int | None = Field(default=None, ge=5, le=720)
    source_text: str | None = Field(default=None, max_length=2000)


class UndoRequest(BaseModel):
    target_version: int | None = Field(
        default=None,
        ge=1,
        description="指定回滚到的版本号；省略时默认回滚至上一版本",
    )


class LedgerVersionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    event_id: UUID
    version: int
    change_type: str
    snapshot: dict[str, Any]
    diff: dict[str, Any]
    source_text: str | None = None
    source_object_key: str | None = None
    source_image_url: str | None = None
    actor: str
    created_at: datetime


class LedgerHistoryResponse(BaseModel):
    event_id: UUID
    current_version: int
    versions: list[LedgerVersionRead]


class UndoResponse(BaseModel):
    event: EventRead
    restored_from_version: int
    new_version: int


class AgentTraceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    request_id: str
    user_input_preview: str
    content_hash: str | None = None
    dedup_hit: bool
    executed_nodes: list[str]
    node_timings_ms: dict[str, float]
    mcp_calls: list[dict[str, Any]]
    retry_count: int
    validation_error_history: list[dict[str, Any]]
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    context_watermark_ratio: float
    final_action: str
    event_id: UUID | None = None
    duration_ms: float
    created_at: datetime


class AgentTraceListResponse(BaseModel):
    traces: list[AgentTraceRead]