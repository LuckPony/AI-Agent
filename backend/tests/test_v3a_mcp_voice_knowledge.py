from __future__ import annotations

import math
from uuid import uuid4

import pytest
from httpx import AsyncClient
from langgraph.checkpoint.memory import MemorySaver

from app.graph import agent_graph as ag_module
from app.models.knowledge import EMBEDDING_VECTOR_DIM
from app.services import asr_service
from app.services.embedding_service import compute_deterministic_embedding


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)


def test_deterministic_embedding_dimension_and_semantic_ordering() -> None:
    v_query = compute_deterministic_embedding("上次组会导师关于消融实验提了什么问题")
    v_related = compute_deterministic_embedding("导师组会复盘：需要补齐第三章消融实验的基线对比")
    v_unrelated = compute_deterministic_embedding("今天中午去二食堂吃烤鱼买白板笔")

    assert len(v_query) == EMBEDDING_VECTOR_DIM
    assert _cosine(v_query, v_related) > _cosine(v_query, v_unrelated)


def test_knowledge_recall_routing_precision() -> None:
    for recall_text in [
        "上次组会导师提了什么问题？",
        "回忆一下之前答辩的复盘总结",
        "查一下过去实验的遗留问题",
        "检索历史复盘里关于渗透测试的教训",
    ]:
        assert ag_module._is_knowledge_recall(recall_text) is True

    for schedule_text in [
        "明天上午10点和导师开组会，顺便讨论上次遗留问题",
        "下周日晚上7点整理下周工作计划和报销发票",
        "昨天下午3点已经和导师汇报完了",
        "帮我看看明天都有什么安排？",
    ]:
        assert ag_module._is_knowledge_recall(schedule_text) is False


async def test_knowledge_recall_node_records_mcp_trace(monkeypatch) -> None:
    graph = ag_module.build_agent_graph(checkpointer=MemorySaver())

    async def fake_lookup(_h: str):
        return None

    async def fake_search_mcp(query: str, top_k: int = 3):
        _ = (query, top_k)
        return (
            [
                {
                    "reflection_id": str(uuid4()),
                    "event_id": str(uuid4()),
                    "event_title": "导师组会",
                    "summary": "导师要求补齐第三章消融实验并核对 MCP 超时重试上限。",
                    "open_issues": ["补齐单模态基线对比", "补充延迟分布图"],
                    "actual_minutes": 95,
                    "estimated_minutes": 60,
                    "category": "meeting",
                    "score": 0.91,
                    "created_at": "2026-12-25T16:00:00+08:00",
                }
            ],
            {
                "server": "knowledge-mcp",
                "tool": "search_reflections",
                "transport": "inprocess-fallback",
                "status": "ok",
                "duration_ms": 12.3,
                "result_count": 1,
            },
        )

    async def fake_trace(_state, **_kwargs):
        return str(uuid4())

    monkeypatch.setattr(ag_module, "_lookup_content_hash", fake_lookup)
    monkeypatch.setattr(ag_module, "_search_knowledge_via_mcp", fake_search_mcp)
    monkeypatch.setattr(ag_module, "_record_trace", fake_trace)
    monkeypatch.setattr(ag_module.settings, "llm_api_key", "")

    config = {"configurable": {"thread_id": f"test-recall-{uuid4().hex}"}}
    result = await graph.ainvoke(
        {"user_text": "上次组会导师提了什么问题？", "executed_nodes": [], "mcp_calls": []},
        config=config,
    )

    assert result["route_intent"] == "recall_knowledge"
    assert result["final_action"] == "knowledge_recall"
    assert result["executed_nodes"] == [
        "dedup_node",
        "route_node",
        "knowledge_recall_node",
        "reply_node",
    ]
    assert len(result["mcp_calls"]) == 1
    assert result["mcp_calls"][0]["server"] == "knowledge-mcp"
    assert "消融实验" in result["reply_text"]


async def test_v3a_knowledge_and_voice_endpoints_require_jwt(client: AsyncClient) -> None:
    res_search = await client.post("/api/knowledge/search", json={"query": "组会"})
    assert res_search.status_code == 401

    res_voice = await client.post(
        "/api/voice/upload",
        files={"audio": ("test.webm", b"fake-audio", "audio/webm")},
    )
    assert res_voice.status_code == 401


def test_asr_config_prioritizes_env_and_isolates_provider_key(monkeypatch) -> None:
    monkeypatch.setattr(asr_service.settings, "llm_base_url", "https://llm.example.com/v1")
    monkeypatch.setattr(asr_service.settings, "llm_api_key", "sk-llm-secret")
    monkeypatch.setattr(asr_service.settings, "asr_base_url", "https://asr.example.com/v1")
    monkeypatch.setattr(asr_service.settings, "asr_api_key", "sk-asr-secret")
    monkeypatch.setattr(asr_service.settings, "asr_model", "FunAudioLLM/SenseVoiceSmall")

    endpoint, key, model = asr_service.resolve_asr_connection()
    assert endpoint == "https://asr.example.com/v1/audio/transcriptions"
    assert key == "sk-asr-secret"
    assert model == "FunAudioLLM/SenseVoiceSmall"

    monkeypatch.setattr(
        asr_service.settings,
        "asr_base_url",
        "https://asr.example.com/v1/audio/transcriptions",
    )
    endpoint_full, _, _ = asr_service.resolve_asr_connection()
    assert endpoint_full == "https://asr.example.com/v1/audio/transcriptions"

    monkeypatch.setattr(asr_service.settings, "asr_base_url", "https://asr.example.com/v1")
    monkeypatch.setattr(asr_service.settings, "asr_api_key", "")
    with pytest.raises(RuntimeError, match="ASR_API_KEY"):
        asr_service.resolve_asr_connection()