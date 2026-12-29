from __future__ import annotations

import calendar
import hmac
from datetime import date, datetime, timedelta
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.calendar_anchor import get_local_tz, get_now
from app.core.config import settings
from app.core.database import get_db
from app.core.security import get_current_user
from app.models.notification import PushSubscription
from app.repositories.event_repo import EventRepository
from app.repositories.ledger_repo import LedgerRepository, build_event_snapshot
from app.repositories.user_repo import UserRepository
from app.schemas.event import EventRead
from app.schemas.schedule import (
    CalendarSubscribeInfo,
    CommunicationDraftRequest,
    CommunicationDraftResponse,
    MonthlyCalendarResponse,
    MonthlyDaySummary,
    PushSubscribeRequest,
    RolloverActionEnum,
    RolloverActionRequest,
    RolloverResponse,
    WeeklyPlanResponse,
)
from app.services.calendar_service import (
    assemble_weekly_plan,
    build_ics_feed,
    build_single_event_ics,
    get_sunday_week_bounds,
)
from app.services.communication_service import generate_communication_draft
from app.services.web_push_service import get_vapid_public_key, send_web_push_with_report
from app.workers.scheduler import trigger_nightly_rollover

router = APIRouter(prefix="/api", tags=["schedule-v3"])


@router.get("/schedule/weekly", response_model=WeeklyPlanResponse)
async def get_weekly_schedule(
    week_offset: int = Query(default=0, ge=-12, le=12),
    session: AsyncSession = Depends(get_db),
    current_user: str = Depends(get_current_user),
) -> WeeklyPlanResponse:
    """获取当周/指定周（周日 -> 周六）完整可视化周计划图谱 + 未排期模糊待办。"""
    now = get_now()
    _, _, start_dt, end_dt = get_sunday_week_bounds(now, week_offset)

    repo = EventRepository(session)
    scheduled_rows = await repo.list_events_in_range(
        start_dt, end_dt, owner_username=current_user
    )
    unscheduled_rows = await repo.list_unscheduled_active(
        limit=30, owner_username=current_user
    )

    return assemble_weekly_plan(
        scheduled_events=[EventRead.model_validate(r) for r in scheduled_rows],
        unscheduled_events=[EventRead.model_validate(r) for r in unscheduled_rows],
        now=now,
        week_offset=week_offset,
    )


@router.get("/schedule/monthly", response_model=MonthlyCalendarResponse)
async def get_monthly_schedule(
    year: int | None = Query(default=None, ge=2020, le=2100),
    month: int | None = Query(default=None, ge=1, le=12),
    session: AsyncSession = Depends(get_db),
    current_user: str = Depends(get_current_user),
) -> MonthlyCalendarResponse:
    """获取指定月份每日任务量摘要（用于月历视图，按当前用户严格隔离）。"""
    tz = get_local_tz()
    now = get_now()
    target_year = year or now.year
    target_month = month or now.month
    _, days_in_month = calendar.monthrange(target_year, target_month)

    start_dt = datetime(target_year, target_month, 1, 0, 0, 0, tzinfo=tz)
    if target_month == 12:
        end_dt = datetime(target_year + 1, 1, 1, 0, 0, 0, tzinfo=tz)
    else:
        end_dt = datetime(target_year, target_month + 1, 1, 0, 0, 0, tzinfo=tz)

    repo = EventRepository(session)
    rows = await repo.list_events_in_range(start_dt, end_dt, owner_username=current_user)

    counts: dict[date, int] = {}
    minutes: dict[date, int] = {}
    high_flags: dict[date, bool] = {}

    for ev in rows:
        if ev.start_time is None or ev.status == "cancelled":
            continue
        local_day = ev.start_time.astimezone(tz).date()
        counts[local_day] = counts.get(local_day, 0) + 1
        minutes[local_day] = minutes.get(local_day, 0) + int(ev.estimated_minutes or 0)
        if ev.authority_level == "high":
            high_flags[local_day] = True

    days: list[MonthlyDaySummary] = []
    for day_num in range(1, days_in_month + 1):
        d = date(target_year, target_month, day_num)
        days.append(
            MonthlyDaySummary(
                date=d.isoformat(),
                event_count=counts.get(d, 0),
                total_estimated_minutes=minutes.get(d, 0),
                has_high_authority=high_flags.get(d, False),
            )
        )

    return MonthlyCalendarResponse(year=target_year, month=target_month, days=days)


@router.get("/calendar/subscribe-info", response_model=CalendarSubscribeInfo)
async def get_calendar_subscribe_info(
    session: AsyncSession = Depends(get_db),
    current_user: str = Depends(get_current_user),
) -> CalendarSubscribeInfo:
    user = await UserRepository(session).get_by_username(current_user)
    if user is not None:
        feed_token = user.ics_token
    elif current_user == settings.admin_username:
        feed_token = settings.ics_feed_token
    else:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="当前账号不存在或已失效，请重新登录。",
        )
    return CalendarSubscribeInfo(
        ics_path=f"/api/calendar/feed.ics?token={feed_token}",
        reminder_minutes_before=10,
        note="在手机系统日历中选择「添加订阅日历」，粘贴完整 URL 即可自动同步并提前 10 分钟提醒。",
    )


@router.get("/calendar/feed.ics")
async def get_ics_feed(
    token: str = Query(..., min_length=8),
    session: AsyncSession = Depends(get_db),
) -> Response:
    """独立令牌鉴权的 RFC 5545 .ics 日历订阅流（按用户专属 Token 隔离，免暴露主 JWT）。"""
    owner_username: str | None = None
    user = await UserRepository(session).get_by_ics_token(token)
    if user is not None:
        owner_username = user.username
    elif hmac.compare_digest(token, settings.ics_feed_token):
        owner_username = settings.admin_username
    else:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="无效的日历订阅 Token。",
        )

    repo = EventRepository(session)
    events = await repo.list_events(limit=200, owner_username=owner_username)
    ics_content = build_ics_feed(events)
    return Response(
        content=ics_content,
        media_type="text/calendar; charset=utf-8",
        headers={
            "Content-Disposition": 'inline; filename="dongshi-assistant.ics"',
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "Pragma": "no-cache",
        },
    )


@router.get("/calendar/event/{event_id}.ics")
async def get_single_event_ics(
    event_id: UUID,
    token: str = Query(..., min_length=8),
    session: AsyncSession = Depends(get_db),
) -> Response:
    """单条日程 .ics 导出：手机点击即可立刻导入系统日历并激活提前 10 分钟原生闹钟。"""
    owner_username: str | None = None
    user = await UserRepository(session).get_by_ics_token(token)
    if user is not None:
        owner_username = user.username
    elif hmac.compare_digest(token, settings.ics_feed_token):
        owner_username = settings.admin_username
    else:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="无效的日历 Token。",
        )

    ev = await EventRepository(session).get_by_id(event_id, owner_username=owner_username)
    if ev is None or ev.start_time is None:
        raise HTTPException(status_code=404, detail="未找到带明确时间的日程事件。")

    ics_content = build_single_event_ics(ev)
    return Response(
        content=ics_content,
        media_type="text/calendar; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="event-{event_id}.ics"',
            "Cache-Control": "no-cache, no-store, must-revalidate",
        },
    )


@router.get("/rollover/today", response_model=RolloverResponse)
async def get_today_rollover(
    session: AsyncSession = Depends(get_db),
    current_user: str = Depends(get_current_user),
) -> RolloverResponse:
    now = get_now()
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    day_end = day_start + timedelta(days=1)

    repo = EventRepository(session)
    rows = await repo.list_today_unfinished(day_start, day_end, owner_username=current_user)
    items = [EventRead.model_validate(r) for r in rows]
    return RolloverResponse(
        date=day_start.date().isoformat(),
        unfinished_count=len(items),
        events=items,
    )


@router.post("/rollover/trigger")
async def manually_trigger_rollover(
    current_user: str = Depends(get_current_user),
) -> dict[str, object]:
    """手动立即触发当前用户的晚间结转推送（便于随时验证 SSE 实时卡片推送与兜底通道）。"""
    return await trigger_nightly_rollover(owner_username=current_user)


@router.post("/rollover/action", response_model=EventRead)
async def apply_rollover_action(
    payload: RolloverActionRequest,
    session: AsyncSession = Depends(get_db),
    current_user: str = Depends(get_current_user),
) -> EventRead:
    """晚间结转一键操作：顺延明天 / 核销完成 / 取消，并完整留痕至 Commitment Ledger。"""
    event_repo = EventRepository(session)
    ledger_repo = LedgerRepository(session)

    event = await event_repo.get_by_id(payload.event_id, owner_username=current_user)
    if event is None:
        raise HTTPException(status_code=404, detail="未找到指定事项。")

    old_snap = build_event_snapshot(event)
    updates: dict[str, object] = {}
    reason = ""
    change_type = "update"

    if payload.action == RolloverActionEnum.COMPLETE:
        updates["status"] = "done"
        reason = "晚间结转核销完成"
    elif payload.action == RolloverActionEnum.CANCEL:
        updates["status"] = "cancelled"
        change_type = "cancel"
        reason = "晚间结转取消事项"
    elif payload.action == RolloverActionEnum.POSTPONE_TOMORROW:
        if event.start_time is not None:
            updates["start_time"] = event.start_time + timedelta(days=1)
        if event.end_time is not None:
            updates["end_time"] = event.end_time + timedelta(days=1)
        updates["status"] = "pending"
        updates["reminder_sent_at"] = None
        reason = "晚间结转一键顺延至明天"

    updated = await event_repo.update_event_fields(event, updates)
    await ledger_repo.append_version(
        event=updated,
        change_type=change_type,
        old_snapshot=old_snap,
        source_text=reason,
        source_object_key=updated.image_object_key,
        actor=current_user,
    )
    return EventRead.model_validate(updated)


@router.post("/communications/draft", response_model=CommunicationDraftResponse)
async def create_communication_draft(
    payload: CommunicationDraftRequest,
    session: AsyncSession = Depends(get_db),
    current_user: str = Depends(get_current_user),
) -> CommunicationDraftResponse:
    """仅生成协商沟通文案草稿（绝不代发）。"""
    scenario = payload.scenario
    proposed_time = payload.proposed_time
    if payload.event_id is not None:
        repo = EventRepository(session)
        ev = await repo.get_by_id(payload.event_id, owner_username=current_user)
        if ev is not None:
            scenario = f"事项「{ev.title}」：{scenario}"
            if proposed_time is None:
                proposed_time = ev.start_time

    draft = await generate_communication_draft(
        audience=payload.audience,
        scenario=scenario,
        proposed_time=proposed_time,
    )
    return CommunicationDraftResponse(audience=payload.audience, draft_text=draft)


@router.get("/notifications/vapid-public-key")
async def get_push_vapid_public_key(response: Response) -> dict[str, object]:
    """返回 Web Push VAPID 公钥（禁用缓存，确保前端随时比对到最新公钥）。"""
    response.headers["Cache-Control"] = "no-store, max-age=0"
    return {"public_key": get_vapid_public_key(), "configured": True}


@router.post("/notifications/push-test")
async def test_web_push(
    current_user: str = Depends(get_current_user),
) -> dict[str, object]:
    """通过服务端真实 Web Push 通道向当前用户已订阅的手机/浏览器发送验证推送并返回明细。"""
    report = await send_web_push_with_report(
        target_user=current_user,
        title="懂事助手 · 后台推送测试",
        body="太棒了！锁屏或切到后台时，重要日程提醒也能准时弹到你的手机上。",
        event_type="test",
    )
    pub = get_vapid_public_key()
    return {
        **report,
        "vapid_key_prefix": pub[:12],
    }


@router.post("/notifications/push-subscribe")
async def register_push_subscription(
    payload: PushSubscribeRequest,
    session: AsyncSession = Depends(get_db),
    current_user: str = Depends(get_current_user),
) -> dict[str, str]:
    existing = (
        await session.execute(
            select(PushSubscription).where(PushSubscription.endpoint == payload.endpoint)
        )
    ).scalar_one_or_none()
    if existing is not None:
        existing.owner_username = current_user
        existing.p256dh = payload.p256dh
        existing.auth = payload.auth
        existing.user_agent = payload.user_agent
    else:
        session.add(
            PushSubscription(
                owner_username=current_user,
                endpoint=payload.endpoint,
                p256dh=payload.p256dh,
                auth=payload.auth,
                user_agent=payload.user_agent,
            )
        )
    await session.commit()
    return {"status": "subscribed"}