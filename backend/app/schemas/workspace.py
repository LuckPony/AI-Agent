from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class WorkspaceEvidenceItem(BaseModel):
    source: str  # github | local_git | notion | local_file
    ref_id: str
    title: str
    summary: str = ""
    url: str | None = None
    updated_at: datetime


class WorkspaceEvidenceFeedResponse(BaseModel):
    items: list[WorkspaceEvidenceItem]
    mcp_calls: list[dict[str, Any]] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class EventEvidenceLinkRequest(BaseModel):
    source: str = Field(min_length=1, max_length=32)
    ref_id: str = Field(min_length=1, max_length=200)
    title: str = Field(min_length=1, max_length=500)
    summary: str = Field(default="", max_length=2000)
    url: str | None = None
    updated_at: datetime | None = None


class EventEvidenceLinkRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    event_id: UUID
    source: str
    ref_id: str
    title: str
    summary: str
    url: str | None = None
    updated_at: datetime
    created_at: datetime


class EventEvidenceListResponse(BaseModel):
    event_id: UUID
    links: list[EventEvidenceLinkRead]


class BriefingCardResponse(BaseModel):
    event_id: UUID
    event_title: str
    start_time: datetime | None = None
    location: str | None = None
    authority_level: str
    briefing_markdown: str
    previous_reflections: list[dict[str, Any]] = Field(default_factory=list)
    workspace_evidence: list[dict[str, Any]] = Field(default_factory=list)
    ledger_changes: list[dict[str, Any]] = Field(default_factory=list)
    mcp_calls: list[dict[str, Any]] = Field(default_factory=list)
    generated_at: datetime