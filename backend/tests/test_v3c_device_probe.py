from __future__ import annotations

from pathlib import Path

import pytest
from httpx import AsyncClient

from app.graph import agent_graph as ag_module
from app.mcp_servers import device_probe_mcp


async def test_launch_whitelisted_app_blocks_non_enum_shell() -> None:
    for bad_app in ("cmd", "powershell", "bash", "rm -rf /", "calc"):
        with pytest.raises(ValueError, match="安全红线拦截"):
            await device_probe_mcp.handle_launch_whitelisted_app(
                app=bad_app,
                reason="越权测试",
            )


async def test_tail_experiment_log_alias_guard_and_oom_detection(
    tmp_path: Path,
    monkeypatch,
) -> None:
    log_file = tmp_path / "rl_train.log"
    log_file.write_text(
        "epoch 1 loss=0.45\nepoch 2 loss=0.31\nRuntimeError: CUDA out of memory.\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(
        device_probe_mcp.settings,
        "device_experiment_logs",
        f"rl_train={log_file}",
    )

    res = await device_probe_mcp.handle_tail_experiment_log(log_alias="rl_train", tail_lines=10)
    assert res["has_error"] is True
    assert "CUDA out of memory" in res["error_summary"]
    assert res["log_alias"] == "rl_train"

    with pytest.raises(ValueError, match="未注册的日志别名"):
        await device_probe_mcp.handle_tail_experiment_log(
            log_alias="../../.env",
            tail_lines=10,
        )


def test_device_probe_and_daily_query_routing_precision() -> None:
    # 跨设备巡检与白名单应用唤起
    for probe_text in [
        "帮我查一下电脑GPU和实验进度",
        "看看训练日志有没有报错",
        "帮我打开向日葵",
        "帮我打开cmd",
    ]:
        assert ag_module._is_device_probe(probe_text) is True

    # 含未来时间的科研日程绝不能被设备巡检劫持
    for future_schedule in [
        "今晚9点检查GPU服务器上强化学习训练loss曲线",
        "服务器运维群：大后天凌晨2点机房例行断电检修，请大家提前保存模型checkpoint。",
    ]:
        assert ag_module._is_device_probe(future_schedule) is False

    # 修复后的自然口语今日查询（含语音末尾标点）
    for query_text in [
        "今天的日程",
        "今天的日程。",
        "今天要做什么？",
        "我今天要做什么。",
        "今天有什么安排",
        "今天待办",
        "今天的安排是什么",
    ]:
        assert ag_module._is_query_schedule(query_text) is True

    # 语音建单“明天要做记录。”绝不能被误判成查询
    assert ag_module._is_query_schedule("明天要做记录。") is False


async def test_device_endpoints_require_jwt(client: AsyncClient) -> None:
    res_probe = await client.get("/api/device/probe")
    assert res_probe.status_code == 401

    res_launch = await client.post(
        "/api/device/launch",
        json={"app": "sunlogin", "reason": "远程协助"},
    )
    assert res_launch.status_code == 401