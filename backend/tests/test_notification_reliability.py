from __future__ import annotations

import base64
import json
import os
import uuid
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi import Response

from app.api.routes import events as events_route
from app.api.routes import schedule as schedule_route
from app.core.calendar_anchor import get_now
from app.schemas.ledger import EventUpdateRequest
from app.services import web_push_service
from app.workers import scheduler


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _make_fake_session(rows):
    deleted_ids: list[object] = []

    class _FakeScalars:
        def all(self):
            return rows

    class _FakeResult:
        def scalars(self):
            return _FakeScalars()

    class _FakeSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def execute(self, stmt):
            sql = str(stmt).lower()
            if sql.startswith("select"):
                return _FakeResult()
            if sql.startswith("delete"):
                for v in stmt.compile().params.values():
                    if isinstance(v, list):
                        deleted_ids.extend(v)
            return None

        async def commit(self):
            return None

    return _FakeSession, deleted_ids


def test_real_pywebpush_encrypts_and_sends_urgency_high(monkeypatch: pytest.MonkeyPatch) -> None:
    """用真实 P-256 订阅密钥验证 pywebpush 加密、VAPID 签名与 Urgency: high 请求头全链路。"""
    sub_priv = ec.generate_private_key(ec.SECP256R1())
    p256dh = _b64url(sub_priv.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint))
    auth = _b64url(os.urandom(16))
    _, vapid_priv = web_push_service.get_vapid_keypair()

    captured: dict[str, object] = {}

    def _fake_post(url, data=None, headers=None, timeout=None):
        captured["url"] = url
        captured["data"] = data
        captured["headers"] = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
        captured["timeout"] = timeout
        return SimpleNamespace(status_code=201, text="", headers={})

    monkeypatch.setattr("pywebpush.requests.post", _fake_post)

    ok, status_code, err = web_push_service._send_single_push_sync(
        subscription_info={
            "endpoint": "https://web.push.apple.com/QTESTENDPOINT123",
            "keys": {"p256dh": p256dh, "auth": auth},
        },
        data_str=json.dumps({"title": "懂事助手测试", "body": "锁屏推送验证"}, ensure_ascii=False),
        private_key=vapid_priv,
        subject="mailto:admin@assistance.mianba.vip",
    )
    assert ok is True, f"push failed: {status_code} {err}"
    assert status_code == 201
    hdrs = captured["headers"]
    assert isinstance(hdrs, dict)
    assert hdrs.get("urgency") == "high"
    assert hdrs.get("ttl") == "3600"
    assert "vapid " in hdrs.get("authorization", "").lower()
    assert hdrs.get("content-encoding") in {"aes128gcm", "aesgcm"}
    assert isinstance(captured["data"], bytes) and len(captured["data"]) > 0


async def test_web_push_retries_transient_503_and_unique_test_tag(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sub = SimpleNamespace(
        id=uuid.uuid4(),
        endpoint="https://push.example/retry",
        p256dh="k",
        auth="a",
    )
    fake_session_cls, _ = _make_fake_session([sub])
    monkeypatch.setattr(web_push_service, "AsyncSessionLocal", lambda: fake_session_cls())
    monkeypatch.setattr(web_push_service, "get_vapid_keypair", lambda: ("pub_1234567890", "priv"))
    monkeypatch.setattr(web_push_service.asyncio, "sleep", AsyncMock())

    attempts = 0
    seen_tags: list[str] = []

    def _flaky_send(*, data_str, **_kwargs):
        nonlocal attempts
        attempts += 1
        seen_tags.append(str(json.loads(data_str).get("tag") or ""))
        if attempts == 1:
            return False, 503, "Service Unavailable"
        return True, 201, ""

    monkeypatch.setattr(web_push_service, "_send_single_push_sync", _flaky_send)

    r1 = await web_push_service.send_web_push_with_report(
        target_user="alice", title="测试", body="1", event_type="test"
    )
    r2 = await web_push_service.send_web_push_with_report(
        target_user="alice", title="测试", body="2", event_type="test"
    )
    assert r1 == {"sent_count": 1, "subscription_count": 1, "failed_count": 0, "pruned_count": 0}
    assert r2["sent_count"] == 1
    assert attempts == 3
    assert seen_tags[0] != seen_tags[-1]
    assert seen_tags[0].startswith("dongshi-test-")


async def test_vapid_endpoint_disables_cache_and_push_test_reports_details(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resp = Response()
    data = await schedule_route.get_push_vapid_public_key(resp)
    assert resp.headers.get("Cache-Control") == "no-store, max-age=0"
    assert data["configured"] is True
    assert isinstance(data["public_key"], str) and len(data["public_key"]) >= 40

    monkeypatch.setattr(
        schedule_route,
        "send_web_push_with_report",
        AsyncMock(
            return_value={
                "sent_count": 1,
                "subscription_count": 2,
                "failed_count": 1,
                "pruned_count": 1,
            }
        ),
    )
    result = await schedule_route.test_web_push(current_user="alice")
    assert result["sent_count"] == 1
    assert result["subscription_count"] == 2
    assert result["pruned_count"] == 1
    assert "private" not in str(result).lower()


async def test_update_event_resets_reminder_and_briefing_on_reschedule(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = get_now()
    ev = SimpleNamespace(
        id=uuid.uuid4(),
        owner_username="alice",
        title="组会",
        start_time=now + timedelta(minutes=30),
        end_time=now + timedelta(minutes=90),
        location=None,
        notes=None,
        source_type="text",
        source_text=None,
        image_object_key=None,
        status="pending",
        authority_level="low",
        is_hard_ddl=False,
        estimated_minutes=60,
        actual_minutes=None,
        probe_log_alias=None,
        reminder_sent_at=now - timedelta(minutes=5),
        briefing_sent_at=now - timedelta(minutes=10),
        version=1,
        created_at=now,
        updated_at=now,
    )
    captured_updates: dict[str, object] = {}

    class _FakeEventRepo:
        def __init__(self, _session):
            pass

        async def get_by_id(self, *_args, **_kwargs):
            return ev

        async def update_event_fields(self, _ev, updates):
            captured_updates.update(updates)
            for k, v in updates.items():
                setattr(_ev, k, v)
            return _ev

    class _FakeLedgerRepo:
        def __init__(self, _session):
            pass

        async def append_version(self, **_kwargs):
            return None

    monkeypatch.setattr(events_route, "EventRepository", _FakeEventRepo)
    monkeypatch.setattr(events_route, "LedgerRepository", _FakeLedgerRepo)

    new_start = now + timedelta(hours=3)
    await events_route.update_event(
        event_id=ev.id,
        payload=EventUpdateRequest(start_time=new_start),
        force_approved=False,
        session=AsyncMock(),
        current_user="alice",
    )
    assert captured_updates["start_time"] == new_start
    assert captured_updates["reminder_sent_at"] is None
    assert captured_updates["briefing_sent_at"] is None


async def test_scheduler_uses_accurate_lead_time_and_warns_when_web_push_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = get_now()
    ev_10m = SimpleNamespace(
        id=uuid.uuid4(),
        owner_username="alice",
        title="签到",
        start_time=now + timedelta(minutes=10),
        end_time=now + timedelta(minutes=25),
        location="教学楼",
        notes=None,
        source_type="text",
        source_text=None,
        image_object_key=None,
        status="pending",
        authority_level="low",
        is_hard_ddl=False,
        estimated_minutes=15,
        actual_minutes=None,
        probe_log_alias=None,
        reminder_sent_at=None,
        briefing_sent_at=None,
        version=1,
        created_at=now,
        updated_at=now,
    )
    ev_1m = SimpleNamespace(**{**ev_10m.__dict__, "id": uuid.uuid4(), "title": "下车", "start_time": now + timedelta(seconds=50)})
    dispatched: list[dict[str, object]] = []
    warnings: list[str] = []

    class _FakeSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

    class _FakeRepo:
        def __init__(self, _session):
            pass

        async def list_upcoming_for_reminder(self, *_args, **_kwargs):
            return [ev_10m, ev_1m]

        async def mark_reminder_sent(self, ev, sent_at):
            ev.reminder_sent_at = sent_at

    async def _fake_dispatch(**kwargs):
        dispatched.append(kwargs)
        return {"RedisSSENotifier": True, "WebPushNotifier": False}

    monkeypatch.setattr(scheduler, "AsyncSessionLocal", lambda: _FakeSession())
    monkeypatch.setattr(scheduler, "EventRepository", _FakeRepo)
    monkeypatch.setattr(scheduler.notifier, "dispatch", _fake_dispatch)
    monkeypatch.setattr(scheduler.logger, "warning", lambda event, **_kw: warnings.append(event))

    count = await scheduler.scan_upcoming_reminders()
    assert count == 2
    assert dispatched[0]["title"] == "提前10分钟提醒：签到"
    assert dispatched[1]["title"] == "即将开始提醒：下车"
    assert "reminder_web_push_not_delivered" in warnings
