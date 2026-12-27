from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy import delete

from app.core.captcha import create_captcha
from app.core.crypto import decrypt_secret, encrypt_secret, mask_secret
from app.core.database import AsyncSessionLocal
from app.core.hashing import compute_content_hash
from app.models.event import Event
from app.models.ledger import ContentHashRecord
from app.models.user import User
from app.repositories.event_repo import EventRepository
from app.repositories.ledger_repo import ContentHashRepository

CST = timezone(timedelta(hours=8))


def test_aes_gcm_roundtrip_and_aad_tamper_protection() -> None:
    aad_alice = "user-alice:github"
    aad_bob = "user-bob:github"
    secret = "ghp_super_secret_token_9f2a"

    blob = encrypt_secret(secret, aad=aad_alice)
    assert blob.startswith("v1:")
    assert secret not in blob
    assert decrypt_secret(blob, aad=aad_alice) == secret

    # 跨租户挪用密文必须校验失败
    with pytest.raises(ValueError, match="AAD"):
        decrypt_secret(blob, aad=aad_bob)

    assert mask_secret(secret) == "ghp_****9f2a"
    assert mask_secret("short") == "****"
    assert mask_secret("") is None


@pytest.mark.asyncio
async def test_multi_tenant_isolation_integrations_and_pairing(client: AsyncClient) -> None:
    suffix = uuid.uuid4().hex[:6]
    alice_name = f"alice_{suffix}@example.com"
    bob_name = f"bob_{suffix}@example.com"
    reg_headers = {"X-Real-IP": f"test-tenant-{suffix}"}

    try:
        # 1. 注册两个独立租户（先签发一次性图形验证码）
        cap_a_id, _, _, cap_a_code = await create_captcha()
        r_a = await client.post(
            "/api/auth/register",
            headers=reg_headers,
            json={
                "email": alice_name,
                "password": "123456",
                "display_name": "Alice空间",
                "captcha_id": cap_a_id,
                "captcha_code": cap_a_code,
            },
        )
        assert r_a.status_code == 201
        tok_a = r_a.json()["access_token"]
        assert r_a.json()["role"] == "user"
        headers_a = {"Authorization": f"Bearer {tok_a}"}

        cap_b_id, _, _, cap_b_code = await create_captcha()
        r_b = await client.post(
            "/api/auth/register",
            headers=reg_headers,
            json={
                "email": bob_name,
                "password": "654321",
                "display_name": "",
                "captcha_id": cap_b_id,
                "captcha_code": cap_b_code,
            },
        )
        assert r_b.status_code == 201
        bob_data = r_b.json()
        assert bob_data["display_name"].startswith("懂事助手")
        assert len(bob_data["display_name"]) == len("懂事助手") + 6
        tok_b = bob_data["access_token"]
        headers_b = {"Authorization": f"Bearer {tok_b}"}

        # 1.1 普通用户可用纯数字密码登录用户端，但严禁从管理员后台入口登录
        user_login_ok = await client.post(
            "/api/auth/login",
            json={"username": alice_name, "password": "123456", "portal": "user"},
        )
        assert user_login_ok.status_code == 200
        user_admin_blocked = await client.post(
            "/api/auth/login",
            json={"username": alice_name, "password": "123456", "portal": "admin"},
        )
        assert user_admin_blocked.status_code == 403

        # 2. 写入 Alice 的日程与防重哈希，验证 Bob 完全不可见且跨租户不可改
        same_hash = compute_content_hash(f"phase-a-shared-text-{suffix}")
        async with AsyncSessionLocal() as session:
            ev_repo = EventRepository(session)
            h_repo = ContentHashRepository(session)
            ev_a = await ev_repo.create_event(
                owner_username=alice_name,
                title="Alice 机密组会",
                start_time=datetime(2026, 12, 29, 10, 0, tzinfo=CST),
                end_time=datetime(2026, 12, 29, 11, 0, tzinfo=CST),
                authority_level="medium",
                estimated_minutes=60,
            )
            await h_repo.register_hash(
                owner_username=alice_name,
                content_hash=same_hash,
                source_type="text",
                event_id=ev_a.id,
                raw_preview="Alice 机密组会",
            )
            # Bob 查同一 hash 不应命中 Alice 的防重记录
            assert await h_repo.find_and_touch(same_hash, owner_username=bob_name) is None
            assert await h_repo.find_and_touch(same_hash, owner_username=alice_name) is not None

        list_a = await client.get("/api/events", headers=headers_a)
        list_b = await client.get("/api/events", headers=headers_b)
        assert list_a.status_code == 200 and list_b.status_code == 200
        assert any(e["title"] == "Alice 机密组会" for e in list_a.json()["events"])
        assert all(e["title"] != "Alice 机密组会" for e in list_b.json()["events"])

        # Bob 尝试篡改 Alice 的日程或查看账本必须 404
        cross_patch = await client.patch(
            f"/api/events/{ev_a.id}",
            json={"title": "越权修改"},
            headers=headers_b,
        )
        cross_ledger = await client.get(f"/api/events/{ev_a.id}/ledger", headers=headers_b)
        assert cross_patch.status_code == 404
        assert cross_ledger.status_code == 404

        # 3. Write-Only 加密集成配置：保存后永不回传明文
        raw_gh_token = "ghp_1234567890abcdef_xyz9"
        put_res = await client.put(
            "/api/settings/integrations/github",
            json={
                "config": {"repo": "alice/my-agent"},
                "secret": raw_gh_token,
                "is_enabled": True,
            },
            headers=headers_a,
        )
        assert put_res.status_code == 200
        put_data = put_res.json()
        assert put_data["configured"] is True
        assert put_data["has_secret"] is True
        assert put_data["secret_mask"] == "ghp_****xyz9"
        assert raw_gh_token not in put_res.text

        # Bob 的 GitHub 仍为未配置
        bob_prof = await client.get("/api/settings/profile", headers=headers_b)
        bob_gh = next(i for i in bob_prof.json()["integrations"] if i["provider"] == "github")
        assert bob_gh["configured"] is False

        # 4. 一次性电脑端配对链接：首次换取成功，第二次必须失效
        pair_res = await client.post("/api/settings/pairing-code", headers=headers_a)
        assert pair_res.status_code == 200
        code = pair_res.json()["code"]
        assert f"/setup/desktop?code={code}" == pair_res.json()["setup_path"]

        ex_ok = await client.post("/api/auth/pair-exchange", json={"code": code})
        assert ex_ok.status_code == 200
        assert ex_ok.json()["username"] == alice_name

        ex_reuse = await client.post("/api/auth/pair-exchange", json={"code": code})
        assert ex_reuse.status_code == 401
    finally:
        async with AsyncSessionLocal() as session:
            await session.execute(
                delete(ContentHashRecord).where(
                    ContentHashRecord.owner_username.in_([alice_name, bob_name])
                )
            )
            await session.execute(
                delete(Event).where(Event.owner_username.in_([alice_name, bob_name]))
            )
            await session.execute(
                delete(User).where(User.username.in_([alice_name, bob_name]))
            )
            await session.commit()


@pytest.mark.asyncio
async def test_register_password_policy_and_captcha_guard(client: AsyncClient) -> None:
    # 1. 获取图形验证码接口返回 SVG Data URL 且不暴露答案
    cap_res = await client.get("/api/auth/captcha")
    assert cap_res.status_code == 200
    cap_data = cap_res.json()
    assert cap_data["captcha_id"]
    assert str(cap_data["image_data_url"]).startswith("data:image/svg+xml;base64,")
    assert "code" not in cap_data

    # 2. 非法邮箱、短密码 / 空密码 / 含空格均必须被 422 拦截
    cap_id, _, _, cap_code = await create_captcha()
    bad_email_res = await client.post(
        "/api/auth/register",
        json={
            "email": "not-an-email",
            "password": "123456",
            "captcha_id": cap_id,
            "captcha_code": cap_code,
        },
    )
    assert bad_email_res.status_code == 422

    weak_passwords = ["", "      ", "12345", "ab 1234"]
    for bad_pw in weak_passwords:
        bad_res = await client.post(
            "/api/auth/register",
            json={
                "email": f"weak_{uuid.uuid4().hex[:6]}@example.com",
                "password": bad_pw,
                "captcha_id": cap_id,
                "captcha_code": cap_code,
            },
        )
        assert bad_res.status_code == 422, f"expected 422 for {bad_pw!r}, got {bad_res.status_code}"

    # 3. 验证码错误返回 400，且同一 captcha_id 在错误尝试后立即作废（防重放爆破）
    one_id, _, _, one_code = await create_captcha()
    wrong_code = "ZZZZ" if one_code != "ZZZZ" else "YYYY"
    guard_suffix = uuid.uuid4().hex[:6]
    guard_headers = {"X-Real-IP": f"test-guard-{guard_suffix}"}
    uname = f"guard_{guard_suffix}@example.com"
    first_try = await client.post(
        "/api/auth/register",
        headers=guard_headers,
        json={
            "email": uname,
            "password": "123456",
            "captcha_id": one_id,
            "captcha_code": wrong_code,
        },
    )
    assert first_try.status_code == 400

    replay_try = await client.post(
        "/api/auth/register",
        headers=guard_headers,
        json={
            "email": uname,
            "password": "123456",
            "captcha_id": one_id,
            "captcha_code": one_code,
        },
    )
    assert replay_try.status_code == 400
