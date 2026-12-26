from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class EventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    start_time: datetime | None = None
    end_time: datetime | None = None
    location: str | None = None
    source_type: str
    source_text: str | None = None
    image_object_key: str | None = None
    image_url: str | None = None
    notes: str | None = None
    status: str
    authority_level: str
    is_hard_ddl: bool
    estimated_minutes: int
    actual_minutes: int | None = None
    probe_log_alias: str | None = None
    version: int
    created_at: datetime
    updated_at: datetime


class EventListResponse(BaseModel):
    events: list[EventRead]


class HealthResponse(BaseModel):
    status: str
    stage: str
    database: str
    db_connected: bool
    db_error: str | None = None
    redis: str = "redis-7"
    redis_connected: bool = False
    redis_error: str | None = None
    storage: str
    storage_connected: bool
    storage_error: str | None = None
    model: str