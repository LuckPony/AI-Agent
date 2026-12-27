from __future__ import annotations

import uuid

import pytest
from langgraph.checkpoint.memory import MemorySaver

from app.graph import agent_graph


def test_is_workspace_query_precision() -> None:
    assert agent_graph._is_workspace_query("我现在绑定github了吗")
    assert agent_graph._is_workspace_query("GitHub 绑定状态是什么")
    assert agent_graph._is_workspace_query("我今天commit了多少次")
    assert agent_graph._is_workspace_query("本周提交了多少代码")
    assert agent_graph._is_workspace_query("今天提交了几次代码？")

    # 不得误杀未来建单语句
    assert not agent_graph._is_workspace_query("明天下午3点提交代码")
    assert not agent_graph._is_workspace_query("下周五提醒我提交周报和代码")


@pytest.mark.asyncio
async def test_workspace_query_graph_unbound_and_bound(monkeypatch) -> None:
    async def fake_unbound(owner_username: str, query_text: str) -> dict:
        assert owner_username == "alice@example.com"
        return {
            "bound": False,
            "scope": "status",
            "since_label": "今天",
            "github_login": "",
            "repo": "",
            "commit_count": 0,
            "commits": [],
            "error": None,
        }

    async def fake_no_hash(_content_hash: str, owner_username: str | None = None):
        return None

    async def fake_trace(*_args, **_kwargs):
        return "trace-test"

    monkeypatch.setattr(agent_graph, "_lookup_content_hash", fake_no_hash)
    monkeypatch.setattr(agent_graph, "_record_trace", fake_trace)
    monkeypatch.setattr(agent_graph, "_query_user_github_workspace", fake_unbound)

    graph = agent_graph.build_agent_graph(checkpointer=MemorySaver())
    res_unbound = await graph.ainvoke(
        {
            "request_id": uuid.uuid4().hex,
            "thread_id": uuid.uuid4().hex,
            "owner_username": "alice@example.com",
            "user_text": "我现在绑定github了吗",
        },
        config={"configurable": {"thread_id": uuid.uuid4().hex}},
    )
    assert res_unbound["final_action"] == "workspace_query"
    assert res_unbound["total_tokens"] == 0
    assert "还没有绑定 GitHub" in res_unbound["reply_text"]

    async def fake_bound_status(owner_username: str, query_text: str) -> dict:
        return {
            "bound": True,
            "scope": "status",
            "since_label": "今天",
            "github_login": "octocat",
            "repo": "octocat/demo",
            "commit_count": 0,
            "commits": [],
            "error": None,
        }

    monkeypatch.setattr(agent_graph, "_query_user_github_workspace", fake_bound_status)
    res_status = await graph.ainvoke(
        {
            "request_id": uuid.uuid4().hex,
            "thread_id": uuid.uuid4().hex,
            "owner_username": "alice@example.com",
            "user_text": "我绑定github了吗",
        },
        config={"configurable": {"thread_id": uuid.uuid4().hex}},
    )
    assert res_status["final_action"] == "workspace_query"
    assert "@octocat" in res_status["reply_text"]
    assert "octocat/demo" in res_status["reply_text"]

    async def fake_bound_commits(owner_username: str, query_text: str) -> dict:
        return {
            "bound": True,
            "scope": "today",
            "since_label": "今天",
            "github_login": "octocat",
            "repo": "octocat/demo",
            "commit_count": 2,
            "commits": [
                {"sha": "a1b2c3d", "message": "fix: github binding badge", "repo": "octocat/demo"},
                {"sha": "e4f5g6h", "message": "feat: add user reset password", "repo": "octocat/demo"},
            ],
            "error": None,
        }

    monkeypatch.setattr(agent_graph, "_query_user_github_workspace", fake_bound_commits)
    res_commits = await graph.ainvoke(
        {
            "request_id": uuid.uuid4().hex,
            "thread_id": uuid.uuid4().hex,
            "owner_username": "alice@example.com",
            "user_text": "我今天commit了多少次",
        },
        config={"configurable": {"thread_id": uuid.uuid4().hex}},
    )
    assert res_commits["final_action"] == "workspace_query"
    assert res_commits["total_tokens"] == 0
    assert "**2** 次 commit" in res_commits["reply_text"]
    assert "a1b2c3d" in res_commits["reply_text"]
