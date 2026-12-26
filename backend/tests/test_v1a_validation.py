from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

from app.core.calendar_anchor import build_anchored_calendar_table
from app.graph import agent_graph as ag_module
from app.schemas.agent_intent import (
    AuthorityLevel,
    EventAction,
    ParsedIntentPayload,
    validate_intent_semantics,
)

CST = timezone(timedelta(hours=8))


def test_anchored_calendar_table_cross_year() -> None:
    now = datetime(2026, 12, 24, 22, 16, 0, tzinfo=CST)
    table = build_anchored_calendar_table(now)
    assert "2026-12-24（周四）" in table
    assert "明天 = 2026-12-25（周五）" in table
    assert "下周一=2026-12-28" in table
    assert "下周五=2027-01-01" in table
    assert "下周日=2027-01-03" in table


def test_semantic_validation_blocks_past_event() -> None:
    now = datetime(2026, 12, 24, 22, 16, 0, tzinfo=CST)
    payload = ParsedIntentPayload(
        action=EventAction.CREATE,
        title="和导师汇报",
        start_time=datetime(2026, 12, 23, 15, 0, 0, tzinfo=CST),
    )
    errors = validate_intent_semantics(payload, now=now)
    assert len(errors) == 1
    assert "禁止创建早于当前时间的日程" in errors[0]


def test_semantic_validation_blocks_invalid_time_range() -> None:
    now = datetime(2026, 12, 24, 22, 16, 0, tzinfo=CST)
    payload = ParsedIntentPayload(
        action=EventAction.CREATE,
        title="组会",
        start_time=datetime(2026, 12, 25, 14, 0, 0, tzinfo=CST),
        end_time=datetime(2026, 12, 25, 13, 0, 0, tzinfo=CST),
    )
    errors = validate_intent_semantics(payload, now=now)
    assert any("必须严格晚于" in e for e in errors)


def test_semantic_validation_allows_vague_future_task_and_ignore() -> None:
    now = datetime(2026, 12, 24, 22, 16, 0, tzinfo=CST)
    vague = ParsedIntentPayload(
        action=EventAction.CREATE,
        title="整理报销单",
        start_time=None,
        authority_level=AuthorityLevel.LOW,
    )
    assert validate_intent_semantics(vague, now=now) == []

    ignored = ParsedIntentPayload(
        action=EventAction.IGNORE,
        reason="属于已完成的过去事件",
    )
    assert validate_intent_semantics(ignored, now=now) == []


def test_deadline_only_end_time_backfills_start_time() -> None:
    now = datetime(2026, 12, 25, 17, 0, 0, tzinfo=CST)
    future_ddl = ParsedIntentPayload(
        action=EventAction.CREATE,
        title="开题报告定稿上传",
        start_time=None,
        end_time=datetime(2026, 12, 27, 17, 0, 0, tzinfo=CST),
        is_hard_ddl=True,
    )
    assert future_ddl.start_time == datetime(2026, 12, 27, 17, 0, 0, tzinfo=CST)
    assert future_ddl.end_time is None
    assert validate_intent_semantics(future_ddl, now=now) == []

    past_ddl = ParsedIntentPayload(
        action=EventAction.CREATE,
        title="昨天截止的任务",
        start_time=None,
        end_time=datetime(2026, 12, 24, 17, 0, 0, tzinfo=CST),
        is_hard_ddl=True,
    )
    assert past_ddl.start_time == datetime(2026, 12, 24, 17, 0, 0, tzinfo=CST)
    errors = validate_intent_semantics(past_ddl, now=now)
    assert len(errors) == 1
    assert "禁止创建早于当前时间的日程" in errors[0]


async def test_self_correction_loop_recovers_after_two_failures(monkeypatch) -> None:
    now = datetime(2026, 12, 24, 22, 16, 0, tzinfo=CST)
    responses = iter(
        [
            SimpleNamespace(
                content="这不是合法JSON",
                usage_metadata={"input_tokens": 100, "output_tokens": 10},
            ),
            SimpleNamespace(
                content=json.dumps(
                    {
                        "action": "create",
                        "title": "检查训练曲线",
                        "start_time": "2026-12-24T21:00:00+08:00",
                    },
                    ensure_ascii=False,
                ),
                usage_metadata={"input_tokens": 120, "output_tokens": 30},
            ),
            SimpleNamespace(
                content=json.dumps(
                    {
                        "action": "ignore",
                        "title": None,
                        "start_time": None,
                        "reason": "今晚9点已过，不自动建单",
                    },
                    ensure_ascii=False,
                ),
                usage_metadata={"input_tokens": 130, "output_tokens": 25},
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

    config = {"configurable": {"thread_id": f"v1a-recover-{uuid4().hex}"}}
    result = await ag_module.agent_graph.ainvoke(
        {
            "user_text": "今晚9点检查GPU服务器上强化学习训练loss曲线",
            "reference_now_iso": now.isoformat(),
            "max_retries": 3,
            "executed_nodes": [],
        },
        config=config,
    )

    assert result["is_valid"] is True
    assert result["retry_count"] == 2
    assert result["saved_event"] is None
    assert result["validated_intent"]["action"] == "ignore"
    assert result["executed_nodes"] == [
        "dedup_node",
        "route_node",
        "parse_node",
        "validate_node",
        "parse_node",
        "validate_node",
        "parse_node",
        "validate_node",
        "guard_and_conflict_node",
        "persist_node",
        "reply_node",
    ]


async def test_self_correction_exhausted_degrades_safely(monkeypatch) -> None:
    now = datetime(2026, 12, 24, 22, 16, 0, tzinfo=CST)

    async def fake_lookup(_h: str):
        return None

    async def always_bad(_messages, fast: bool = False):
        _ = fast
        return SimpleNamespace(
            content=json.dumps({"action": "create", "title": ""}),
            usage_metadata={"input_tokens": 80, "output_tokens": 10},
        )

    async def fake_record_trace(_state, **_kwargs):
        return str(uuid4())

    persist_called = False

    async def fake_persist(_state):
        nonlocal persist_called
        persist_called = True
        return (None, "ignore", [])

    monkeypatch.setattr(ag_module, "_lookup_content_hash", fake_lookup)
    monkeypatch.setattr(ag_module, "_invoke_llm", always_bad)
    monkeypatch.setattr(ag_module, "_record_trace", fake_record_trace)
    monkeypatch.setattr(ag_module, "_execute_persist", fake_persist)

    config = {"configurable": {"thread_id": f"v1a-exhaust-{uuid4().hex}"}}
    result = await ag_module.agent_graph.ainvoke(
        {
            "user_text": "明天测试异常输入",
            "reference_now_iso": now.isoformat(),
            "max_retries": 3,
            "executed_nodes": [],
        },
        config=config,
    )

    assert result["is_valid"] is False
    assert result["retry_count"] == 3
    assert persist_called is False
    assert "persist_node" not in result["executed_nodes"]
    assert "暂时没有帮你记下来" in result["reply_text"]