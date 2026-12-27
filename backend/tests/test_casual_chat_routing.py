from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

import pytest
from langgraph.checkpoint.memory import MemorySaver

from app.graph import agent_graph as ag_module


@pytest.mark.asyncio
async def test_casual_reminiscing_routes_directly_to_casual_chat_llm(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """用户叙旧、闲聊且不含业务信号时，直连 casual_chat_node 调用轻量 LLM 自然回复。"""
    graph = ag_module.build_agent_graph(checkpointer=MemorySaver())
    llm_calls: list[bool] = []

    async def fake_lookup(_h: str):
        return None

    async def fake_llm(_messages, *, fast: bool = False):
        llm_calls.append(fast)
        return SimpleNamespace(
            content="那段大学通宵的回忆真珍贵呀，偶尔翻出来回味一下挺治愈的！",
            usage_metadata={"input_tokens": 30, "output_tokens": 22, "total_tokens": 52},
        )

    async def fake_trace(_state, **_kwargs):
        return str(uuid4())

    monkeypatch.setattr(ag_module, "_lookup_content_hash", fake_lookup)
    monkeypatch.setattr(ag_module, "_invoke_llm", fake_llm)
    monkeypatch.setattr(ag_module, "_record_trace", fake_trace)
    monkeypatch.setattr(ag_module.settings, "llm_api_key", "test-key")

    cfg = {"configurable": {"thread_id": f"casual-{uuid4().hex[:8]}"}}
    result = await graph.ainvoke(
        {
            "user_text": "今天好累啊，突然想起大学和室友叙旧通宵聊天的日子了",
            "executed_nodes": [],
        },
        config=cfg,
    )

    assert result["route_intent"] == "casual_chat"
    assert result["final_action"] == "casual_chat"
    assert result["executed_nodes"] == ["dedup_node", "route_node", "casual_chat_node", "reply_node"]
    assert llm_calls == [True]
    assert "大学通宵" in result["reply_text"]


@pytest.mark.asyncio
async def test_business_message_with_casual_words_never_enters_casual_chat() -> None:
    """即使句子里带闲聊词（如“你好”“好累”），只要含业务信号就绝不能走 casual_chat_node。"""
    assert ag_module._is_casual_chat("你好，帮我安排明天下午3点开组会") is False
    assert ag_module._is_casual_chat("好累啊，帮我看看今天电脑的显卡和训练日志") is False
    assert ag_module._is_casual_chat("聊聊本周周报怎么写") is False
    assert ag_module._is_casual_chat("想起上次组会导师留的复盘遗留问题") is False
    assert ag_module._is_casual_chat("你好，我今天 GitHub commit 了多少次") is False
    assert ag_module._is_casual_chat("突然想起当年一起去海边看日出的时候") is True
