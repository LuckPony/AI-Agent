from __future__ import annotations

from httpx import AsyncClient

from app.api.routes import health as health_route
from app.core.config import settings


async def test_health_endpoint_ok(client: AsyncClient, monkeypatch) -> None:
    async def fake_ok() -> bool:
        return True

    monkeypatch.setattr(health_route, "check_db_connection", fake_ok)
    monkeypatch.setattr(health_route, "check_redis_connection", fake_ok)
    monkeypatch.setattr(health_route.storage_service, "check_health", fake_ok)

    res = await client.get("/api/health")
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "ok"
    assert data["db_connected"] is True
    assert data["redis_connected"] is True
    assert data["storage_connected"] is True
    assert "X-Request-ID" in res.headers


async def test_login_and_me_flow(client: AsyncClient) -> None:
    bad_res = await client.post(
        "/api/auth/login",
        json={"username": settings.admin_username, "password": "wrong-password"},
    )
    assert bad_res.status_code == 401
    assert "密码错误" in bad_res.json()["detail"]

    # 管理员不可从普通用户入口登录
    blocked_user_portal = await client.post(
        "/api/auth/login",
        json={
            "username": settings.admin_username,
            "password": settings.admin_password,
            "portal": "user",
        },
    )
    assert blocked_user_portal.status_code == 403

    login_res = await client.post(
        "/api/auth/login",
        json={
            "username": settings.admin_username,
            "password": settings.admin_password,
            "portal": "admin",
        },
    )
    assert login_res.status_code == 200
    token = login_res.json()["access_token"]

    me_res = await client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert me_res.status_code == 200
    assert me_res.json()["username"] == settings.admin_username


async def test_events_requires_auth(client: AsyncClient) -> None:
    res = await client.get("/api/events")
    assert res.status_code == 401