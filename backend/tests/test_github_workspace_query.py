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


@pytest.mark.asyncio
async def test_resolve_user_github_credentials_strict_tenant_isolation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace

    from app.core.config import settings
    from app.core.crypto import encrypt_secret
    from app.services import github_query_service as gh_mod

    alice_id = uuid.uuid4()
    bob_id = uuid.uuid4()
    alice_email = "alice@example.com"
    bob_email = "bob@example.com"
    alice_token = "gho_alice_private_token_12345"

    users = {
        alice_email: SimpleNamespace(id=alice_id, username=alice_email),
        bob_email: SimpleNamespace(id=bob_id, username=bob_email),
    }
    integrations = {
        (alice_id, "github"): SimpleNamespace(
            user_id=alice_id,
            provider="github",
            is_enabled=True,
            config_json={"auth_mode": "oauth", "github_login": "alice-gh", "repo": "alice/lab"},
            encrypted_secret=encrypt_secret(alice_token, aad=f"{alice_id}:github"),
        )
    }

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

    monkeypatch.setattr(settings, "github_token", "ghp_global_admin_token_99999")
    monkeypatch.setattr(settings, "github_default_repo", "admin-org/private-repo")
    monkeypatch.setattr(gh_mod, "AsyncSessionLocal", lambda: FakeSessionCM())
    monkeypatch.setattr(gh_mod, "UserRepository", FakeUserRepo)
    monkeypatch.setattr(gh_mod, "IntegrationRepository", FakeIntegrationRepo)

    # Alice 读取自己解密后的 Token / repo / login
    alice_creds = await gh_mod.resolve_user_github_credentials(alice_email)
    assert alice_creds["configured"] is True
    assert alice_creds["token"] == alice_token
    assert alice_creds["repo"] == "alice/lab"
    assert alice_creds["github_login"] == "alice-gh"

    # Bob 未绑定：既不读 Alice 的 Token，也不回退管理员全局 .env 凭据
    bob_creds = await gh_mod.resolve_user_github_credentials(bob_email)
    assert bob_creds["configured"] is False
    assert bob_creds["token"] == ""
    assert bob_creds["repo"] == ""
    assert bob_creds["github_login"] == ""

    # 管理员未落库时允许回退全局 .env 配置
    admin_creds = await gh_mod.resolve_user_github_credentials(settings.admin_username)
    assert admin_creds["configured"] is True
    assert admin_creds["token"] == "ghp_global_admin_token_99999"
    assert admin_creds["repo"] == "admin-org/private-repo"


@pytest.mark.asyncio
async def test_fetch_github_evidence_for_user_repo_and_oauth_events(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from datetime import UTC, datetime

    import httpx

    from app.services import github_query_service as gh_mod

    recorded_requests: list[tuple[str, dict[str, str]]] = []

    class FakeResponse:
        def __init__(self, status_code: int, data):
            self.status_code = status_code
            self._data = data

        @property
        def is_success(self) -> bool:
            return 200 <= self.status_code < 300

        def json(self):
            return self._data

        def raise_for_status(self) -> None:
            if self.status_code >= 400:
                raise httpx.HTTPStatusError(
                    "err",
                    request=httpx.Request("GET", "https://api.github.com"),
                    response=httpx.Response(self.status_code),
                )

    class FakeAsyncClient:
        def __init__(self, timeout: float = 10.0, headers: dict[str, str] | None = None):
            _ = timeout
            self._headers = dict(headers or {})

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return False

        async def get(self, url: str, params=None):
            _ = params
            recorded_requests.append((url, self._headers))
            if "/repos/alice/lab/commits" in url:
                return FakeResponse(
                    200,
                    [
                        {
                            "sha": "1234567890abcdef",
                            "html_url": "https://github.com/alice/lab/commit/1234567890",
                            "commit": {
                                "message": "feat: add repo commit feed\n\nmore detail",
                                "author": {"date": datetime.now(UTC).isoformat()},
                            },
                        }
                    ],
                )
            if "/users/alice-gh/events" in url:
                return FakeResponse(
                    200,
                    [
                        {
                            "type": "PushEvent",
                            "created_at": datetime.now(UTC).isoformat(),
                            "repo": {"name": "alice-gh/paper-code"},
                            "payload": {
                                "commits": [
                                    {
                                        "sha": "abcdef1234567890",
                                        "message": "fix: update loss curve",
                                    }
                                ]
                            },
                        }
                    ],
                )
            return FakeResponse(404, {})

    monkeypatch.setattr(gh_mod.httpx, "AsyncClient", FakeAsyncClient)

    # 1) 未绑定用户：0 次外部 HTTP 调用
    async def fake_unbound(_owner: str = "", requested_repo: str = ""):
        _ = requested_repo
        return {
            "configured": False,
            "token": "",
            "repo": "",
            "github_login": "",
            "decrypt_error": None,
        }

    monkeypatch.setattr(gh_mod, "resolve_user_github_credentials", fake_unbound)
    res_unbound = await gh_mod.fetch_github_evidence_for_user(owner_username="bob@example.com")
    assert res_unbound["items"] == []
    assert "尚未绑定 GitHub" in res_unbound["note"]
    assert recorded_requests == []

    # 2) 已配仓库：携带个人 Bearer Token 请求 /repos/{repo}/commits
    async def fake_repo_creds(_owner: str = "", requested_repo: str = ""):
        _ = requested_repo
        return {
            "configured": True,
            "token": "gho_alice_repo_tok",
            "repo": "alice/lab",
            "github_login": "alice-gh",
            "decrypt_error": None,
        }

    monkeypatch.setattr(gh_mod, "resolve_user_github_credentials", fake_repo_creds)
    res_repo = await gh_mod.fetch_github_evidence_for_user(owner_username="alice@example.com")
    assert len(res_repo["items"]) == 1
    assert res_repo["items"][0]["source"] == "github"
    assert "[alice/lab] feat: add repo commit feed" == res_repo["items"][0]["title"]
    assert recorded_requests[-1][1].get("Authorization") == "Bearer gho_alice_repo_tok"

    # 3) 仅 OAuth 未填仓库：回退 /users/{login}/events 提取 PushEvent
    async def fake_oauth_only(_owner: str = "", requested_repo: str = ""):
        _ = requested_repo
        return {
            "configured": True,
            "token": "gho_alice_oauth_tok",
            "repo": "",
            "github_login": "alice-gh",
            "decrypt_error": None,
        }

    monkeypatch.setattr(gh_mod, "resolve_user_github_credentials", fake_oauth_only)
    res_ev = await gh_mod.fetch_github_evidence_for_user(owner_username="alice@example.com")
    assert len(res_ev["items"]) == 1
    assert res_ev["items"][0]["source"] == "github"
    assert "[alice-gh/paper-code] fix: update loss curve" == res_ev["items"][0]["title"]
    assert "/users/alice-gh/events" in recorded_requests[-1][0]


@pytest.mark.asyncio
async def test_weekly_report_briefing_and_evidence_use_user_github(
    client,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from datetime import datetime, timedelta, timezone
    from types import SimpleNamespace

    from app.api.routes import workspace as workspace_route
    from app.core.security import create_access_token
    from app.services import analytics_service, briefing_service
    from app.services.mcp_client import mcp_client

    cst = timezone(timedelta(hours=8))
    alice_email = "alice-flow@example.com"
    recorded_owners: list[str] = []

    fake_ev = SimpleNamespace(
        id=uuid.uuid4(),
        owner_username=alice_email,
        title="周四进度汇报",
        start_time=datetime.now(cst) + timedelta(hours=1),
        end_time=datetime.now(cst) + timedelta(hours=2),
        location="实验室 301",
        status="pending",
        authority_level="high",
        is_hard_ddl=False,
        estimated_minutes=60,
        actual_minutes=None,
    )

    class FakeSessionCM:
        async def __aenter__(self):
            return object()

        async def __aexit__(self, *_args):
            return False

    class FakeUserRepo:
        def __init__(self, _session):
            pass

        async def get_by_username(self, _username: str):
            return SimpleNamespace(daily_capacity_minutes=480)

    class FakeEventRepo:
        def __init__(self, _session):
            pass

        async def list_events_in_range(self, *_args, **_kwargs):
            return [fake_ev]

        async def list_events(self, *_args, **_kwargs):
            return [fake_ev]

        async def get_by_id(self, event_id, owner_username=None):
            _ = owner_username
            return fake_ev if event_id == fake_ev.id else None

    class FakeWorkspaceRepo:
        def __init__(self, _session):
            pass

        async def list_recent(self, *_args, **_kwargs):
            return []

        async def list_by_event(self, _event_id):
            return []

    async def fake_has_binding(owner: str) -> bool:
        return owner == alice_email

    async def fake_resolve_creds(owner: str = "", requested_repo: str = ""):
        _ = requested_repo
        if owner == alice_email:
            return {
                "configured": True,
                "token": "gho_alice_oauth_only_token",
                "repo": "",
                "github_login": "alice-gh",
                "decrypt_error": None,
            }
        return {
            "configured": False,
            "token": "",
            "repo": "",
            "github_login": "",
            "decrypt_error": None,
        }

    async def fake_fetch_github(
        *,
        repo: str = "",
        since_days: int = 7,
        max_items: int = 15,
        owner_username: str = "",
    ):
        _ = (repo, since_days, max_items)
        recorded_owners.append(owner_username)
        return (
            {
                "source": "github",
                "items": [
                    {
                        "source": "github",
                        "ref_id": "alice/lab@1234567890",
                        "title": "[alice/lab] feat: tenant github report wiring",
                        "summary": "tenant scoped commit",
                        "url": "https://github.com/alice/lab/commit/1234567890",
                        "updated_at": datetime.now(cst).isoformat(),
                    }
                ],
            },
            {
                "server": "workspace-mcp",
                "tool": "fetch_github_commits",
                "transport": "mock",
                "status": "ok",
                "duration_ms": 1.0,
                "result_count": 1,
            },
        )

    async def fake_scan_docs(*, since_days: int = 7, max_items: int = 10):
        _ = (since_days, max_items)
        return (
            {"source": "local_file", "items": []},
            {
                "server": "workspace-mcp",
                "tool": "scan_local_docs",
                "transport": "mock",
                "status": "ok",
                "duration_ms": 1.0,
                "result_count": 0,
            },
        )

    async def fake_search_reflections(
        *,
        query: str,
        top_k: int = 2,
        owner_username: str | None = None,
    ):
        _ = (query, top_k, owner_username)
        return (
            [],
            {
                "server": "knowledge-mcp",
                "tool": "search_reflections",
                "transport": "mock",
                "status": "ok",
                "duration_ms": 1.0,
                "result_count": 0,
            },
        )

    async def fake_get_ledger(*, event_id: str):
        _ = event_id
        return (
            [],
            {
                "server": "calendar-ledger-mcp",
                "tool": "get_event_ledger",
                "transport": "mock",
                "status": "ok",
                "duration_ms": 1.0,
                "result_count": 0,
            },
        )

    monkeypatch.setattr(analytics_service, "AsyncSessionLocal", lambda: FakeSessionCM())
    monkeypatch.setattr(analytics_service, "UserRepository", FakeUserRepo)
    monkeypatch.setattr(analytics_service, "EventRepository", FakeEventRepo)
    monkeypatch.setattr(analytics_service, "WorkspaceLinkRepository", FakeWorkspaceRepo)
    monkeypatch.setattr(analytics_service, "has_user_github_binding", fake_has_binding)

    monkeypatch.setattr(briefing_service, "AsyncSessionLocal", lambda: FakeSessionCM())
    monkeypatch.setattr(briefing_service, "EventRepository", FakeEventRepo)
    monkeypatch.setattr(briefing_service, "WorkspaceLinkRepository", FakeWorkspaceRepo)
    monkeypatch.setattr(briefing_service, "has_user_github_binding", fake_has_binding)
    monkeypatch.setattr(briefing_service.settings, "llm_api_key", "")

    monkeypatch.setattr(workspace_route, "resolve_user_github_credentials", fake_resolve_creds)

    async def fake_notion_token(_owner: str = "") -> str:
        return ""

    monkeypatch.setattr(workspace_route, "resolve_user_notion_token", fake_notion_token)

    monkeypatch.setattr(mcp_client, "fetch_github_commits", fake_fetch_github)
    monkeypatch.setattr(mcp_client, "scan_local_docs", fake_scan_docs)
    monkeypatch.setattr(mcp_client, "search_reflections", fake_search_reflections)
    monkeypatch.setattr(mcp_client, "get_event_ledger", fake_get_ledger)

    # 1) 自动周报使用 Alice 绑定的 GitHub
    report = await analytics_service.generate_weekly_report(
        use_llm=False,
        owner_username=alice_email,
    )
    assert "[github]" in report.report_markdown
    assert "tenant github report wiring" in report.report_markdown

    # 2) 会前简报使用日程所属用户的 GitHub
    briefing = await briefing_service.generate_pre_meeting_briefing(
        fake_ev.id,
        dispatch_notification=False,
    )
    assert any(
        item["source"] == "github" and "tenant github report wiring" in item["title"]
        for item in briefing["workspace_evidence"]
    )
    assert "tenant github report wiring" in briefing["briefing_markdown"]

    # 3) 工作区证据接口在 OAuth 无 repo 时仍调用个人 GitHub 拉取
    token, _ = create_access_token(subject=alice_email, role="user")
    resp = await client.get(
        "/api/workspace/evidence",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert any(item["source"] == "github" for item in data["items"])
    assert recorded_owners == [alice_email, alice_email, alice_email]


def test_detect_github_query_scope_calendar_week_vs_7d() -> None:
    from app.services.github_query_service import _detect_github_query_scope

    assert _detect_github_query_scope("这周我commit了多少次") == "week"
    assert _detect_github_query_scope("本周提交了多少代码") == "week"
    assert _detect_github_query_scope("近7天提交了多少次") == "recent_7d"
    assert _detect_github_query_scope("最近7天 commit 统计") == "recent_7d"
    assert _detect_github_query_scope("今天commit了几次") == "today"
    assert _detect_github_query_scope("我现在绑定github了吗") == "status"


@pytest.mark.asyncio
async def test_query_user_github_exact_counts_no_30_cap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace

    from app.core.crypto import encrypt_secret
    from app.services import github_query_service as gh_mod

    alice_id = uuid.uuid4()
    alice_email = "luckpony@example.com"
    tok = "gho_exact_count_test_token"

    def make_fake_env(repo_name: str = ""):
        class FakeSessionCM:
            async def __aenter__(self):
                return object()

            async def __aexit__(self, *_args):
                return False

        class FakeUserRepo:
            def __init__(self, _session):
                pass

            async def get_by_username(self, _u: str):
                return SimpleNamespace(id=alice_id, username=alice_email)

        class FakeIntRepo:
            def __init__(self, _session):
                pass

            async def get_by_provider(self, _uid, _prov: str):
                return SimpleNamespace(
                    user_id=alice_id,
                    provider="github",
                    is_enabled=True,
                    config_json={"auth_mode": "oauth", "github_login": "LuckPony", "repo": repo_name},
                    encrypted_secret=encrypt_secret(tok, aad=f"{alice_id}:github"),
                    secret_mask="gho_****oken",
                )

            def get_decrypted_secret(self, record):
                from app.repositories.user_repo import IntegrationRepository

                return IntegrationRepository.get_decrypted_secret(self, record)  # type: ignore[arg-type]

        monkeypatch.setattr(gh_mod, "AsyncSessionLocal", lambda: FakeSessionCM())
        monkeypatch.setattr(gh_mod, "UserRepository", FakeUserRepo)
        monkeypatch.setattr(gh_mod, "IntegrationRepository", FakeIntRepo)

    class FakeResp:
        def __init__(self, status_code: int, body):
            self.status_code = status_code
            self._body = body

        @property
        def is_success(self) -> bool:
            return 200 <= self.status_code < 300

        def json(self):
            return self._body

        def raise_for_status(self):
            pass

    # 场景 1：GraphQL 返回精确 42 次 + 仓库分布，search 只回传前 10 条预览
    make_fake_env(repo_name="")
    captured_search_q: list[str] = []

    class FakeGqlClient:
        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return False

        async def post(self, url: str, json=None):
            assert "/graphql" in url
            assert "+08:00" in str((json or {}).get("variables", {}).get("from", ""))
            return FakeResp(
                200,
                {
                    "data": {
                        "viewer": {
                            "login": "LuckPony",
                            "contributionsCollection": {
                                "totalCommitContributions": 35,
                                "restrictedContributionsCount": 7,
                                "commitContributionsByRepository": [
                                    {
                                        "repository": {"nameWithOwner": "LuckPony/AI-Agent"},
                                        "contributions": {"totalCount": 30},
                                    },
                                    {
                                        "repository": {"nameWithOwner": "LuckPony/notes"},
                                        "contributions": {"totalCount": 12},
                                    },
                                ],
                            },
                        }
                    }
                },
            )

        async def get(self, url: str, params=None):
            if "/search/commits" in url:
                captured_search_q.append(str((params or {}).get("q", "")))
                return FakeResp(
                    200,
                    {
                        "total_count": 42,
                        "items": [
                            {
                                "sha": f"sha{i:040d}",
                                "html_url": f"https://github.com/LuckPony/AI-Agent/commit/{i}",
                                "commit": {
                                    "message": f"commit {i}",
                                    "committer": {"date": "2026-12-27T08:00:00Z"},
                                },
                                "repository": {"full_name": "LuckPony/AI-Agent"},
                            }
                            for i in range(10)
                        ],
                    },
                )
            return FakeResp(200, [])

    monkeypatch.setattr(gh_mod.httpx, "AsyncClient", FakeGqlClient)
    res_gql = await gh_mod.query_user_github_status_and_commits(alice_email, "这周我commit了多少次")
    assert res_gql["commit_count"] == 42
    assert len(res_gql["repo_breakdown"]) == 2
    assert res_gql["repo_breakdown"][0] == {"repo": "LuckPony/AI-Agent", "count": 30}
    assert "+08:00" in captured_search_q[0]

    # 场景 2：GraphQL 失败时，回退 search/commits 的 total_count=47（绝不截断为 30）
    class FakeSearchFallbackClient(FakeGqlClient):
        async def post(self, url: str, json=None):
            _ = (url, json)
            return FakeResp(500, {})

        async def get(self, url: str, params=None):
            if "/search/commits" in url:
                captured_search_q.append(str((params or {}).get("q", "")))
                return FakeResp(
                    200,
                    {
                        "total_count": 47,
                        "items": [
                            {
                                "sha": f"fb{i:040d}",
                                "html_url": "",
                                "commit": {
                                    "message": f"fb commit {i}",
                                    "committer": {"date": "2026-12-27T08:00:00Z"},
                                },
                                "repository": {"full_name": "LuckPony/AI-Agent"},
                            }
                            for i in range(30)
                        ],
                    },
                )
            return FakeResp(200, [])

    monkeypatch.setattr(gh_mod.httpx, "AsyncClient", FakeSearchFallbackClient)
    res_fb = await gh_mod.query_user_github_status_and_commits(alice_email, "这周我commit了多少次")
    assert res_fb["commit_count"] == 47
    assert "+08:00" in captured_search_q[-1]

    # 场景 3：指定仓库自动分页（第 1 页 100 条 + 第 2 页 15 条 = 115 条）
    make_fake_env(repo_name="alice/lab")

    class FakePaginatedRepoClient:
        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return False

        async def get(self, url: str, params=None):
            assert "/repos/alice/lab/commits" in url
            page = int((params or {}).get("page", 1))
            if page == 1:
                return FakeResp(
                    200,
                    [
                        {
                            "sha": f"p1_{i:037d}",
                            "html_url": "",
                            "commit": {"message": f"m {i}", "author": {"date": "2026-12-26T10:00:00Z"}},
                        }
                        for i in range(100)
                    ],
                )
            if page == 2:
                return FakeResp(
                    200,
                    [
                        {
                            "sha": f"p2_{i:037d}",
                            "html_url": "",
                            "commit": {"message": f"m2 {i}", "author": {"date": "2026-12-25T10:00:00Z"}},
                        }
                        for i in range(15)
                    ],
                )
            return FakeResp(200, [])

    monkeypatch.setattr(gh_mod.httpx, "AsyncClient", FakePaginatedRepoClient)
    res_repo = await gh_mod.query_user_github_status_and_commits(alice_email, "本周提交了多少次")
    assert res_repo["commit_count"] == 115
