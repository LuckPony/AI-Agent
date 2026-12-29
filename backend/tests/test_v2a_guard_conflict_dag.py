from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command

from app.core.redis_lock import ApprovalIdempotencyError, DistributedApprovalGuard
from app.graph import agent_graph as ag_module
from app.repositories.event_repo import compute_downstream_cascade_from_edges

CST = timezone(timedelta(hours=8))


class FakeRedis:
    """离线测试用 Redis 替身，精确模拟 SET NX / EXISTS / LUA 原子释锁。"""

    def __init__(self) -> None:
        self._store: dict[str, str] = {}

    async def exists(self, key: str) -> int:
        return 1 if key in self._store else 0

    async def set(
        self,
        key: str,
        value: str,
        nx: bool = False,
        ex: int | None = None,
    ) -> bool:
        _ = ex
        if nx and key in self._store:
            return False
        self._store[key] = value
        return True

    async def eval(self, _script: str, _numkeys: int, key: str, token: str) -> int:
        if self._store.get(key) == token:
            del self._store[key]
            return 1
        return 0


async def test_route_node_prunes_noise_chat_zero_tokens(monkeypatch) -> None:
    """闲聊噪音被 route_node 直接剪枝，绝不调用主力 LLM（0 Token）。"""
    graph = ag_module.build_agent_graph(checkpointer=MemorySaver())

    async def fake_lookup(_h: str):
        return None

    async def fail_llm(_messages):
        raise AssertionError("纯闲聊不应调用主力 LLM")

    async def fake_trace(_state, **_kwargs):
        return str(uuid4())

    monkeypatch.setattr(ag_module, "_lookup_content_hash", fake_lookup)
    monkeypatch.setattr(ag_module, "_invoke_llm", fail_llm)
    monkeypatch.setattr(ag_module, "_record_trace", fake_trace)

    config = {"configurable": {"thread_id": f"test-noise-{uuid4().hex}"}}
    result = await graph.ainvoke(
        {"user_text": "谢谢提醒，辛苦了！", "executed_nodes": []},
        config=config,
    )

    assert result["route_intent"] == "noise_chat"
    assert result["total_tokens"] == 0
    assert result["executed_nodes"] == ["dedup_node", "route_node", "reply_node"]


async def test_route_node_routes_query_schedule_to_query_node(monkeypatch) -> None:
    """日程查询意图（如 V1b Case #21）直接路由至 query_node 查库回复，0 Token。"""
    graph = ag_module.build_agent_graph(checkpointer=MemorySaver())

    async def fake_lookup(_h: str):
        return None

    async def fake_query_events(_start, _end):
        return [
            {
                "id": str(uuid4()),
                "title": "导师组会",
                "start_time": "2026-12-26T10:00:00+08:00",
                "location": "科研楼302",
                "status": "pending",
                "authority_level": "high",
            }
        ]

    async def fake_weekly_plan(_now_dt, week_offset: int = 0):
        _ = week_offset
        return None

    async def fake_trace(_state, **_kwargs):
        return str(uuid4())

    monkeypatch.setattr(ag_module, "_lookup_content_hash", fake_lookup)
    monkeypatch.setattr(ag_module, "_query_events_in_range", fake_query_events)
    monkeypatch.setattr(ag_module, "_build_weekly_plan_payload", fake_weekly_plan)
    monkeypatch.setattr(ag_module, "_record_trace", fake_trace)

    config = {"configurable": {"thread_id": f"test-query-{uuid4().hex}"}}
    result = await graph.ainvoke(
        {
            "user_text": "帮我看看明天都有什么安排？",
            "reference_now_iso": datetime(2026, 12, 25, 12, 0, tzinfo=CST).isoformat(),
            "executed_nodes": [],
        },
        config=config,
    )

    assert result["route_intent"] == "query_schedule"
    assert result["total_tokens"] == 0
    assert "导师组会" in result["reply_text"]
    assert result["executed_nodes"] == ["dedup_node", "route_node", "query_node", "reply_node"]


async def test_time_conflict_triggers_interrupt_and_resumes_parallel(monkeypatch) -> None:
    """时间冲突时挂起 interrupt 推送审批卡；用户选 parallel 恢复后成功入库。"""
    graph = ag_module.build_agent_graph(checkpointer=MemorySaver())
    now = datetime(2026, 12, 25, 12, 0, tzinfo=CST)

    async def fake_lookup(_h: str):
        return None

    async def fake_invoke(_messages, fast: bool = False):
        _ = fast
        return SimpleNamespace(
            content=json.dumps(
                {
                    "action": "create",
                    "title": "临时代码评审",
                    "start_time": "2026-12-26T10:30:00+08:00",
                    "end_time": "2026-12-26T11:30:00+08:00",
                    "authority_level": "medium",
                    "is_hard_ddl": False,
                    "estimated_minutes": 60,
                    "depends_on_titles": [],
                    "reason": "新建评审会",
                },
                ensure_ascii=False,
            ),
            usage_metadata={"input_tokens": 200, "output_tokens": 60},
        )

    async def fake_overlaps(_start, _end, exclude_event_id=None):
        _ = exclude_event_id
        return [
            {
                "id": str(uuid4()),
                "title": "导师组会",
                "start_time": "2026-12-26T10:00:00+08:00",
                "end_time": "2026-12-26T11:00:00+08:00",
                "authority_level": "high",
                "status": "pending",
            }
        ]

    async def fake_suggest_slot(_desired_start, _duration_minutes):
        return datetime(2026, 12, 26, 11, 30, tzinfo=CST)

    created_record = {
        "id": str(uuid4()),
        "title": "临时代码评审",
        "start_time": "2026-12-26T10:30:00+08:00",
        "end_time": "2026-12-26T11:30:00+08:00",
        "location": None,
        "source_type": "text",
        "source_text": "明天上午10点半临时代码评审",
        "image_object_key": None,
        "image_url": None,
        "notes": None,
        "status": "pending",
        "authority_level": "medium",
        "is_hard_ddl": False,
        "estimated_minutes": 60,
        "actual_minutes": None,
        "version": 1,
        "created_at": now.isoformat(),
        "updated_at": now.isoformat(),
    }

    async def fake_persist_exec(_state):
        return (created_record, "create", [])

    async def fake_trace(_state, **_kwargs):
        return str(uuid4())

    monkeypatch.setattr(ag_module, "_lookup_content_hash", fake_lookup)
    monkeypatch.setattr(ag_module, "_invoke_llm", fake_invoke)
    monkeypatch.setattr(ag_module, "_find_overlapping_events", fake_overlaps)
    monkeypatch.setattr(ag_module, "_suggest_next_slot", fake_suggest_slot)
    monkeypatch.setattr(ag_module, "_execute_persist", fake_persist_exec)
    monkeypatch.setattr(ag_module, "_record_trace", fake_trace)

    thread_id = f"test-conflict-{uuid4().hex}"
    config = {"configurable": {"thread_id": thread_id}}

    # 第一步：触发挂起 interrupt
    first_result = await graph.ainvoke(
        {
            "user_text": "明天上午10点半临时代码评审",
            "reference_now_iso": now.isoformat(),
            "executed_nodes": [],
        },
        config=config,
    )
    assert "__interrupt__" in first_result
    interrupt_payload = first_result["__interrupt__"][0].value
    assert interrupt_payload["approval_type"] == "time_conflict"
    assert interrupt_payload["conflicts"][0]["title"] == "导师组会"

    # 第二步：用户选择 parallel 恢复状态机
    resumed = await graph.ainvoke(
        Command(resume={"decision": "parallel"}),
        config=config,
    )
    assert resumed["saved_event"]["title"] == "临时代码评审"
    assert "approval_node" in resumed["executed_nodes"]
    assert "persist_node" in resumed["executed_nodes"]


async def test_scope_guard_blocks_high_authority_update(monkeypatch) -> None:
    """高权威日程修改必须经过 Scope Guard 挂起人工审批，禁止直接覆盖。"""
    graph = ag_module.build_agent_graph(checkpointer=MemorySaver())
    now = datetime(2026, 12, 25, 12, 0, tzinfo=CST)

    async def fake_lookup(_h: str):
        return None

    async def fake_invoke(_messages, fast: bool = False):
        _ = fast
        return SimpleNamespace(
            content=json.dumps(
                {
                    "action": "update",
                    "title": "中期答辩",
                    "start_time": "2026-12-28T15:00:00+08:00",
                    "authority_level": "high",
                    "is_hard_ddl": True,
                    "estimated_minutes": 60,
                    "depends_on_titles": [],
                    "reason": "改期中期答辩",
                },
                ensure_ascii=False,
            ),
            usage_metadata={"input_tokens": 180, "output_tokens": 55},
        )

    async def fake_find_target(_title: str):
        return {
            "id": str(uuid4()),
            "title": "中期答辩",
            "start_time": "2026-12-27T15:00:00+08:00",
            "end_time": "2026-12-27T16:00:00+08:00",
            "authority_level": "high",
            "is_hard_ddl": True,
            "estimated_minutes": 60,
            "status": "pending",
        }

    async def fake_downstream(_event_id, _new_end):
        return []

    async def fake_overlaps(_start, _end, exclude_event_id=None):
        _ = exclude_event_id
        return []

    async def fake_trace(_state, **_kwargs):
        return str(uuid4())

    monkeypatch.setattr(ag_module, "_lookup_content_hash", fake_lookup)
    monkeypatch.setattr(ag_module, "_invoke_llm", fake_invoke)
    monkeypatch.setattr(ag_module, "_find_target_event_by_title", fake_find_target)
    monkeypatch.setattr(ag_module, "_find_blocked_downstream", fake_downstream)
    monkeypatch.setattr(ag_module, "_find_overlapping_events", fake_overlaps)
    monkeypatch.setattr(ag_module, "_record_trace", fake_trace)

    config = {"configurable": {"thread_id": f"test-guard-{uuid4().hex}"}}
    result = await graph.ainvoke(
        {
            "user_text": "把中期答辩改到后天下午3点",
            "reference_now_iso": now.isoformat(),
            "executed_nodes": [],
        },
        config=config,
    )

    assert "__interrupt__" in result
    payload = result["__interrupt__"][0].value
    assert payload["approval_type"] == "high_authority_guard"
    assert payload["target_event"]["title"] == "中期答辩"


def test_dag_downstream_cascade_detects_transitive_blocking_and_cycles() -> None:
    """A -> B -> C（且加一条 C -> A 环边）：推迟 A 时准确标红 B 和 C 且不死循环。"""
    id_a, id_b, id_c = str(uuid4()), str(uuid4()), str(uuid4())
    edges = [(id_b, id_a), (id_c, id_b), (id_a, id_c)]
    events_map = {
        id_a: {
            "id": id_a,
            "title": "完成消融实验",
            "start_time": datetime(2026, 12, 26, 10, 0, tzinfo=CST),
            "end_time": datetime(2026, 12, 26, 12, 0, tzinfo=CST),
            "estimated_minutes": 120,
        },
        id_b: {
            "id": id_b,
            "title": "绘制对比图表",
            "start_time": datetime(2026, 12, 26, 13, 0, tzinfo=CST),
            "end_time": datetime(2026, 12, 26, 14, 0, tzinfo=CST),
            "estimated_minutes": 60,
        },
        id_c: {
            "id": id_c,
            "title": "提交答辩PPT",
            "start_time": datetime(2026, 12, 26, 15, 0, tzinfo=CST),
            "end_time": datetime(2026, 12, 26, 16, 0, tzinfo=CST),
            "estimated_minutes": 60,
        },
    }
    # 将 A 推迟到 16:00 结束 -> 下游 B(13:00) 与 C(15:00) 均被因果阻塞
    blocked = compute_downstream_cascade_from_edges(
        root_event_id=id_a,
        new_upstream_end=datetime(2026, 12, 26, 16, 0, tzinfo=CST),
        edges=edges,
        events_by_id=events_map,
    )
    blocked_titles = [item["title"] for item in blocked]
    assert blocked_titles == ["绘制对比图表", "提交答辩PPT"]


async def test_redis_distributed_lock_prevents_double_click() -> None:
    """模拟连点两次审批：并发锁拦截与处理完成后的二次提交拦截。"""
    guard = DistributedApprovalGuard(redis_client=FakeRedis())  # type: ignore[arg-type]
    tid, cid = "thread-1", "ckpt-1"

    async with guard.acquire(tid, cid):
        # 锁持有期间，第二次并发点击立刻被拒
        with pytest.raises(ApprovalIdempotencyError, match="正在处理中"):
            async with guard.acquire(tid, cid):
                pass
        await guard.mark_processed(tid, cid)

    # 释放锁后，再次提交同一 checkpoint_id 仍被幂等拦截
    with pytest.raises(ApprovalIdempotencyError, match="已处理完成"):
        async with guard.acquire(tid, cid):
            pass