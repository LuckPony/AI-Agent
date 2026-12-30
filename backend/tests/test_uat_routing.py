from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
from langgraph.checkpoint.memory import MemorySaver

from app.graph import agent_graph as ag_module
from app.services.device_agent_service import plan_device_action

CST = timezone(timedelta(hours=8))


def test_short_confirmations_and_thanks_pruned_without_false_positive() -> None:
    for noise in ["对。", "对", "好", "好的", "是的", "行", "可以", "没错！", "谢谢提醒，辛苦了！"]:
        assert ag_module._NOISE_PATTERNS.search(noise) is not None, noise

    for valid in ["好累啊", "对不起我迟到了", "好的，明天9点开会", "可以帮我查一下今天日程吗"]:
        assert ag_module._NOISE_PATTERNS.search(valid) is None, valid


@pytest.mark.asyncio
async def test_allowed_dirs_question_routes_zero_token(monkeypatch) -> None:
    question = "你现在有权操控哪几个文件夹？"
    assert ag_module._is_device_probe(question) is True

    plan = await plan_device_action(
        question,
        [{"device_id": "d1", "device_name": "Lenovo", "allowed_dirs": [r"D:\Docs"]}],
    )
    assert plan["tool"] == "list_allowed_dirs"
    assert plan["requires_approval"] is False

    fake_session = SimpleNamespace(
        device_id="d1",
        device_name="Lenovo",
        owner_username="alice",
        allowed_dirs=[r"D:\Docs", r"D:\Notes"],
    )

    async def fake_lookup(_h: str, **_kw):
        return None

    async def fake_trace(_state, **_kw):
        return str(uuid4())

    monkeypatch.setattr(ag_module, "_lookup_content_hash", fake_lookup)
    monkeypatch.setattr(ag_module, "_record_trace", fake_trace)
    monkeypatch.setattr(
        ag_module.device_relay,
        "list_online_for_owner",
        lambda _owner: [fake_session],
    )

    graph = ag_module.build_agent_graph(checkpointer=MemorySaver())
    result = await graph.ainvoke(
        {
            "user_text": question,
            "owner_username": "alice",
            "executed_nodes": [],
            "mcp_calls": [],
        },
        config={"configurable": {"thread_id": f"uat-dirs-{uuid4().hex}"}},
    )
    assert result["final_action"] == "device_list_allowed_dirs"
    assert result["total_tokens"] == 0
    assert r"D:\Docs" in result["reply_text"]
    assert r"D:\Notes" in result["reply_text"]


@pytest.mark.asyncio
async def test_ignore_with_time_cue_returns_clarification_question(monkeypatch) -> None:
    async def fake_lookup(_h: str, **_kw):
        return None

    async def fake_trace(_state, **_kw):
        return str(uuid4())

    async def fake_llm(_messages, fast: bool = False):
        _ = fast
        return SimpleNamespace(
            content='{"action":"ignore"}',
            usage_metadata={"input_tokens": 100, "output_tokens": 10, "total_tokens": 110},
        )

    monkeypatch.setattr(ag_module, "_lookup_content_hash", fake_lookup)
    monkeypatch.setattr(ag_module, "_record_trace", fake_trace)
    monkeypatch.setattr(ag_module, "_invoke_llm", fake_llm)

    graph = ag_module.build_agent_graph(checkpointer=MemorySaver())
    result = await graph.ainvoke(
        {
            "user_text": "今天下午6点下班",
            "reference_now_iso": datetime(2026, 12, 30, 17, 4, tzinfo=CST).isoformat(),
            "executed_nodes": [],
        },
        config={"configurable": {"thread_id": f"uat-time-{uuid4().hex}"}},
    )
    assert result["final_action"] == "ignore"
    assert "你是想让我帮你记下" in result["reply_text"]
    assert "提醒我 今天下午6点下班" in result["reply_text"]
