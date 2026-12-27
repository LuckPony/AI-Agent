from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from httpx import AsyncClient

from app.core.database import AsyncSessionLocal
from app.core.security import create_access_token, hash_password
from app.repositories.event_repo import EventRepository
from app.repositories.user_repo import UserRepository
from app.services.chat_service import scope_thread_id
from app.services.tenant_integrations import _allows_global_fallback

CST = timezone(timedelta(hours=8))


async def _ensure_regular_user(username: str) -> dict[str, str]:
    async with AsyncSessionLocal() as session:
        repo = UserRepository(session)
        if await repo.get_by_username(username) is None:
            await repo.create_user(
                username=username,
                password_hash=hash_password("UserPass123!"),
                display_name=username,
                role="user",
            )
    token, _ = create_access_token(subject=username, role="user")
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_global_fallback_is_fail_closed_on_empty_owner() -> None:
    assert _allows_global_fallback("") is False
    assert _allows_global_fallback("   ") is False
    assert _allows_global_fallback("random_user@example.com") is False


@pytest.mark.asyncio
async def test_regular_user_cannot_probe_or_launch_host_device(
    client: AsyncClient,
) -> None:
    uname = f"iso_dev_{uuid.uuid4().hex[:8]}@example.com"
    headers = await _ensure_regular_user(uname)

    probe_resp = await client.get("/api/device/probe", headers=headers)
    assert probe_resp.status_code == 503

    launch_resp = await client.post(
        "/api/device/launch",
        json={"app": "sunlogin", "reason": "test"},
        headers=headers,
    )
    assert launch_resp.status_code == 503


@pytest.mark.asyncio
async def test_regular_user_workspace_does_not_leak_local_host_files_or_git(
    client: AsyncClient,
) -> None:
    uname = f"iso_ws_{uuid.uuid4().hex[:8]}@example.com"
    headers = await _ensure_regular_user(uname)

    resp = await client.get("/api/workspace/evidence?since_days=7", headers=headers)
    assert resp.status_code == 200
    items = resp.json()["items"]
    assert all(item["source"] not in {"local_file", "local_git"} for item in items)


@pytest.mark.asyncio
async def test_ssrf_and_repo_injection_blocked_in_integrations(
    client: AsyncClient,
) -> None:
    uname = f"iso_ssrf_{uuid.uuid4().hex[:8]}@example.com"
    headers = await _ensure_regular_user(uname)

    r1 = await client.put(
        "/api/settings/integrations/device_probe",
        json={"config": {"mcp_url": "http://127.0.0.1:8001/mcp"}, "is_enabled": True},
        headers=headers,
    )
    assert r1.status_code == 400

    r2 = await client.put(
        "/api/settings/integrations/device_probe",
        json={"config": {"mcp_url": "http://169.254.169.254/latest/meta-data"}, "is_enabled": True},
        headers=headers,
    )
    assert r2.status_code == 400

    r3 = await client.put(
        "/api/settings/integrations/feishu",
        json={"secret": "http://127.0.0.1:9999/hook", "is_enabled": True},
        headers=headers,
    )
    assert r3.status_code == 400

    r4 = await client.put(
        "/api/settings/integrations/github",
        json={"config": {"repo": "owner/../../user"}, "is_enabled": True},
        headers=headers,
    )
    assert r4.status_code == 400


@pytest.mark.asyncio
async def test_cross_tenant_voice_event_and_reflection_audio_key_blocked(
    client: AsyncClient,
) -> None:
    user_a = f"iso_a_{uuid.uuid4().hex[:8]}@example.com"
    user_b = f"iso_b_{uuid.uuid4().hex[:8]}@example.com"
    await _ensure_regular_user(user_a)
    headers_b = await _ensure_regular_user(user_b)

    start = datetime(2026, 12, 28, 10, 0, tzinfo=CST)
    async with AsyncSessionLocal() as session:
        ev_repo = EventRepository(session)
        ev_a = await ev_repo.create_event(
            owner_username=user_a,
            title="用户A私密日程",
            start_time=start,
            end_time=start + timedelta(hours=1),
        )
        ev_b = await ev_repo.create_event(
            owner_username=user_b,
            title="用户B自己的日程",
            start_time=start,
            end_time=start + timedelta(hours=1),
        )

    # User B 不能把语音绑定到 User A 的 event_id
    voice_resp = await client.post(
        "/api/voice/upload",
        data={"mode": "reflection", "event_id": str(ev_a.id)},
        files={"audio": ("test.webm", b"fake-audio-bytes", "audio/webm")},
        headers=headers_b,
    )
    assert voice_resp.status_code == 404

    # User B 不能在自己的复盘里引用不属于自己的 audio_object_key
    refl_resp = await client.post(
        f"/api/events/{ev_b.id}/reflections",
        json={
            "summary": "尝试越权挂载他人 MinIO 对象",
            "audio_object_key": "chat-images/victim-secret.png",
        },
        headers=headers_b,
    )
    assert refl_resp.status_code == 403


@pytest.mark.asyncio
async def test_cross_tenant_approval_resume_and_thread_scoping(
    client: AsyncClient,
) -> None:
    user_a = f"iso_thr_a_{uuid.uuid4().hex[:8]}@example.com"
    user_b = f"iso_thr_b_{uuid.uuid4().hex[:8]}@example.com"
    await _ensure_regular_user(user_a)
    headers_b = await _ensure_regular_user(user_b)

    assert scope_thread_id(user_a, "thr-123") != scope_thread_id(user_b, "thr-123")

    # User B 尝试恢复一个不属于自己的 thread_id -> 404（无法触达 User A 的检查点）
    resp = await client.post(
        "/api/chat/approvals/resume",
        json={
            "thread_id": f"thr-victim-{uuid.uuid4().hex[:8]}",
            "checkpoint_id": "ckpt-1",
            "decision": "approve_device_action",
        },
        headers=headers_b,
    )
    assert resp.status_code in {403, 404}
