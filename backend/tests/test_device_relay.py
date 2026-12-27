from __future__ import annotations

import asyncio
import uuid
from typing import Any

import pytest
from httpx import AsyncClient
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command

from app.core.security import create_access_token
from app.graph import agent_graph as ag_module
from app.services import device_agent_service as das_module
from app.services.device_relay import DeviceOfflineError, DeviceRelayManager


class _FakeWebSocket:
    def __init__(self, handler) -> None:
        self._handler = handler
        self.closed = False
        self.close_code: int | None = None
        self.sent_frames: list[dict[str, Any]] = []

    async def send_json(self, payload: dict[str, Any]) -> None:
        self.sent_frames.append(payload)
        if payload.get("type") == "rpc_request":
            asyncio.create_task(self._handler(payload))

    async def close(self, code: int = 1000, reason: str = "") -> None:
        _ = reason
        self.closed = True
        self.close_code = code


def _make_user_headers(prefix: str) -> tuple[str, dict[str, str]]:
    username = f"{prefix}_{uuid.uuid4().hex[:8]}"
    token, _ = create_access_token(username)
    return username, {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_device_pair_lifecycle_and_tenant_isolation(client: AsyncClient) -> None:
    alice, alice_headers = _make_user_headers("alice_dev")
    _bob, bob_headers = _make_user_headers("bob_dev")

    # 1. 电脑端发起配对
    init_res = await client.post(
        "/api/devices/pair/init",
        json={"device_name": "Alice实验室电脑", "hostname": "LAB-4090", "os_info": "Windows 11"},
    )
    assert init_res.status_code == 200
    init_data = init_res.json()
    code = init_data["code"]
    poll_secret = init_data["poll_secret"]
    assert f"/pair?code={code}" in init_data["verify_url"]

    # 2. 审批前轮询为 pending
    poll1 = await client.post(
        "/api/devices/pair/poll",
        json={"code": code, "poll_secret": poll_secret},
    )
    assert poll1.status_code == 200
    assert poll1.json()["status"] == "pending"
    assert poll1.json()["device_token"] is None

    # 3. Alice 在网页确认绑定
    info_res = await client.get(f"/api/devices/pair/{code}", headers=alice_headers)
    assert info_res.status_code == 200
    assert info_res.json()["hostname"] == "LAB-4090"

    approve_res = await client.post(
        "/api/devices/pair/approve",
        headers=alice_headers,
        json={"code": code, "device_name": "实验室4090主机"},
    )
    assert approve_res.status_code == 200
    device_id = approve_res.json()["device_id"]

    # 4. 电脑端一次性领取 token，再次轮询不再返回明文
    poll2 = await client.post(
        "/api/devices/pair/poll",
        json={"code": code, "poll_secret": poll_secret},
    )
    assert poll2.status_code == 200
    p2 = poll2.json()
    assert p2["status"] == "approved"
    assert p2["owner_username"] == alice
    assert p2["device_token"].startswith("agt_")

    poll3 = await client.post(
        "/api/devices/pair/poll",
        json={"code": code, "poll_secret": poll_secret},
    )
    assert poll3.status_code == 200
    assert poll3.json()["status"] == "claimed"
    assert poll3.json()["device_token"] is None

    # 5. 租户严格隔离：Bob 看不到也不能改名或吊销 Alice 的电脑
    bob_list = await client.get("/api/devices", headers=bob_headers)
    assert bob_list.status_code == 200
    assert all(d["id"] != device_id for d in bob_list.json()["devices"])

    bob_rename = await client.patch(
        f"/api/devices/{device_id}",
        headers=bob_headers,
        json={"device_name": "被越权改名"},
    )
    assert bob_rename.status_code == 404

    bob_revoke = await client.delete(f"/api/devices/{device_id}", headers=bob_headers)
    assert bob_revoke.status_code == 404

    # 6. Alice 自己可以改名和吊销
    alice_rename = await client.patch(
        f"/api/devices/{device_id}",
        headers=alice_headers,
        json={"device_name": "宿舍主力机"},
    )
    assert alice_rename.status_code == 200
    assert alice_rename.json()["device_name"] == "宿舍主力机"

    alice_del = await client.delete(f"/api/devices/{device_id}", headers=alice_headers)
    assert alice_del.status_code == 204


@pytest.mark.asyncio
async def test_device_relay_rpc_roundtrip_and_revoke() -> None:
    relay = DeviceRelayManager()
    dev_id = str(uuid.uuid4())

    async def responder(req: dict[str, Any]) -> None:
        relay.handle_incoming_message(
            dev_id,
            {
                "type": "rpc_response",
                "request_id": req["request_id"],
                "ok": True,
                "data": {"entries": [{"name": "train.log", "type": "file", "size_bytes": 1024}]},
            },
        )

    fake_ws = _FakeWebSocket(responder)
    await relay.register_connection(
        device_id=dev_id,
        owner_username="alice",
        device_name="实验室PC",
        websocket=fake_ws,  # type: ignore[arg-type]
        allowed_dirs=[r"D:\Experiments"],
    )

    res = await relay.invoke_rpc(
        owner_username="alice",
        tool="list_dir",
        args={"path": ""},
        device_id=dev_id,
    )
    assert res["ok"] is True
    assert res["data"]["entries"][0]["name"] == "train.log"

    # 跨租户调用直接拒绝（找不到归属设备）
    with pytest.raises(DeviceOfflineError):
        await relay.invoke_rpc(owner_username="bob", tool="list_dir", args={}, device_id=dev_id)

    await relay.disconnect_device(dev_id)
    assert fake_ws.closed is True
    assert fake_ws.close_code == 4003
    assert relay.is_online(dev_id) is False


@pytest.mark.asyncio
async def test_device_file_mutation_forces_langgraph_approval_interrupt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    relay = DeviceRelayManager()
    dev_id = str(uuid.uuid4())
    executed_tools: list[str] = []

    async def responder(req: dict[str, Any]) -> None:
        executed_tools.append(str(req["tool"]))
        relay.handle_incoming_message(
            dev_id,
            {
                "type": "rpc_response",
                "request_id": req["request_id"],
                "ok": True,
                "data": {
                    "original_path": r"D:\Experiments\old.log",
                    "trashed_to": r"D:\Experiments\.chief_trash\old.log",
                },
            },
        )

    fake_ws = _FakeWebSocket(responder)
    await relay.register_connection(
        device_id=dev_id,
        owner_username="alice",
        device_name="实验室PC",
        websocket=fake_ws,  # type: ignore[arg-type]
        allowed_dirs=[r"D:\Experiments"],
    )

    async def fake_lookup(_h: str):
        return None

    async def fake_plan(_text: str, _devices: list[dict[str, Any]]):
        return das_module.enforce_device_plan_policy(
            {
                "tool": "trash_file",
                "args": {"path": "old.log"},
                "summary": "将 old.log 移入可恢复回收区",
            }
        )

    async def fake_trace(*_args, **_kwargs):
        return "trace-dev-approve"

    monkeypatch.setattr(ag_module, "device_relay", relay)
    monkeypatch.setattr(das_module, "device_relay", relay)
    monkeypatch.setattr(ag_module, "_lookup_content_hash", fake_lookup)
    monkeypatch.setattr(ag_module, "plan_device_action", fake_plan)
    monkeypatch.setattr(ag_module, "_record_trace", fake_trace)

    graph = ag_module.build_agent_graph(checkpointer=MemorySaver())
    cfg = {"configurable": {"thread_id": f"dev-approve-{uuid.uuid4().hex[:6]}"}}

    first = await graph.ainvoke(
        {
            "owner_username": "alice",
            "user_text": "把电脑授权目录里的 old.log 删掉",
            "executed_nodes": [],
            "mcp_calls": [],
        },
        config=cfg,
    )
    assert "__interrupt__" in first
    assert executed_tools == []  # 审批前绝不执行！

    resumed = await graph.ainvoke(
        Command(resume={"decision": "approve_device_action"}),
        config=cfg,
    )
    assert executed_tools == ["trash_file"]
    assert "回收区" in resumed["reply_text"]