from __future__ import annotations

import asyncio
import base64
import json
import uuid
from typing import Any

from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from py_vapid import Vapid
from pywebpush import WebPushException, webpush
from sqlalchemy import delete, select

from app.core.config import BACKEND_ROOT, settings
from app.core.database import AsyncSessionLocal
from app.core.logging import get_logger
from app.models.notification import PushSubscription

logger = get_logger(__name__)

_VAPID_KEY_FILE = BACKEND_ROOT / "data" / "vapid_keys.json"
_cached_keys: tuple[str, str] | None = None


def _encode_public_key_b64url(vapid: Vapid) -> str:
    raw = vapid.public_key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _encode_private_key_b64url(vapid: Vapid) -> str:
    priv_num = vapid.private_key.private_numbers().private_value
    raw = priv_num.to_bytes(32, byteorder="big")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def get_vapid_keypair() -> tuple[str, str]:
    """读取 VAPID 公私钥（优先环境变量，其次持久化本地文件，无则自动生成）。"""
    global _cached_keys
    if _cached_keys is not None:
        return _cached_keys

    env_pub = settings.vapid_public_key.strip()
    env_priv = settings.vapid_private_key.strip()
    if env_pub and env_priv:
        _cached_keys = (env_pub, env_priv)
        return _cached_keys

    if _VAPID_KEY_FILE.exists():
        try:
            data = json.loads(_VAPID_KEY_FILE.read_text(encoding="utf-8"))
            pub = str(data.get("public_key") or "").strip()
            priv = str(data.get("private_key") or "").strip()
            if pub and priv:
                _cached_keys = (pub, priv)
                return _cached_keys
        except Exception as exc:
            logger.warning("vapid_key_file_read_failed", error=str(exc))

    vapid = Vapid()
    vapid.generate_keys()
    pub = _encode_public_key_b64url(vapid)
    priv = _encode_private_key_b64url(vapid)

    try:
        _VAPID_KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
        _VAPID_KEY_FILE.write_text(
            json.dumps({"public_key": pub, "private_key": priv}, indent=2),
            encoding="utf-8",
        )
        logger.info("vapid_keypair_generated", path=str(_VAPID_KEY_FILE))
    except Exception as exc:
        logger.warning("vapid_key_file_write_failed", error=str(exc))

    _cached_keys = (pub, priv)
    return _cached_keys


def get_vapid_public_key() -> str:
    pub, _ = get_vapid_keypair()
    return pub


def _send_single_push_sync(
    *,
    subscription_info: dict[str, Any],
    data_str: str,
    private_key: str,
    subject: str,
) -> tuple[bool, int | None, str]:
    try:
        resp = webpush(
            subscription_info=subscription_info,
            data=data_str,
            vapid_private_key=private_key,
            vapid_claims={"sub": subject},
            ttl=3600,
            headers={"Urgency": "high"},
        )
        status_code = getattr(resp, "status_code", 201)
        return (200 <= int(status_code) < 300), int(status_code), ""
    except WebPushException as exc:
        resp = exc.response
        status_code = int(resp.status_code) if resp is not None else None
        return False, status_code, str(exc)
    except Exception as exc:
        return False, None, str(exc)


def _is_transient_push_failure(status_code: int | None) -> bool:
    return status_code is None or status_code == 429 or status_code >= 500


async def send_web_push_with_report(
    *,
    target_user: str,
    title: str,
    body: str,
    event_type: str = "reminder",
    payload: dict[str, Any] | None = None,
) -> dict[str, int]:
    """向指定用户所有已订阅的手机/浏览器 PWA 端点发送加密 Web Push，并返回投递明细。"""
    if not target_user:
        return {"sent_count": 0, "subscription_count": 0, "failed_count": 0, "pruned_count": 0}

    async with AsyncSessionLocal() as session:
        rows = list(
            (
                await session.execute(
                    select(PushSubscription).where(PushSubscription.owner_username == target_user)
                )
            )
            .scalars()
            .all()
        )
    if not rows:
        return {"sent_count": 0, "subscription_count": 0, "failed_count": 0, "pruned_count": 0}

    _, private_key = get_vapid_keypair()
    subject = (settings.vapid_subject or "mailto:admin@assistance.mianba.vip").strip()
    event_id = ""
    if payload and isinstance(payload.get("event"), dict):
        event_id = str(payload["event"].get("id") or "")
    tag = (
        f"dongshi-test-{uuid.uuid4().hex[:8]}"
        if event_type == "test"
        else f"dongshi-{event_type}-{event_id or 'push'}"
    )

    data_str = json.dumps(
        {
            "title": title,
            "body": body[:220],
            "event_type": event_type,
            "tag": tag,
            "url": "/",
        },
        ensure_ascii=False,
    )

    sent_ok = 0
    failed_count = 0
    expired_ids: list[Any] = []
    mismatch_ids: list[Any] = []
    for sub in rows:
        sub_info = {
            "endpoint": sub.endpoint,
            "keys": {"p256dh": sub.p256dh, "auth": sub.auth},
        }
        ok, status_code, err = await asyncio.to_thread(
            _send_single_push_sync,
            subscription_info=sub_info,
            data_str=data_str,
            private_key=private_key,
            subject=subject,
        )
        # 对瞬时网络抖动 / 429 / 5xx 自动重试一次，避免关键定时提醒因单次波动丢失
        if not ok and _is_transient_push_failure(status_code):
            await asyncio.sleep(1.0)
            ok, status_code, err = await asyncio.to_thread(
                _send_single_push_sync,
                subscription_info=sub_info,
                data_str=data_str,
                private_key=private_key,
                subject=subject,
            )

        if ok:
            sent_ok += 1
        elif status_code in (404, 410):
            expired_ids.append(sub.id)
            failed_count += 1
        elif status_code == 400 and "vapidpkhashmismatch" in err.lower():
            mismatch_ids.append(sub.id)
            failed_count += 1
            logger.warning(
                "web_push_vapid_mismatch",
                target_user=target_user,
                subscription_id=str(sub.id),
                error=err[:200],
            )
        else:
            failed_count += 1
            logger.warning(
                "web_push_send_failed",
                target_user=target_user,
                status_code=status_code,
                error=err[:200],
            )

    stale_ids = expired_ids + mismatch_ids
    if stale_ids:
        async with AsyncSessionLocal() as session:
            await session.execute(
                delete(PushSubscription).where(PushSubscription.id.in_(stale_ids))
            )
            await session.commit()
        if expired_ids:
            logger.info("web_push_expired_pruned", count=len(expired_ids))
        if mismatch_ids:
            logger.info("web_push_vapid_mismatch_pruned", count=len(mismatch_ids))

    return {
        "sent_count": sent_ok,
        "subscription_count": len(rows),
        "failed_count": failed_count,
        "pruned_count": len(stale_ids),
    }


async def send_web_push_to_user(
    *,
    target_user: str,
    title: str,
    body: str,
    event_type: str = "reminder",
    payload: dict[str, Any] | None = None,
) -> int:
    """向指定用户所有已订阅的手机/浏览器 PWA 端点发送加密 Web Push（支持锁屏/后台弹出）。"""
    report = await send_web_push_with_report(
        target_user=target_user,
        title=title,
        body=body,
        event_type=event_type,
        payload=payload,
    )
    return int(report["sent_count"])
