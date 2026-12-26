from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.schemas.mcp_contracts import AllowedLaunchApp


class DeviceProbeResponse(BaseModel):
    gpu_summary: str
    active_processes: list[str] = Field(default_factory=list)
    log_alias: str | None = None
    log_tail: str = ""
    has_error: bool = False
    error_summary: str = ""
    registered_log_aliases: list[str] = Field(default_factory=list)
    checked_at: datetime
    mcp_calls: list[dict[str, Any]] = Field(default_factory=list)


class DeviceLaunchRequest(BaseModel):
    app: AllowedLaunchApp
    reason: str = Field(min_length=1, max_length=300)


class DeviceLaunchResponse(BaseModel):
    app: str
    launched: bool
    message: str
    mcp_call: dict[str, Any] | None = None


class EventProbeBindingRequest(BaseModel):
    probe_log_alias: str | None = Field(default=None, max_length=64)