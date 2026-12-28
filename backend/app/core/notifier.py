from __future__ import annotations

import asyncio
import json
import smtplib
from email.message import EmailMessage
from typing import Any, Protocol

import httpx

from app.core.config import settings
from app.core.logging import get_logger
from app.core.redis_lock import get_redis
from app.services.tenant_integrations import resolve_user_feishu_webhook
from app.services.web_push_service import send_web_push_to_user

logger = get_logger(__name__)

SSE_NOTIFICATION_CHANNEL = "chief_of_staff:notifications"


class Notifier(Protocol):
    async def send(
        self,
        *,
        event_type: str,
        title: str,
        body: str,
        payload: dict[str, Any] | None = None,
        target_user: str | None = None,
    ) -> bool: ...


class RedisSSENotifier:
    """通过 Redis PubSub 向 PWA 活跃的 /api/notifications/stream 长连接实时推送卡片与提醒。"""

    async def send(
        self,
        *,
        event_type: str,
        title: str,
        body: str,
        payload: dict[str, Any] | None = None,
        target_user: str | None = None,
    ) -> bool:
        try:
            message = json.dumps(
                {
                    "event_type": event_type,
                    "title": title,
                    "body": body,
                    "payload": payload or {},
                    "target_user": target_user,
                },
                ensure_ascii=False,
            )
            client = get_redis()
            await client.publish(SSE_NOTIFICATION_CHANNEL, message)
            return True
        except Exception as exc:
            logger.warning("sse_notifier_failed", error=str(exc))
            return False


class WebPushNotifier:
    """标准 Web Push (VAPID) 通道：手机锁屏或关闭 PWA 后仍可通过系统推送弹出通知。"""

    async def send(
        self,
        *,
        event_type: str,
        title: str,
        body: str,
        payload: dict[str, Any] | None = None,
        target_user: str | None = None,
    ) -> bool:
        if not target_user:
            return False
        try:
            sent = await send_web_push_to_user(
                target_user=target_user,
                title=title,
                body=body,
                event_type=event_type,
                payload=payload,
            )
            return sent > 0
        except Exception as exc:
            logger.warning("web_push_notifier_failed", error=str(exc))
            return False


class FeishuWebhookNotifier:
    """飞书自定义机器人 Webhook 兜底通道（按租户加密读取，绝不串发他人群聊）。"""

    async def send(
        self,
        *,
        event_type: str,
        title: str,
        body: str,
        payload: dict[str, Any] | None = None,
        target_user: str | None = None,
    ) -> bool:
        _ = (event_type, payload)
        webhook_url = await resolve_user_feishu_webhook(target_user or "")
        if not webhook_url:
            return False
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                resp = await client.post(
                    webhook_url,
                    json={
                        "msg_type": "text",
                        "content": {"text": f"【懂事助手】{title}\n{body}"},
                    },
                )
                return resp.status_code == 200
        except Exception as exc:
            logger.warning("feishu_notifier_failed", error=str(exc))
            return False


class SMTPEmailNotifier:
    """SMTP 邮件兜底通知通道。"""

    def _send_sync(self, title: str, body: str) -> None:
        msg = EmailMessage()
        msg["Subject"] = f"【懂事助手】{title}"
        msg["From"] = settings.smtp_from or settings.smtp_user
        msg["To"] = settings.smtp_to
        msg.set_content(body)

        with smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=10) as server:
            if settings.smtp_user and settings.smtp_password:
                server.login(settings.smtp_user, settings.smtp_password)
            server.send_message(msg)

    async def send(
        self,
        *,
        event_type: str,
        title: str,
        body: str,
        payload: dict[str, Any] | None = None,
        target_user: str | None = None,
    ) -> bool:
        _ = (event_type, payload)
        # 仅在明确指定目标为管理员本人时走服务端全局 SMTP（fail-closed）
        if not target_user or target_user != settings.admin_username:
            return False
        if not (settings.smtp_host and settings.smtp_to):
            return False
        try:
            await asyncio.to_thread(self._send_sync, title, body)
            return True
        except Exception as exc:
            logger.warning("smtp_notifier_failed", error=str(exc))
            return False


class CompositeNotifier:
    """多通道策略聚合：主推 PWA SSE，自动按配置并发触达飞书与 SMTP 兜底通道。"""

    def __init__(self, channels: list[Notifier]) -> None:
        self._channels = channels

    async def dispatch(
        self,
        *,
        event_type: str,
        title: str,
        body: str,
        payload: dict[str, Any] | None = None,
        target_user: str | None = None,
    ) -> dict[str, bool]:
        results: dict[str, bool] = {}
        for ch in self._channels:
            name = ch.__class__.__name__
            results[name] = await ch.send(
                event_type=event_type,
                title=title,
                body=body,
                payload=payload,
                target_user=target_user,
            )
        logger.info(
            "notification_dispatched",
            event_type=event_type,
            title=title,
            target_user=target_user,
            results=results,
        )
        return results


notifier = CompositeNotifier(
    channels=[
        RedisSSENotifier(),
        WebPushNotifier(),
        FeishuWebhookNotifier(),
        SMTPEmailNotifier(),
    ]
)