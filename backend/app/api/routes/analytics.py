from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import get_current_user
from app.repositories.event_repo import EventRepository
from app.repositories.ledger_repo import LedgerRepository, build_event_snapshot
from app.schemas.analytics import (
    ApplyPlanARequest,
    ApplyPlanAResponse,
    WeeklyAnalyticsResponse,
    WeeklyReportResponse,
)
from app.services.analytics_service import build_weekly_analytics, generate_weekly_report
from app.services.communication_service import generate_communication_draft

router = APIRouter(prefix="/api/analytics", tags=["analytics-v4"])


@router.get("/weekly", response_model=WeeklyAnalyticsResponse)
async def get_weekly_analytics(
    week_offset: int = Query(default=0, ge=-12, le=12),
    current_user: str = Depends(get_current_user),
) -> WeeklyAnalyticsResponse:
    """获取当周个人带宽容量负载、超载 A/B 建议及历史工时校准报告。"""
    return await build_weekly_analytics(week_offset=week_offset, owner_username=current_user)


@router.post("/weekly-report", response_model=WeeklyReportResponse)
async def create_weekly_report(
    week_offset: int = Query(default=0, ge=-12, le=12),
    use_llm: bool = Query(default=True),
    current_user: str = Depends(get_current_user),
) -> WeeklyReportResponse:
    """自动生成「本周产出 / 进行中与风险 / 下周计划 / 工时校准」周报草稿。"""
    return await generate_weekly_report(
        week_offset=week_offset, use_llm=use_llm, owner_username=current_user
    )


@router.post("/capacity/apply-plan-a", response_model=ApplyPlanAResponse)
async def apply_capacity_plan_a(
    payload: ApplyPlanARequest,
    session: AsyncSession = Depends(get_db),
    current_user: str = Depends(get_current_user),
) -> ApplyPlanAResponse:
    """一键执行容量取舍方案 A：顺延低优事项、留痕承诺账本，并起草沟通文案草稿（绝不代发）。"""
    event_repo = EventRepository(session)
    ledger_repo = LedgerRepository(session)
    updated_titles: list[str] = []
    first_proposed_dt: datetime | None = None

    for item in payload.items:
        ev = await event_repo.get_by_id(item.event_id, owner_username=current_user)
        if ev is None:
            continue
        # Scope Guard：方案 A 绝不自动顺延高权威正式日程或硬 DDL
        if ev.authority_level == "high" or ev.is_hard_ddl:
            raise HTTPException(
                status_code=403,
                detail=f"Scope Guard 拦截：「{ev.title}」为高权威或硬 DDL 日程，不能通过方案 A 自动顺延。",
            )
        try:
            new_start = datetime.fromisoformat(item.suggested_start_time)
            new_end = datetime.fromisoformat(item.suggested_end_time)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="建议时间格式不合法，应为 ISO 8601 格式。") from exc
        if first_proposed_dt is None:
            first_proposed_dt = new_start
        old_snap = build_event_snapshot(ev)
        updated = await event_repo.update_event_fields(
            ev,
            {
                "start_time": new_start,
                "end_time": new_end,
                "reminder_sent_at": None,
            },
        )
        await ledger_repo.append_version(
            event=updated,
            change_type="update",
            old_snapshot=old_snap,
            source_text=f"容量超载方案 A：从 {payload.target_date} 顺延以释放个人带宽",
            actor=f"{current_user}-capacity-plan-a",
        )
        updated_titles.append(updated.title)

    draft: dict[str, str] | None = None
    if updated_titles:
        titles_str = "、".join(f"《{t}》" for t in updated_titles)
        draft_text = await generate_communication_draft(
            audience="相关协作伙伴/同事",
            scenario=f"{payload.target_date} 日程超载，已按方案 A 将 {titles_str} 顺延",
            proposed_time=first_proposed_dt,
        )
        draft = {"audience": "相关协作伙伴/同事", "draft_text": draft_text}

    return ApplyPlanAResponse(
        updated_count=len(updated_titles),
        updated_titles=updated_titles,
        communication_draft=draft,
    )