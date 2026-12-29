from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import jwt
import pytest
from fastapi import HTTPException

from app.core.config import settings
from app.core.llm_errors import classify_llm_error
from app.services import web_push_service
from app.services.chat_service import _drive_graph_stream
from app.services.device_agent_service import (
    build_temp_file_download_token,
    parse_temp_file_download_token,
)


class _DummyApiError(Exception):
    def __init__(self, message: str, status_code: int) -> None:
        super().__init__(message)
        self.status_code = status_code


def test_classify_llm_error_friendly_messages() -> None:
    msg_402 = classify_llm_error(_DummyApiError("Insufficient Balance", 402))
    assert msg_402 is not None and "余额不足" in msg_402

    msg_401 = classify_llm_error(_DummyApiError("Incorrect API key", 401))
    assert msg_401 is not None and "密钥无效" in msg_401

    msg_429 = classify_llm_error(_DummyApiError("Rate limit reached", 429))
    assert msg_429 is not None and "频繁" in msg_429

    msg_timeout = classify_llm_error(TimeoutError("request timed out"))
    assert msg_timeout is not None and "超时" in msg_timeout

    assert classify_llm_error(RuntimeError("some random bug")) is None


async def test_drive_graph_stream_masks_raw_402_and_unknown_errors() -> None:
    class _FailingGraph:
        async def astream(self, *_args, **_kwargs):
            if False:  # pragma: no cover
                yield {}
            raise _DummyApiError("Error code: 402 - Insufficient Balance (secret-req)", 402)

    frames = [
        f
        async for f in _drive_graph_stream(
            _FailingGraph(), {"user_text": "hi"}, "alice::t1", "t1"
        )
    ]
    joined = "".join(frames)
    assert "event: error" in joined
    assert "余额不足" in joined
    assert "secret-req" not in joined

    class _BoomGraph:
        async def astream(self, *_args, **_kwargs):
            if False:  # pragma: no cover
                yield {}
            raise RuntimeError("secret-internal-dsn://pass@db")

    boom_frames = [
        f
        async for f in _drive_graph_stream(
            _BoomGraph(), {"user_text": "hi"}, "alice::t2", "t2"
        )
    ]
    boom_joined = "".join(boom_frames)
    assert "event: error" in boom_joined
    assert "secret-internal-dsn" not in boom_joined
    assert "小问题" in boom_joined


def test_parse_temp_file_download_token_enforces_owner_prefix_and_sanitizes() -> None:
    alice_hash = hashlib.sha256(b"alice").hexdigest()[:16]
    bob_hash = hashlib.sha256(b"bob").hexdigest()[:16]

    valid = build_temp_file_download_token(
        object_key=f"tmp-files/{alice_hash}/abc.pdf",
        filename='report\r\n"../../evil.pdf',
        mime_type="application/pdf",
        owner_username="alice",
        expires_minutes=15,
    )
    meta = parse_temp_file_download_token(valid)
    assert meta is not None
    assert meta["owner"] == "alice"
    assert "\r" not in meta["filename"]
    assert "\n" not in meta["filename"]
    assert "/" not in meta["filename"]
    assert '"' not in meta["filename"]

    # Cross-tenant key mismatch must be rejected
    cross = build_temp_file_download_token(
        object_key=f"tmp-files/{bob_hash}/abc.pdf",
        filename="secret.pdf",
        mime_type="application/pdf",
        owner_username="alice",
    )
    assert parse_temp_file_download_token(cross) is None

    # Path traversal and wrong purpose must be rejected
    traversal = build_temp_file_download_token(
        object_key=f"tmp-files/{alice_hash}/../{bob_hash}/abc.pdf",
        filename="secret.pdf",
        mime_type="application/pdf",
        owner_username="alice",
    )
    assert parse_temp_file_download_token(traversal) is None

    wrong_purpose = jwt.encode(
        {
            "purpose": "other",
            "owner": "alice",
            "key": f"tmp-files/{alice_hash}/abc.pdf",
            "exp": int((datetime.now(UTC) + timedelta(minutes=5)).timestamp()),
        },
        settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
    )
    assert parse_temp_file_download_token(wrong_purpose) is None

    expired = build_temp_file_download_token(
        object_key=f"tmp-files/{alice_hash}/abc.pdf",
        filename="doc.pdf",
        mime_type="application/pdf",
        owner_username="alice",
        expires_minutes=-1,
    )
    assert parse_temp_file_download_token(expired) is None


async def test_web_push_prunes_vapid_mismatch_and_gone(monkeypatch: pytest.MonkeyPatch) -> None:
    sub_ok = SimpleNamespace(
        id=uuid.uuid4(), endpoint="https://push.example/ok", p256dh="k1", auth="a1"
    )
    sub_mismatch = SimpleNamespace(
        id=uuid.uuid4(), endpoint="https://push.example/old", p256dh="k2", auth="a2"
    )
    sub_gone = SimpleNamespace(
        id=uuid.uuid4(), endpoint="https://push.example/gone", p256dh="k3", auth="a3"
    )
    deleted_ids: list[object] = []

    class _FakeScalars:
        def __init__(self, rows):
            self._rows = rows

        def all(self):
            return self._rows

    class _FakeResult:
        def __init__(self, rows):
            self._rows = rows

        def scalars(self):
            return _FakeScalars(self._rows)

    class _FakeSession:
        def __init__(self):
            self.committed = False

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def execute(self, stmt):
            sql = str(stmt).lower()
            if sql.startswith("select"):
                return _FakeResult([sub_ok, sub_mismatch, sub_gone])
            if sql.startswith("delete"):
                params = stmt.compile().params
                for v in params.values():
                    if isinstance(v, list):
                        deleted_ids.extend(v)
                return None
            return None

        async def commit(self):
            self.committed = True

    monkeypatch.setattr(web_push_service, "AsyncSessionLocal", lambda: _FakeSession())
    monkeypatch.setattr(web_push_service, "get_vapid_keypair", lambda: ("pub", "priv"))

    def _fake_send(*, subscription_info, **_kwargs):
        ep = subscription_info["endpoint"]
        if ep.endswith("/ok"):
            return True, 201, ""
        if ep.endswith("/old"):
            return False, 400, 'WebPushException: {"reason":"VapidPkHashMismatch"}'
        return False, 410, "Gone"

    monkeypatch.setattr(web_push_service, "_send_single_push_sync", _fake_send)

    sent = await web_push_service.send_web_push_to_user(
        target_user="alice",
        title="提醒",
        body="测试",
    )
    assert sent == 1
    assert sub_mismatch.id in deleted_ids
    assert sub_gone.id in deleted_ids
    assert sub_ok.id not in deleted_ids


async def test_apply_capacity_plan_a_blocks_high_authority(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.api.routes import analytics as analytics_route
    from app.schemas.analytics import ApplyPlanAItem, ApplyPlanARequest

    high_ev = SimpleNamespace(
        id=uuid.uuid4(),
        title="导师答辩",
        authority_level="high",
        is_hard_ddl=False,
    )

    class _FakeEventRepo:
        def __init__(self, _session):
            pass

        async def get_by_id(self, *_args, **_kwargs):
            return high_ev

    monkeypatch.setattr(analytics_route, "EventRepository", _FakeEventRepo)
    monkeypatch.setattr(analytics_route, "LedgerRepository", lambda _s: AsyncMock())

    req = ApplyPlanARequest(
        target_date="2026-12-30",
        items=[
            ApplyPlanAItem(
                event_id=high_ev.id,
                suggested_start_time="2026-12-31T10:00:00+08:00",
                suggested_end_time="2026-12-31T11:00:00+08:00",
            )
        ],
    )
    with pytest.raises(HTTPException) as exc_info:
        await analytics_route.apply_capacity_plan_a(req, session=AsyncMock(), current_user="alice")
    assert exc_info.value.status_code == 403
