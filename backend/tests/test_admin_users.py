from __future__ import annotations

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import delete

from app.core.captcha import create_captcha
from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.models.user import User


@pytest.mark.asyncio
async def test_admin_user_management_and_reset_password(client: AsyncClient) -> None:
    suffix = uuid.uuid4().hex[:6]
    email = f"member_{suffix}@example.com"
    old_pw = "888888"

    try:
        # 1. 注册一个普通用户（不填 display_name，验证自动生成「懂事助手×××」）
        cap_id, _, _, cap_code = await create_captcha()
        reg_res = await client.post(
            "/api/auth/register",
            headers={"X-Real-IP": f"test-admin-{suffix}"},
            json={
                "email": email,
                "password": old_pw,
                "display_name": "",
                "captcha_id": cap_id,
                "captcha_code": cap_code,
            },
        )
        assert reg_res.status_code == 201
        user_token = reg_res.json()["access_token"]
        user_display = reg_res.json()["display_name"]
        assert user_display.startswith("懂事助手")
        user_headers = {"Authorization": f"Bearer {user_token}"}

        # 2. 普通用户无权调用管理员人员管理接口（必须 403）
        forbidden_list = await client.get("/api/admin/users", headers=user_headers)
        assert forbidden_list.status_code == 403
        forbidden_reset = await client.post(
            f"/api/admin/users/{uuid.uuid4()}/reset-password",
            headers=user_headers,
        )
        assert forbidden_reset.status_code == 403

        # 3. 管理员从后台入口登录并查看用户列表
        admin_login = await client.post(
            "/api/auth/login",
            json={
                "username": settings.admin_username,
                "password": settings.admin_password,
                "portal": "admin",
            },
        )
        assert admin_login.status_code == 200
        admin_headers = {"Authorization": f"Bearer {admin_login.json()['access_token']}"}

        list_res = await client.get("/api/admin/users", headers=admin_headers)
        assert list_res.status_code == 200
        users = list_res.json()["users"]
        target = next((u for u in users if u["username"] == email), None)
        assert target is not None
        assert target["display_name"] == user_display
        assert target["role"] == "user"

        # 4. 管理员一键重置密码为 123456
        reset_res = await client.post(
            f"/api/admin/users/{target['id']}/reset-password",
            headers=admin_headers,
        )
        assert reset_res.status_code == 200
        assert reset_res.json()["default_password"] == "123456"

        # 5. 旧密码登录失败（401），新密码 123456 登录成功（200）
        old_login = await client.post(
            "/api/auth/login",
            json={"username": email, "password": old_pw, "portal": "user"},
        )
        assert old_login.status_code == 401

        new_login = await client.post(
            "/api/auth/login",
            json={"username": email, "password": "123456", "portal": "user"},
        )
        assert new_login.status_code == 200
    finally:
        async with AsyncSessionLocal() as session:
            await session.execute(delete(User).where(User.username == email))
            await session.commit()
