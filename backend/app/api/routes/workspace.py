from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.calendar_anchor import get_now
from app.core.config import settings
from app.core.database import get_db
from app.core.security import get_current_user
from app.repositories.event_repo import EventRepository
from app.repositories.user_repo import IntegrationRepository, UserRepository
from app.repositories.workspace_repo import WorkspaceLinkRepository
from app.schemas.workspace import (
    BriefingCardResponse,
    EventEvidenceLinkRead,
    EventEvidenceLinkRequest,
    EventEvidenceListResponse,
    WorkspaceEvidenceFeedResponse,
    WorkspaceEvidenceItem,
)
from app.services.briefing_service import generate_pre_meeting_briefing
from app.services.mcp_client import mcp_client

router = APIRouter(prefix="/api", tags=["workspace-briefing-v3b"])


def _parse_iso_dt(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except Exception:
        return get_now()


@router.get("/workspace/evidence", response_model=WorkspaceEvidenceFeedResponse)
async def fetch_workspace_evidence(
    repo: str = Query(default=""),
    since_days: int = Query(default=7, ge=1, le=30),
    include_notion: bool = Query(default=True),
    current_user: str = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> WorkspaceEvidenceFeedResponse:
    """经 workspace-mcp 拉取本周 GitHub / 本地 Git Commit、本地白名单文档与 Notion 改动。"""
    mcp_calls: list[dict[str, Any]] = []
    notes: list[str] = []
    raw_items: list[dict[str, Any]] = []

    docs_res, docs_trace = await mcp_client.scan_local_docs(since_days=since_days, max_items=10)
    mcp_calls.append(docs_trace)
    raw_items.extend(docs_res.get("items") or [])

    user_gh_repo = ""
    user = await UserRepository(session).get_by_username(current_user)
    if user is not None:
        gh_int = await IntegrationRepository(session).get_by_provider(user.id, "github")
        if gh_int is not None and gh_int.is_enabled:
            user_gh_repo = str((gh_int.config_json or {}).get("repo") or "").strip()

    fallback_repo = (
        settings.github_default_repo if current_user == settings.admin_username else ""
    )
    target_repo = (repo or user_gh_repo or fallback_repo).strip()
    if target_repo:
        gh_res, gh_trace = await mcp_client.fetch_github_commits(
            repo=target_repo, since_days=since_days, max_items=15
        )
        mcp_calls.append(gh_trace)
        raw_items.extend(gh_res.get("items") or [])
        if gh_res.get("note"):
            notes.append(str(gh_res["note"]))
    else:
        git_res, git_trace = await mcp_client.scan_local_git_commits(
            since_days=since_days, max_items=15
        )
        mcp_calls.append(git_trace)
        raw_items.extend(git_res.get("items") or [])
        if git_res.get("note"):
            notes.append(str(git_res["note"]))

    if include_notion and settings.notion_token.strip():
        notion_res, notion_trace = await mcp_client.fetch_notion_pages(max_items=8)
        mcp_calls.append(notion_trace)
        raw_items.extend(notion_res.get("items") or [])
        if notion_res.get("note"):
            notes.append(str(notion_res["note"]))

    parsed: list[WorkspaceEvidenceItem] = []
    for item in raw_items:
        parsed.append(
            WorkspaceEvidenceItem(
                source=str(item.get("source") or "local_file"),
                ref_id=str(item.get("ref_id") or ""),
                title=str(item.get("title") or "未命名改动"),
                summary=str(item.get("summary") or ""),
                url=str(item["url"]) if item.get("url") else None,
                updated_at=_parse_iso_dt(item.get("updated_at")),
            )
        )
    parsed.sort(key=lambda x: x.updated_at, reverse=True)

    return WorkspaceEvidenceFeedResponse(items=parsed, mcp_calls=mcp_calls, notes=notes)


@router.post("/events/{event_id}/evidence/link", response_model=EventEvidenceLinkRead)
async def link_event_workspace_evidence(
    event_id: UUID,
    payload: EventEvidenceLinkRequest,
    session: AsyncSession = Depends(get_db),
    current_user: str = Depends(get_current_user),
) -> EventEvidenceLinkRead:
    event_repo = EventRepository(session)
    if await event_repo.get_by_id(event_id, owner_username=current_user) is None:
        raise HTTPException(status_code=404, detail="未找到指定日程。")

    ws_repo = WorkspaceLinkRepository(session)
    link = await ws_repo.link_evidence(
        event_id=event_id,
        source=payload.source,
        ref_id=payload.ref_id,
        title=payload.title,
        summary=payload.summary,
        url=payload.url,
        updated_at=payload.updated_at,
    )
    return EventEvidenceLinkRead.model_validate(link)


@router.get("/events/{event_id}/evidence", response_model=EventEvidenceListResponse)
async def list_event_workspace_evidence(
    event_id: UUID,
    session: AsyncSession = Depends(get_db),
    current_user: str = Depends(get_current_user),
) -> EventEvidenceListResponse:
    if await EventRepository(session).get_by_id(event_id, owner_username=current_user) is None:
        raise HTTPException(status_code=404, detail="未找到指定日程。")
    ws_repo = WorkspaceLinkRepository(session)
    rows = await ws_repo.list_by_event(event_id)
    return EventEvidenceListResponse(
        event_id=event_id,
        links=[EventEvidenceLinkRead.model_validate(r) for r in rows],
    )


@router.post("/events/{event_id}/briefing", response_model=BriefingCardResponse)
async def trigger_event_briefing(
    event_id: UUID,
    push: bool = Query(default=False),
    session: AsyncSession = Depends(get_db),
    current_user: str = Depends(get_current_user),
) -> BriefingCardResponse:
    """手动立即生成三源会前作战简报（默认直接返回给前端卡片，push=true 时同步推送 SSE/兜底通道）。"""
    if await EventRepository(session).get_by_id(event_id, owner_username=current_user) is None:
        raise HTTPException(status_code=404, detail="未找到指定日程。")
    try:
        payload = await generate_pre_meeting_briefing(event_id, dispatch_notification=push)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return BriefingCardResponse.model_validate(payload)