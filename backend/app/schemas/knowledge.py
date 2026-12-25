from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ReflectionCreateRequest(BaseModel):
    summary: str = Field(min_length=1, max_length=4000)
    open_issues: list[str] = Field(default_factory=list)
    actual_minutes: int | None = Field(default=None, ge=1, le=1440)
    category: str = Field(default="general", max_length=64)
    audio_object_key: str | None = None


class ReflectionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    event_id: UUID
    summary: str
    open_issues: list[str]
    actual_minutes: int | None = None
    category: str
    audio_object_key: str | None = None
    created_at: datetime


class ReflectionListResponse(BaseModel):
    event_id: UUID
    reflections: list[ReflectionRead]


class KnowledgeSearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=1000)
    event_id: UUID | None = None
    category: str | None = None
    days_back: int = Field(default=90, ge=1, le=365)
    top_k: int = Field(default=3, ge=1, le=5)


class KnowledgeRecallItem(BaseModel):
    reflection_id: UUID
    event_id: UUID
    event_title: str
    summary: str
    open_issues: list[str]
    actual_minutes: int | None = None
    estimated_minutes: int | None = None
    category: str
    score: float
    created_at: datetime


class KnowledgeSearchResponse(BaseModel):
    query: str
    items: list[KnowledgeRecallItem]
    mcp_call: dict[str, object] | None = None


class VoiceJobRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    object_key: str
    filename: str | None = None
    content_type: str
    mode: str
    event_id: UUID | None = None
    status: str
    transcript: str | None = None
    error_message: str | None = None
    dispatch_mode: str | None = None
    created_at: datetime
    updated_at: datetime