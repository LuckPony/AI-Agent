from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

from app.core.config import settings
from app.core.crypto import encrypt_secret
from app.services import mcp_client as mcp_mod
from app.services import tenant_integrations as ti_mod


def _patch_fake_integrations(
    monkeypatch: pytest.MonkeyPatch,
    *,
    users: dict[str, SimpleNamespace],
    integrations: dict[tuple[uuid.UUID, str], SimpleNamespace],
) -> None:
    class FakeSessionCM:
        async def __aenter__(self):
            return object()

        async def __aexit__(self, *_args):
            return False

    class FakeUserRepo:
        def __init__(self, _session):
            pass

        async def get_by_username(self, username: str):
            return users.get(username)

    class FakeIntegrationRepo:
        def __init__(self, _session):
            pass

        async def get_by_provider(self, user_id, provider: str):
            return integrations.get((user_id, provider))

        def get_decrypted_secret(self, record):
            from app.repositories.user_repo import IntegrationRepository

            return IntegrationRepository.get_decrypted_secret(self, record)  # type: ignore[arg-type]

    monkeypatch.setattr(ti_mod, "AsyncSessionLocal", lambda: FakeSessionCM())
    monkeypatch.setattr(ti_mod, "UserRepository", FakeUserRepo)
    monkeypatch.setattr(ti_mod, "IntegrationRepository", FakeIntegrationRepo)


@pytest.mark.asyncio
async def test_resolve_user_device_config_strict_isolation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    alice_id = uuid.uuid4()
    bob_id = uuid.uuid4()
    users = {
        "alice@example.com": SimpleNamespace(id=alice_id, username="alice@example.com"),
        "bob@example.com": SimpleNamespace(id=bob_id, username="bob@example.com"),
    }
    integrations = {
        (alice_id, "device_probe"): SimpleNamespace(
            user_id=alice_id,
            provider="device_probe",
            is_enabled=True,
            config_json={
                "mcp_url": "http://100.64.0.10:8004/mcp",
                "device_name": "Alice 4090",
                "default_log_alias": "exp_a",
            },
            encrypted_secret=encrypt_secret("alice-device-secret", aad=f"{alice_id}:device_probe"),
        )
    }
    _patch_fake_integrations(monkeypatch, users=users, integrations=integrations)
    monkeypatch.setattr(settings, "mcp_device_url", "http://127.0.0.1:8004/mcp")
    monkeypatch.setattr(settings, "mcp_auth_token", "global-admin-mcp-token")

    # Alice 拿到自己的 URL / 口令，且禁用本地回退（避免查到云端 103 自己）
    alice_cfg = await ti_mod.resolve_user_device_config("alice@example.com")
    assert alice_cfg["configured"] is True
    assert alice_cfg["mcp_url"] == "http://100.64.0.10:8004/mcp"
    assert alice_cfg["auth_token"] == "alice-device-secret"
    assert alice_cfg["default_log_alias"] == "exp_a"
    assert alice_cfg["allow_local_fallback"] is False

    # Bob 未绑定：绝不得读取 Alice 或管理员全局设备 URL
    bob_cfg = await ti_mod.resolve_user_device_config("bob@example.com")
    assert bob_cfg["configured"] is False
    assert bob_cfg["mcp_url"] == ""
    assert bob_cfg["auth_token"] == ""
    assert bob_cfg["allow_local_fallback"] is False
    assert "尚未" in str(bob_cfg["error"]) or "还没有" in str(bob_cfg["error"])

    # 管理员未落库时允许回退全局 .env
    admin_cfg = await ti_mod.resolve_user_device_config(settings.admin_username)
    assert admin_cfg["configured"] is True
    assert admin_cfg["mcp_url"] == "http://127.0.0.1:8004/mcp"
    assert admin_cfg["auth_token"] == "global-admin-mcp-token"


@pytest.mark.asyncio
async def test_mcp_client_device_probe_no_token_leak_and_no_cloud_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    called_remote: dict[str, object] = {}
    fallback_ran = False

    async def fake_resolve(_owner: str = ""):
        return {
            "configured": True,
            "mcp_url": "http://100.64.0.22:8004/mcp",
            "auth_token": "super-secret-device-tok",
            "device_name": "Lab-PC",
            "default_log_alias": "train",
            "allow_local_fallback": False,
            "error": None,
        }

    async def fake_call_remote(self, *, server_url, tool_name, arguments, auth_token=None):
        called_remote["server_url"] = server_url
        called_remote["tool_name"] = tool_name
        called_remote["arguments"] = arguments
        called_remote["auth_token"] = auth_token
        raise ConnectionError("remote unreachable")

    async def fake_local_fallback():
        nonlocal fallback_ran
        fallback_ran = True
        return {"gpu_summary": "CLOUD-SERVER-GPU"}

    monkeypatch.setattr(mcp_mod, "resolve_user_device_config", fake_resolve)
    monkeypatch.setattr(mcp_mod.MCPToolClient, "_call_remote", fake_call_remote)
    monkeypatch.setattr(mcp_mod, "handle_probe_device_status", fake_local_fallback)

    data, trace = await mcp_mod.mcp_client.probe_device_status(owner_username="alice@example.com")
    assert called_remote["server_url"] == "http://100.64.0.22:8004/mcp"
    assert called_remote["auth_token"] == "super-secret-device-tok"
    assert fallback_ran is False
    assert data == {}
    assert str(trace["status"]).startswith("error:")
    assert "super-secret-device-tok" not in str(trace)


@pytest.mark.asyncio
async def test_resolve_user_notion_token_strict_isolation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    alice_id = uuid.uuid4()
    bob_id = uuid.uuid4()
    users = {
        "alice@example.com": SimpleNamespace(id=alice_id, username="alice@example.com"),
        "bob@example.com": SimpleNamespace(id=bob_id, username="bob@example.com"),
    }
    integrations = {
        (alice_id, "notion"): SimpleNamespace(
            user_id=alice_id,
            provider="notion",
            is_enabled=True,
            config_json={},
            encrypted_secret=encrypt_secret("secret_alice_notion", aad=f"{alice_id}:notion"),
        )
    }
    _patch_fake_integrations(monkeypatch, users=users, integrations=integrations)
    monkeypatch.setattr(settings, "notion_token", "secret_global_admin_notion")

    assert await ti_mod.resolve_user_notion_token("alice@example.com") == "secret_alice_notion"
    assert await ti_mod.resolve_user_notion_token("bob@example.com") == ""
    assert (
        await ti_mod.resolve_user_notion_token(settings.admin_username)
        == "secret_global_admin_notion"
    )
