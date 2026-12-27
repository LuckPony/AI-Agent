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


@pytest.mark.asyncio
async def test_feishu_and_sse_notifier_tenant_isolation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import json

    from app.core import notifier as notifier_mod

    sent_urls: list[str] = []

    class FakeResp:
        status_code = 200

    class FakeHttpClient:
        def __init__(self, timeout: float = 8.0):
            _ = timeout

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return False

        async def post(self, url: str, json=None):
            _ = json
            sent_urls.append(url)
            return FakeResp()

    async def fake_resolve_feishu(owner: str = "") -> str:
        if owner == "alice@example.com":
            return "https://open.feishu.cn/open-apis/bot/v2/hook/alice"
        return ""

    monkeypatch.setattr(notifier_mod, "resolve_user_feishu_webhook", fake_resolve_feishu)
    monkeypatch.setattr(notifier_mod.httpx, "AsyncClient", FakeHttpClient)
    monkeypatch.setattr(settings, "feishu_webhook_url", "https://open.feishu.cn/global-admin")

    feishu = notifier_mod.FeishuWebhookNotifier()
    assert (
        await feishu.send(
            event_type="reminder",
            title="t",
            body="b",
            target_user="alice@example.com",
        )
        is True
    )
    assert sent_urls == ["https://open.feishu.cn/open-apis/bot/v2/hook/alice"]

    assert (
        await feishu.send(
            event_type="reminder",
            title="t",
            body="b",
            target_user="bob@example.com",
        )
        is False
    )
    assert len(sent_urls) == 1

    # RedisSSENotifier 必须将 target_user 写入发布消息
    published: list[dict[str, object]] = []

    class FakeRedis:
        async def publish(self, _channel: str, message: str):
            published.append(json.loads(message))

    monkeypatch.setattr(notifier_mod, "get_redis", lambda: FakeRedis())
    sse = notifier_mod.RedisSSENotifier()
    assert (
        await sse.send(
            event_type="reminder",
            title="hello",
            body="world",
            target_user="alice@example.com",
        )
        is True
    )
    assert published[0]["target_user"] == "alice@example.com"


@pytest.mark.asyncio
async def test_nightly_rollover_groups_by_owner(monkeypatch: pytest.MonkeyPatch) -> None:
    from datetime import UTC, datetime

    from app.workers import scheduler as sched_mod

    now = datetime.now(UTC)

    def mk_event(owner: str, title: str):
        return SimpleNamespace(
            id=uuid.uuid4(),
            owner_username=owner,
            title=title,
            start_time=now,
            end_time=now,
            location=None,
            source_type="text",
            source_text=None,
            image_object_key=None,
            notes=None,
            status="pending",
            authority_level="medium",
            is_hard_ddl=False,
            estimated_minutes=60,
            actual_minutes=None,
            probe_log_alias=None,
            version=1,
            created_at=now,
            updated_at=now,
        )

    all_rows = [
        mk_event("alice@example.com", "Alice Task 1"),
        mk_event("bob@example.com", "Bob Task 1"),
    ]

    class FakeSessionCM:
        async def __aenter__(self):
            return object()

        async def __aexit__(self, *_args):
            return False

    class FakeEventRepo:
        def __init__(self, _session):
            pass

        async def list_today_unfinished(self, _start, _end, owner_username=None):
            if owner_username is None:
                return all_rows
            return [r for r in all_rows if r.owner_username == owner_username]

    dispatched: list[tuple[str | None, list[str]]] = []

    async def fake_dispatch(*, event_type, title, body, payload=None, target_user=None):
        _ = (event_type, title, body)
        evs = (payload or {}).get("events") or []
        dispatched.append((target_user, [str(e["title"]) for e in evs]))
        return {}

    monkeypatch.setattr(sched_mod, "AsyncSessionLocal", lambda: FakeSessionCM())
    monkeypatch.setattr(sched_mod, "EventRepository", FakeEventRepo)
    monkeypatch.setattr(sched_mod.notifier, "dispatch", fake_dispatch)

    res = await sched_mod.trigger_nightly_rollover()
    assert res["dispatched_users"] == 2
    assert ("alice@example.com", ["Alice Task 1"]) in dispatched
    assert ("bob@example.com", ["Bob Task 1"]) in dispatched


@pytest.mark.asyncio
async def test_mcp_calendar_and_knowledge_forward_owner_username(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.mcp_servers import calendar_ledger_mcp as cal_mcp
    from app.mcp_servers import knowledge_mcp as kn_mcp

    seen_cal: list[str | None] = []
    seen_kn: list[str | None] = []

    class FakeSessionCM:
        async def __aenter__(self):
            return object()

        async def __aexit__(self, *_args):
            return False

    class FakeEventRepo:
        def __init__(self, _session):
            pass

        async def list_events_in_range(self, _s, _e, owner_username=None):
            seen_cal.append(owner_username)
            return []

        async def list_unscheduled_active(self, limit=30, owner_username=None):
            _ = limit
            seen_cal.append(owner_username)
            return []

    class FakeReflRepo:
        def __init__(self, _session):
            pass

        async def search_semantic(self, *, owner_username=None, **_kwargs):
            seen_kn.append(owner_username)
            return []

    async def fake_embed(_text: str):
        return [0.0, 0.0], "mock"

    monkeypatch.setattr(cal_mcp, "AsyncSessionLocal", lambda: FakeSessionCM())
    monkeypatch.setattr(cal_mcp, "EventRepository", FakeEventRepo)
    await cal_mcp.handle_get_weekly_plan(week_offset=0, owner_username="alice@example.com")
    assert seen_cal == ["alice@example.com", "alice@example.com"]

    monkeypatch.setattr(kn_mcp, "AsyncSessionLocal", lambda: FakeSessionCM())
    monkeypatch.setattr(kn_mcp, "ReflectionRepository", FakeReflRepo)
    monkeypatch.setattr(kn_mcp, "embed_text", fake_embed)
    await kn_mcp.handle_search_reflections(query="答辩", owner_username="alice@example.com")
    assert seen_kn == ["alice@example.com"]
