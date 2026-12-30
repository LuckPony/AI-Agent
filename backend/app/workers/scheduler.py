from __future__ import annotations

import re
from datetime import timedelta
from typing import Any

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from sqlalchemy import select

from app.core.calendar_anchor import get_local_tz, get_now
from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.core.logging import get_logger
from app.core.notifier import notifier
from app.core.storage import storage_service
from app.models.user import User, UserIntegration
from app.repositories.event_repo import EventRepository
from app.schemas.event import EventRead
from app.services.briefing_service import generate_pre_meeting_briefing
from app.services.mcp_client import mcp_client
from app.services.tenant_integrations import resolve_user_device_config
from app.services.weather_service import fetch_weather_snapshot, format_weather_notification

logger = get_logger(__name__)

_scheduler: AsyncIOScheduler | None = None
_RESEARCH_SIGNAL_RE = re.compile(r"(GPU|gpu|实验|训练|loss|模型|跑代码)")


async def scan_upcoming_reminders() -> int:
    """每分钟扫描即将开始（含 2 分钟容错窗口）的日程并触发多通道提醒（含后台 Web Push）。"""
    now = get_now()
    window_start = now - timedelta(minutes=2)
    window_end = now + timedelta(minutes=11)
    sent_count = 0

    async with AsyncSessionLocal() as session:
        repo = EventRepository(session)
        due_events = await repo.list_upcoming_for_reminder(window_start, window_end)
        for ev in due_events:
            time_str = (
                ev.start_time.astimezone(get_local_tz()).strftime("%H:%M") if ev.start_time else ""
            )
            mins_left = (
                int(round((ev.start_time - now).total_seconds() / 60))
                if ev.start_time is not None
                else 10
            )
            if mins_left <= 0:
                reminder_title = f"日程已到点：{ev.title}"
            elif mins_left == 1:
                reminder_title = f"即将开始提醒：{ev.title}"
            else:
                reminder_title = f"提前{mins_left}分钟提醒：{ev.title}"
            loc = f" · 地点：{ev.location}" if ev.location else ""
            body = f"将于 {time_str} 开始{loc}"
            payload: dict[str, Any] = {
                "event": EventRead.model_validate(ev).model_dump(mode="json"),
            }

            if ev.probe_log_alias or _RESEARCH_SIGNAL_RE.search(ev.title):
                try:
                    dev_cfg = await resolve_user_device_config(ev.owner_username)
                    if dev_cfg.get("configured"):
                        alias = (ev.probe_log_alias or "").strip() or str(
                            dev_cfg.get("default_log_alias") or ""
                        ).strip()
                        status_data, status_trace = await mcp_client.probe_device_status(
                            owner_username=ev.owner_username
                        )
                        if not str(status_trace.get("status", "")).startswith("error:"):
                            probe_info: dict[str, Any] = {**status_data}
                            gpu_text = str(status_data.get("gpu_summary") or "")
                            if gpu_text:
                                body += f"\n🖥️ {gpu_text}"
                            if alias:
                                log_data, _ = await mcp_client.tail_experiment_log(
                                    log_alias=alias,
                                    tail_lines=25,
                                    owner_username=ev.owner_username,
                                )
                                if log_data and not log_data.get("error"):
                                    probe_info["log_alias"] = alias
                                    probe_info["log_tail"] = log_data.get("log_tail", "")
                                    probe_info["has_error"] = bool(log_data.get("has_error"))
                                    probe_info["error_summary"] = str(
                                        log_data.get("error_summary") or ""
                                    )
                                    if probe_info["has_error"]:
                                        body += f"\n⚠️ 日志异常：{probe_info['error_summary'][:120]}"
                                    else:
                                        body += f"\n✅ 日志 [{alias}] 暂未检测到异常关键字"
                            payload["device_probe"] = probe_info
                except Exception as exc:
                    logger.warning(
                        "reminder_device_probe_skipped",
                        event_id=str(ev.id),
                        error=str(exc),
                    )

            dispatch_results = await notifier.dispatch(
                event_type="reminder",
                title=reminder_title,
                body=body,
                payload=payload,
                target_user=ev.owner_username,
            )
            if not dispatch_results.get("WebPushNotifier"):
                logger.warning(
                    "reminder_web_push_not_delivered",
                    event_id=str(ev.id),
                    target_user=ev.owner_username,
                    title=ev.title,
                    results=dispatch_results,
                )
            await repo.mark_reminder_sent(ev, now)
            sent_count += 1

    if sent_count > 0:
        logger.info("upcoming_reminders_sent", count=sent_count)
    return sent_count


async def scan_pre_meeting_briefings() -> int:
    """每分钟扫描未来 30~65 分钟即将开始的重要日程，自动生成三源会前作战简报卡片。"""
    now = get_now()
    window_start = now + timedelta(minutes=settings.briefing_window_min_minutes)
    window_end = now + timedelta(minutes=settings.briefing_window_max_minutes)
    sent_count = 0

    async with AsyncSessionLocal() as session:
        repo = EventRepository(session)
        due_events = await repo.list_upcoming_for_briefing(window_start, window_end)
        for ev in due_events:
            try:
                await generate_pre_meeting_briefing(ev.id, dispatch_notification=True)
                await repo.mark_briefing_sent(ev, now)
                sent_count += 1
            except Exception as exc:
                logger.warning("pre_meeting_briefing_failed", event_id=str(ev.id), error=str(exc))

    if sent_count > 0:
        logger.info("pre_meeting_briefings_sent", count=sent_count)
    return sent_count


async def trigger_nightly_rollover(owner_username: str | None = None) -> dict[str, object]:
    """汇总当天尚未完成的事项并按租户隔离推送晚间结转轻提示卡。"""
    now = get_now()
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    day_end = day_start + timedelta(days=1)

    async with AsyncSessionLocal() as session:
        repo = EventRepository(session)
        rows = await repo.list_today_unfinished(
            day_start, day_end, owner_username=owner_username
        )

    if owner_username is not None:
        items = [EventRead.model_validate(r).model_dump(mode="json") for r in rows]
        payload: dict[str, object] = {
            "date": day_start.date().isoformat(),
            "unfinished_count": len(items),
            "events": items,
        }
        if items:
            titles = "、".join(str(x["title"]) for x in items[:4])
            suffix = f" 等 {len(items)} 项" if len(items) > 4 else ""
            await notifier.dispatch(
                event_type="rollover",
                title=f"晚间结转提醒：今日尚有 {len(items)} 项未完成",
                body=f"未勾掉事项：{titles}{suffix}。可在 PWA 卡片一键顺延至明天或核销完成。",
                payload=payload,
                target_user=owner_username,
            )
        else:
            await notifier.dispatch(
                event_type="rollover",
                title="晚间结转：今日日程已全部清空！",
                body="今天没有遗留未完成事项，好好休息吧。",
                payload=payload,
                target_user=owner_username,
            )
        return payload

    # 定时群发模式：严格按 owner_username 分组推送，绝不把 A 的待办发给 B
    grouped: dict[str, list[dict[str, object]]] = {}
    for row in rows:
        owner = str(row.owner_username)
        grouped.setdefault(owner, []).append(
            EventRead.model_validate(row).model_dump(mode="json")
        )

    dispatched_users = 0
    for owner, items in grouped.items():
        user_payload: dict[str, object] = {
            "date": day_start.date().isoformat(),
            "unfinished_count": len(items),
            "events": items,
        }
        titles = "、".join(str(x["title"]) for x in items[:4])
        suffix = f" 等 {len(items)} 项" if len(items) > 4 else ""
        await notifier.dispatch(
            event_type="rollover",
            title=f"晚间结转提醒：今日尚有 {len(items)} 项未完成",
            body=f"未勾掉事项：{titles}{suffix}。可在 PWA 卡片一键顺延至明天或核销完成。",
            payload=user_payload,
            target_user=owner,
        )
        dispatched_users += 1

    return {
        "date": day_start.date().isoformat(),
        "unfinished_count": len(rows),
        "dispatched_users": dispatched_users,
    }


async def send_scheduled_weather_updates(slot: str = "morning") -> int:
    """按用户各自保存的城市坐标在 07:00 / 12:00 / 17:00 推送实时天气提醒（同城复用一次查询）。"""
    async with AsyncSessionLocal() as session:
        stmt = (
            select(User.username, UserIntegration.config_json)
            .join(UserIntegration, UserIntegration.user_id == User.id)
            .where(
                UserIntegration.provider == "weather",
                UserIntegration.is_enabled.is_(True),
            )
        )
        rows = (await session.execute(stmt)).all()

    if not rows:
        return 0

    cache: dict[tuple[float, float], dict[str, Any]] = {}
    sent_count = 0
    for username, raw_cfg in rows:
        cfg = raw_cfg if isinstance(raw_cfg, dict) else {}
        try:
            lat = float(cfg["latitude"])
            lon = float(cfg["longitude"])
        except (KeyError, TypeError, ValueError):
            continue
        city = str(cfg.get("city_name") or "").strip()
        cache_key = (round(lat, 2), round(lon, 2))
        try:
            snap = cache.get(cache_key)
            if snap is None:
                snap = await fetch_weather_snapshot(
                    latitude=lat, longitude=lon, city_name=city
                )
                cache[cache_key] = snap
            title, body = format_weather_notification(snap, slot=slot)
            await notifier.dispatch(
                event_type="weather",
                title=title,
                body=body,
                payload={"weather": snap, "slot": slot},
                target_user=str(username),
            )
            sent_count += 1
        except Exception as exc:
            logger.warning(
                "scheduled_weather_push_failed",
                target_user=str(username),
                slot=slot,
                error=str(exc),
            )

    if sent_count > 0:
        logger.info("scheduled_weather_updates_sent", slot=slot, count=sent_count)
    return sent_count


async def cleanup_temp_device_transfers() -> int:
    """定期清理跨设备临时截图与临时回传文件（超过 30 分钟自动销毁，绝不长期留存）。"""
    try:
        removed = await storage_service.cleanup_expired_objects(
            prefixes=("tmp-screenshots/", "tmp-files/"),
            max_age_seconds=1800,
        )
        if removed > 0:
            logger.info("temp_device_transfers_cleaned", removed=removed)
        return removed
    except Exception as exc:
        logger.warning("temp_device_transfers_cleanup_failed", error=str(exc))
        return 0


def start_scheduler() -> None:
    global _scheduler
    if not settings.enable_scheduler or _scheduler is not None:
        return

    tz = get_local_tz()
    scheduler = AsyncIOScheduler(timezone=tz)
    scheduler.add_job(
        scan_upcoming_reminders,
        trigger=IntervalTrigger(seconds=60),
        id="scan_upcoming_reminders",
        replace_existing=True,
        max_instances=1,
    )
    scheduler.add_job(
        scan_pre_meeting_briefings,
        trigger=IntervalTrigger(seconds=60),
        id="scan_pre_meeting_briefings",
        replace_existing=True,
        max_instances=1,
    )
    scheduler.add_job(
        trigger_nightly_rollover,
        trigger=CronTrigger(
            hour=settings.nightly_rollover_hour,
            minute=settings.nightly_rollover_minute,
            timezone=tz,
        ),
        id="nightly_rollover",
        replace_existing=True,
        max_instances=1,
    )
    scheduler.add_job(
        cleanup_temp_device_transfers,
        trigger=IntervalTrigger(minutes=15),
        id="cleanup_temp_device_transfers",
        replace_existing=True,
        max_instances=1,
    )
    for job_id, hour, slot in (
        ("weather_morning", 7, "morning"),
        ("weather_noon", 12, "noon"),
        ("weather_evening", 17, "evening"),
    ):
        scheduler.add_job(
            send_scheduled_weather_updates,
            trigger=CronTrigger(hour=hour, minute=0, timezone=tz),
            kwargs={"slot": slot},
            id=job_id,
            replace_existing=True,
            max_instances=1,
        )
    scheduler.start()
    _scheduler = scheduler
    logger.info(
        "scheduler_started",
        rollover_time=f"{settings.nightly_rollover_hour:02d}:{settings.nightly_rollover_minute:02d}",
        weather_hours="07:00,12:00,17:00",
    )


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None
        logger.info("scheduler_stopped")