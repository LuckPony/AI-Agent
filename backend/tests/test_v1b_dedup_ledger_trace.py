from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

from httpx import AsyncClient

from app.core.hashing import compute_content_hash, compute_watermark_ratio
from app.graph import agent_graph as ag_module
from app.repositories.ledger_repo import compute_snapshot_diff
from app.schemas.agent_intent import EventAction, ParsedIntentPayload

CST = timezone(timedelta(hours=8))


def test_content_hash_normalizes_whitespace_and_image_bytes() -> None:
    h1 = compute_content_hash("明天上午10点   和导师开组会\n")
    h2 = compute_content_hash("  明天上午10点 和导师开组会")
    h3 = compute_content_hash("后天下午3点交报告")
    assert h1 == h2
    assert h1 != h3

    img = b"\x89PNG\r\nfake-screenshot-bytes"
    assert compute_content_hash("", img) == compute_content_hash("   ", img)
    assert compute_content_hash("", img) != compute_content_hash("", b"other-bytes")


def test_ignore_action_tolerates_null_or_zero_estimated_minutes() -> None:
    p1 = ParsedIntentPayload.model_validate(
        {"action": "ignore", "estimated_minutes": 0, "reason": "闲聊"}
    )
    p2 = ParsedIntentPayload.model_validate(
        {"action": "ignore", "estimated_minutes": None, "reason": "查询"}
    )
    assert p1.action == EventAction.IGNORE
    assert p1.estimated_minutes == 60
    assert p2.estimated_minutes == 60


def test_compute_snapshot_diff_tracks_changes() -> None:
    v1 = {
        "title": "导师组会",
        "start_time": "2026-12-26T10:00:00+08:00",
        "end_time": None,
        "location": "科研楼302",
        "notes": None,
        "status": "pending",
        "authority_level": "high",
        "is_hard_ddl": True,
        "estimated_minutes": 60,
        "actual_minutes": None,
    }
    v2 = {**v1, "location": "线上腾讯会议", "estimated_minutes": 90}
    diff = compute_snapshot_diff(v1, v2)
    assert diff == {
        "location": {"old": "科研楼302", "new": "线上腾讯会议"},
        "estimated_minutes": {"old": 60, "new": 90},
    }


def test_watermark_ratio() -> None:
    assert compute_watermark_ratio(0) == 0.0
    assert compute_watermark_ratio(1024) > 0.0


async def test_dedup_node_short_circuits_without_calling_llm(monkeypatch) -> None:
    existing_event = {
        "id": str(uuid4()),
        "title": "和导师开组会",
        "start_time": "2026-12-26T10:00:00+08:00",
        "end_time": None,
        "location": "科研楼302",
        "source_type": "text",
        "source_text": "明天上午10点和导师开组会",
        "image_object_key": None,
        "image_url": None,
        "notes": None,
        "status": "pending",
        "authority_level": "high",
        "is_hard_ddl": True,
        "estimated_minutes": 60,
        "actual_minutes": None,
        "version": 1,
        "created_at": "2026-12-25T12:00:00+08:00",
        "updated_at": "2026-12-25T12:00:00+08:00",
    }

    async def fake_lookup(_content_hash: str):
        return (2, existing_event)

    llm_called = False

    async def fail_if_called(_messages, fast: bool = False):
        _ = fast
        nonlocal llm_called
        llm_called = True
        raise AssertionError("防重命中后绝不应调用 LLM")

    async def fake_record_trace(_state, **_kwargs):
        return str(uuid4())

    monkeypatch.setattr(ag_module, "_lookup_content_hash", fake_lookup)
    monkeypatch.setattr(ag_module, "_invoke_llm", fail_if_called)
    monkeypatch.setattr(ag_module, "_record_trace", fake_record_trace)

    config = {"configurable": {"thread_id": f"v1b-dedup-{uuid4().hex}"}}
    result = await ag_module.agent_graph.ainvoke(
        {
            "user_text": "明天上午10点和导师开组会",
            "content_hash": compute_content_hash("明天上午10点和导师开组会"),
            "executed_nodes": [],
        },
        config=config,
    )

    assert llm_called is False
    assert result["dedup_hit"] is True
    assert result["dedup_hit_count"] == 2
    assert result["total_tokens"] == 0
    assert result["executed_nodes"] == ["dedup_node", "reply_node"]
    assert "重复" in result["reply_text"]


async def test_validation_error_history_preserved_after_recovery(monkeypatch) -> None:
    now = datetime(2026, 12, 25, 12, 0, 0, tzinfo=CST)
    responses = iter(
        [
            SimpleNamespace(
                content="bad json",
                usage_metadata={"input_tokens": 100, "output_tokens": 10},
            ),
            SimpleNamespace(
                content=json.dumps({"action": "ignore", "reason": "历史事件"}, ensure_ascii=False),
                usage_metadata={"input_tokens": 110, "output_tokens": 15},
            ),
        ]
    )

    async def fake_lookup(_h: str):
        return None

    async def fake_invoke(_messages, fast: bool = False):
        _ = fast
        return next(responses)

    async def fake_record_trace(_state, **_kwargs):
        return str(uuid4())

    monkeypatch.setattr(ag_module, "_lookup_content_hash", fake_lookup)
    monkeypatch.setattr(ag_module, "_invoke_llm", fake_invoke)
    monkeypatch.setattr(ag_module, "_record_trace", fake_record_trace)

    config = {"configurable": {"thread_id": f"v1b-hist-{uuid4().hex}"}}
    result = await ag_module.agent_graph.ainvoke(
        {
            "user_text": "明天提交实验报告但是我先测试自纠历史",
            "content_hash": compute_content_hash("明天提交实验报告但是我先测试自纠历史"),
            "reference_now_iso": now.isoformat(),
            "max_retries": 3,
            "executed_nodes": [],
        },
        config=config,
    )

    assert result["is_valid"] is True
    assert result["retry_count"] == 1
    history = result["validation_error_history"]
    assert len(history) == 1
    assert history[0]["attempt"] == 1
    assert "JSON 语法解析失败" in history[0]["errors"][0]


async def test_traces_endpoint_requires_auth(client: AsyncClient) -> None:
    res = await client.get("/api/traces")
    assert res.status_code == 401