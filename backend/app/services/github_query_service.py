from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from app.core.calendar_anchor import get_local_tz, get_now
from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.core.logging import get_logger
from app.repositories.user_repo import IntegrationRepository, UserRepository

logger = get_logger(__name__)

_COMMIT_INTENT_RE = re.compile(
    r"(commit|提交|push|推送代码|代码记录|写了多少代码|改了多少次)",
    re.IGNORECASE,
)
_RECENT_7D_RE = re.compile(r"(近\s*7\s*天|最近\s*7\s*天|过去\s*7\s*天|过去一周|七天)")
_WEEK_SCOPE_RE = re.compile(r"(本周|这周|这一周|一周)")
_GITHUB_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


def _is_valid_github_repo(repo: str) -> bool:
    cleaned = repo.strip()
    return bool(cleaned) and ".." not in cleaned and bool(_GITHUB_REPO_RE.fullmatch(cleaned))


def _sanitize_github_repo(repo: str) -> str:
    cleaned = repo.strip()
    return cleaned if _is_valid_github_repo(cleaned) else ""

_GITHUB_CONTRIBUTIONS_QUERY = """
query($from: DateTime!, $to: DateTime!) {
  viewer {
    login
    contributionsCollection(from: $from, to: $to) {
      totalCommitContributions
      restrictedContributionsCount
      commitContributionsByRepository(maxRepositories: 25) {
        repository {
          nameWithOwner
        }
        contributions {
          totalCount
        }
      }
    }
  }
}
"""


def _detect_github_query_scope(query_text: str) -> str:
    if _COMMIT_INTENT_RE.search(query_text):
        if _RECENT_7D_RE.search(query_text):
            return "recent_7d"
        if _WEEK_SCOPE_RE.search(query_text):
            return "week"
        return "today"
    return "status"


def _compute_query_window(scope: str) -> tuple[datetime, datetime, str]:
    now_local = get_now().astimezone(get_local_tz())
    if scope == "week":
        monday = now_local.date() - timedelta(days=now_local.weekday())
        since_dt = datetime(monday.year, monday.month, monday.day, 0, 0, 0, tzinfo=get_local_tz())
        return since_dt, now_local, f"本周（{monday.strftime('%m/%d')} 至今）"
    if scope == "recent_7d":
        since_dt = now_local - timedelta(days=7)
        return since_dt, now_local, "近 7 天"
    since_dt = now_local.replace(hour=0, minute=0, second=0, microsecond=0)
    return since_dt, now_local, f"今天（{now_local.strftime('%m/%d')}）"


def _parse_iso_dt(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
    except ValueError:
        return None


async def query_user_github_status_and_commits(
    owner_username: str,
    query_text: str,
) -> dict[str, Any]:
    """按当前租户读取加密存储的 GitHub 凭据，查询绑定状态与精确 Commit 统计（支持 GraphQL 跨仓库聚合与分页）。"""
    scope = _detect_github_query_scope(query_text)
    since_dt, until_dt, since_label = _compute_query_window(scope)

    async with AsyncSessionLocal() as session:
        user = await UserRepository(session).get_by_username(owner_username)
        if user is None:
            return {
                "bound": False,
                "scope": scope,
                "since_label": since_label,
                "github_login": "",
                "repo": "",
                "auth_mode": "",
                "secret_mask": None,
                "commit_count": 0,
                "commits": [],
                "repo_breakdown": [],
                "error": None,
            }

        int_repo = IntegrationRepository(session)
        record = await int_repo.get_by_provider(user.id, "github")
        if record is None or not record.is_enabled:
            return {
                "bound": False,
                "scope": scope,
                "since_label": since_label,
                "github_login": "",
                "repo": "",
                "auth_mode": "",
                "secret_mask": None,
                "commit_count": 0,
                "commits": [],
                "repo_breakdown": [],
                "error": None,
            }

        cfg = dict(record.config_json or {})
        github_login = str(cfg.get("github_login") or "").strip()
        repo = str(cfg.get("repo") or "").strip()
        auth_mode = str(cfg.get("auth_mode") or ("oauth" if github_login else "pat")).strip()
        has_secret = bool(record.encrypted_secret)

        if not has_secret and not repo:
            return {
                "bound": False,
                "scope": scope,
                "since_label": since_label,
                "github_login": "",
                "repo": "",
                "auth_mode": "",
                "secret_mask": None,
                "commit_count": 0,
                "commits": [],
                "repo_breakdown": [],
                "error": None,
            }

        secret_mask = record.secret_mask
        token: str | None = None
        if has_secret:
            try:
                token = int_repo.get_decrypted_secret(record)
            except Exception as exc:
                logger.warning(
                    "github_secret_decrypt_failed",
                    user_id=str(user.id),
                    error=str(exc),
                )
                return {
                    "bound": True,
                    "scope": scope,
                    "since_label": since_label,
                    "github_login": github_login,
                    "repo": repo,
                    "auth_mode": auth_mode,
                    "secret_mask": secret_mask,
                    "commit_count": 0,
                    "commits": [],
                    "repo_breakdown": [],
                    "error": "已保存 GitHub 凭据，但解密失败，请重新授权或重新填写访问令牌。",
                }

    base_result: dict[str, Any] = {
        "bound": True,
        "scope": scope,
        "since_label": since_label,
        "github_login": github_login,
        "repo": repo,
        "auth_mode": auth_mode,
        "secret_mask": secret_mask,
        "commit_count": 0,
        "commits": [],
        "repo_breakdown": [],
        "error": None,
    }

    if scope == "status":
        return base_result

    since_iso_local = since_dt.isoformat(timespec="seconds")
    until_iso_local = until_dt.isoformat(timespec="seconds")
    since_utc_iso = since_dt.astimezone(UTC).isoformat().replace("+00:00", "Z")

    headers = {"Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    commits: list[dict[str, str]] = []
    seen_shas: set[str] = set()
    repo_breakdown: list[dict[str, Any]] = []
    gql_total: int | None = None
    search_total = 0

    try:
        async with httpx.AsyncClient(timeout=15.0, headers=headers) as client:
            if not github_login and token:
                me_resp = await client.get("https://api.github.com/user")
                if me_resp.status_code == 401:
                    base_result["error"] = "GitHub 授权已失效或令牌过期，请前往「我的 → GitHub 代码关联」重新授权。"
                    return base_result
                if me_resp.is_success:
                    github_login = str(me_resp.json().get("login") or "").strip()
                    base_result["github_login"] = github_login

            if repo and _is_valid_github_repo(repo):
                # 精确分页拉取指定仓库（最多 10 页 * 100 条 = 1000 条）
                for page in range(1, 11):
                    resp = await client.get(
                        f"https://api.github.com/repos/{repo}/commits",
                        params={"since": since_utc_iso, "per_page": 100, "page": page},
                    )
                    if resp.status_code == 401:
                        base_result["error"] = "GitHub 授权已失效，请重新授权后再查询。"
                        return base_result
                    if resp.status_code == 404:
                        base_result["error"] = f"未能访问仓库 `{repo}`，请检查仓库名或授权范围。"
                        return base_result
                    resp.raise_for_status()
                    page_items = resp.json()
                    if not isinstance(page_items, list) or not page_items:
                        break
                    for item in page_items:
                        full_sha = str(item.get("sha") or "")
                        if full_sha and full_sha in seen_shas:
                            continue
                        if full_sha:
                            seen_shas.add(full_sha)
                        commit_obj = item.get("commit") or {}
                        msg = str(commit_obj.get("message") or "").splitlines()[0].strip()
                        author_date = str((commit_obj.get("author") or {}).get("date") or "")
                        commits.append(
                            {
                                "sha": full_sha[:7],
                                "message": msg or "（无提交说明）",
                                "repo": repo,
                                "url": str(item.get("html_url") or ""),
                                "date": author_date,
                            }
                        )
                    if len(page_items) < 100:
                        break
                exact_count = len(commits)
            else:
                # 跨仓库个人统计：优先用 GraphQL contributionsCollection 获取准确总数与仓库分布
                if token:
                    try:
                        gql_resp = await client.post(
                            "https://api.github.com/graphql",
                            json={
                                "query": _GITHUB_CONTRIBUTIONS_QUERY,
                                "variables": {"from": since_iso_local, "to": until_iso_local},
                            },
                        )
                        if gql_resp.status_code == 401:
                            base_result["error"] = "GitHub 授权已失效，请重新授权后再查询。"
                            return base_result
                        if gql_resp.is_success:
                            gql_body = gql_resp.json()
                            viewer = (gql_body.get("data") or {}).get("viewer") or {}
                            if viewer and not gql_body.get("errors"):
                                v_login = str(viewer.get("login") or "").strip()
                                if v_login and not github_login:
                                    github_login = v_login
                                    base_result["github_login"] = github_login
                                coll = viewer.get("contributionsCollection") or {}
                                public_cnt = int(coll.get("totalCommitContributions") or 0)
                                private_cnt = int(coll.get("restrictedContributionsCount") or 0)
                                gql_total = public_cnt + private_cnt
                                raw_repos = coll.get("commitContributionsByRepository") or []
                                repo_breakdown = [
                                    {
                                        "repo": str((r.get("repository") or {}).get("nameWithOwner") or ""),
                                        "count": int((r.get("contributions") or {}).get("totalCount") or 0),
                                    }
                                    for r in raw_repos
                                    if (r.get("repository") or {}).get("nameWithOwner")
                                    and int((r.get("contributions") or {}).get("totalCount") or 0) > 0
                                ]
                                repo_breakdown.sort(key=lambda x: int(x["count"]), reverse=True)
                    except Exception as exc:
                        logger.warning(
                            "github_graphql_contributions_fallback",
                            owner=owner_username,
                            error=str(exc),
                        )

                if not github_login:
                    base_result["error"] = (
                        "已绑定 GitHub，但尚未获取到账号名或默认仓库。"
                        "请在「我的 → GitHub 代码关联」填写默认仓库（如 owner/repo）或重新授权。"
                    )
                    return base_result

                # 拉取近期 commit 明细用于预览（并记录 total_count 防止被单页数量截断）
                search_resp = await client.get(
                    "https://api.github.com/search/commits",
                    params={
                        "q": f"author:{github_login} committer-date:>={since_iso_local}",
                        "per_page": 100,
                        "sort": "committer-date",
                        "order": "desc",
                    },
                )
                if search_resp.status_code == 401:
                    base_result["error"] = "GitHub 授权已失效，请重新授权后再查询。"
                    return base_result
                if search_resp.is_success:
                    s_data = search_resp.json()
                    search_total = int(s_data.get("total_count") or 0)
                    for item in s_data.get("items") or []:
                        full_sha = str(item.get("sha") or "")
                        if full_sha and full_sha in seen_shas:
                            continue
                        commit_obj = item.get("commit") or {}
                        c_date = str((commit_obj.get("committer") or {}).get("date") or "")
                        c_dt = _parse_iso_dt(c_date)
                        if c_dt is not None and c_dt < since_dt:
                            continue
                        if full_sha:
                            seen_shas.add(full_sha)
                        msg = str(commit_obj.get("message") or "").splitlines()[0].strip()
                        repo_name = str((item.get("repository") or {}).get("full_name") or "")
                        commits.append(
                            {
                                "sha": full_sha[:7],
                                "message": msg or "（无提交说明）",
                                "repo": repo_name,
                                "url": str(item.get("html_url") or ""),
                                "date": c_date,
                            }
                        )

                if not commits:
                    ev_resp = await client.get(
                        f"https://api.github.com/users/{github_login}/events",
                        params={"per_page": 100},
                    )
                    if ev_resp.is_success:
                        for ev in ev_resp.json():
                            if ev.get("type") != "PushEvent":
                                continue
                            ev_dt = _parse_iso_dt(str(ev.get("created_at") or ""))
                            if ev_dt is None or ev_dt < since_dt:
                                continue
                            ev_repo = str((ev.get("repo") or {}).get("name") or "")
                            payload = ev.get("payload") or {}
                            for c in payload.get("commits") or []:
                                full_sha = str(c.get("sha") or "")
                                if full_sha and full_sha in seen_shas:
                                    continue
                                if full_sha:
                                    seen_shas.add(full_sha)
                                msg = str(c.get("message") or "").splitlines()[0].strip()
                                commits.append(
                                    {
                                        "sha": full_sha[:7],
                                        "message": msg or "（无提交说明）",
                                        "repo": ev_repo,
                                        "url": (
                                            f"https://github.com/{ev_repo}/commit/{full_sha}"
                                            if ev_repo and full_sha
                                            else ""
                                        ),
                                        "date": str(ev.get("created_at") or ""),
                                    }
                                )

                if gql_total is not None:
                    exact_count = (
                        max(gql_total, search_total, len(commits))
                        if gql_total == 0 and search_total > 0
                        else gql_total
                    )
                else:
                    exact_count = max(search_total, len(commits))
    except httpx.TimeoutException:
        base_result["error"] = "连接 GitHub API 超时，请稍后再试。"
        return base_result
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 403:
            base_result["error"] = "GitHub API 访问受限或已达到速率上限，请稍后再试。"
        else:
            base_result["error"] = f"查询 GitHub 失败（HTTP {exc.response.status_code}），请稍后再试。"
        return base_result
    except Exception as exc:
        logger.warning("github_commit_query_failed", owner=owner_username, error=str(exc))
        base_result["error"] = "暂时无法连接到 GitHub，请检查服务器网络后重试。"
        return base_result

    base_result["commit_count"] = exact_count
    base_result["commits"] = commits
    base_result["repo_breakdown"] = repo_breakdown
    return base_result


def _truncate_summary(text: str, max_chars: int = 280) -> str:
    cleaned = text.strip()
    if len(cleaned) <= max_chars:
        return cleaned
    return cleaned[:max_chars] + "..."


async def resolve_user_github_credentials(
    owner_username: str = "",
    requested_repo: str = "",
) -> dict[str, Any]:
    """按租户严格隔离地解析 GitHub 凭据（仅管理员或未指定租户时允许回退全局 .env 配置）。"""
    cleaned_owner = owner_username.strip()
    token = ""
    user_repo = ""
    github_login = ""
    decrypt_error: str | None = None

    if cleaned_owner:
        async with AsyncSessionLocal() as session:
            user = await UserRepository(session).get_by_username(cleaned_owner)
            if user is not None:
                int_repo = IntegrationRepository(session)
                record = await int_repo.get_by_provider(user.id, "github")
                if record is not None and record.is_enabled:
                    cfg = dict(record.config_json or {})
                    user_repo = str(cfg.get("repo") or "").strip()
                    github_login = str(cfg.get("github_login") or "").strip()
                    if record.encrypted_secret:
                        try:
                            token = (int_repo.get_decrypted_secret(record) or "").strip()
                        except Exception as exc:
                            logger.warning(
                                "github_secret_decrypt_failed",
                                owner=cleaned_owner,
                                error=str(exc),
                            )
                            decrypt_error = (
                                "已保存 GitHub 凭据，但解密失败，请前往「我的 → GitHub 代码关联」重新授权。"
                            )

    allow_global_fallback = bool(cleaned_owner) and cleaned_owner == settings.admin_username
    fallback_token = settings.github_token.strip() if allow_global_fallback else ""
    fallback_repo = settings.github_default_repo.strip() if allow_global_fallback else ""

    eff_token = token or fallback_token
    clean_requested = _sanitize_github_repo(requested_repo)
    clean_user_repo = _sanitize_github_repo(user_repo)
    clean_fallback_repo = _sanitize_github_repo(fallback_repo)
    eff_repo = clean_requested or clean_user_repo or clean_fallback_repo
    # 仅在用户实际绑定了 GitHub 令牌/仓库/账号时标记 configured，防止外部传入 ?repo= 伪造绑定
    configured = bool(eff_token or clean_user_repo or clean_fallback_repo or github_login or decrypt_error)

    return {
        "configured": configured,
        "token": eff_token,
        "repo": eff_repo,
        "github_login": github_login,
        "decrypt_error": decrypt_error,
    }


async def has_user_github_binding(owner_username: str) -> bool:
    creds = await resolve_user_github_credentials(owner_username)
    return bool(creds.get("configured"))


async def fetch_github_evidence_for_user(
    *,
    owner_username: str = "",
    repo: str = "",
    since_days: int = 7,
    max_items: int = 15,
) -> dict[str, Any]:
    """按当前租户个人 GitHub 绑定只读拉取近期 Commit 证据（绝不将明文 Token 透出到 MCP 参数/Trace）。"""
    creds = await resolve_user_github_credentials(owner_username, requested_repo=repo)
    if creds.get("decrypt_error"):
        return {"source": "github", "items": [], "note": str(creds["decrypt_error"])}
    if not creds.get("configured"):
        return {
            "source": "github",
            "items": [],
            "note": "当前账号尚未绑定 GitHub，已跳过 GitHub 拉取。",
        }

    token = str(creds.get("token") or "")
    target_repo = str(creds.get("repo") or "").strip()
    github_login = str(creds.get("github_login") or "").strip()

    capped_items = max(1, min(max_items, 30))
    since_dt = datetime.now(UTC) - timedelta(days=max(1, min(since_days, 30)))
    since_iso = since_dt.isoformat().replace("+00:00", "Z")
    since_date_str = since_dt.strftime("%Y-%m-%d")

    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "ai-chief-of-staff-workspace-mcp",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"

    items: list[dict[str, Any]] = []
    seen_shas: set[str] = set()

    try:
        async with httpx.AsyncClient(timeout=10.0, headers=headers) as client:
            if not target_repo and not github_login and token:
                me_resp = await client.get("https://api.github.com/user")
                if me_resp.status_code == 401:
                    return {
                        "source": "github",
                        "items": [],
                        "note": "GitHub 授权已失效或令牌过期，请前往「我的 → GitHub 代码关联」重新授权。",
                    }
                if me_resp.is_success:
                    github_login = str(me_resp.json().get("login") or "").strip()

            if target_repo and "/" in target_repo:
                resp = await client.get(
                    f"https://api.github.com/repos/{target_repo}/commits",
                    params={"since": since_iso, "per_page": capped_items},
                )
                if resp.status_code == 401:
                    return {
                        "source": "github",
                        "items": [],
                        "note": "GitHub 授权已失效，请重新授权后再拉取提交。",
                    }
                if resp.status_code == 404:
                    return {
                        "source": "github",
                        "items": [],
                        "note": f"未能访问仓库 `{target_repo}`，请检查仓库名或授权范围。",
                    }
                if resp.status_code == 403:
                    return {
                        "source": "github",
                        "items": [],
                        "note": "GitHub API 访问受限或已达到速率上限，请稍后再试。",
                    }
                resp.raise_for_status()
                for row in resp.json()[:capped_items]:
                    sha = str(row.get("sha") or "")[:10]
                    if sha and sha in seen_shas:
                        continue
                    if sha:
                        seen_shas.add(sha)
                    commit = row.get("commit") or {}
                    message = str(commit.get("message") or "").strip()
                    first_line = message.splitlines()[0] if message else "(无提交说明)"
                    author_date = (commit.get("author") or {}).get("date") or get_now().isoformat()
                    items.append(
                        {
                            "source": "github",
                            "ref_id": f"{target_repo}@{sha}",
                            "title": f"[{target_repo}] {first_line[:120]}",
                            "summary": _truncate_summary(message),
                            "url": row.get("html_url"),
                            "updated_at": author_date,
                        }
                    )
            elif github_login:
                ev_resp = await client.get(
                    f"https://api.github.com/users/{github_login}/events",
                    params={"per_page": 100},
                )
                if ev_resp.status_code == 401:
                    return {
                        "source": "github",
                        "items": [],
                        "note": "GitHub 授权已失效，请重新授权后再拉取提交。",
                    }
                if ev_resp.is_success:
                    for ev in ev_resp.json():
                        if len(items) >= capped_items:
                            break
                        if ev.get("type") != "PushEvent":
                            continue
                        ev_dt = _parse_iso_dt(str(ev.get("created_at") or ""))
                        if ev_dt is None or ev_dt < since_dt:
                            continue
                        ev_repo = str((ev.get("repo") or {}).get("name") or "")
                        payload = ev.get("payload") or {}
                        for c in payload.get("commits") or []:
                            if len(items) >= capped_items:
                                break
                            full_sha = str(c.get("sha") or "")
                            sha = full_sha[:10]
                            if sha and sha in seen_shas:
                                continue
                            if sha:
                                seen_shas.add(sha)
                            message = str(c.get("message") or "").strip()
                            first_line = message.splitlines()[0] if message else "(无提交说明)"
                            items.append(
                                {
                                    "source": "github",
                                    "ref_id": f"{ev_repo}@{sha}",
                                    "title": f"[{ev_repo}] {first_line[:120]}",
                                    "summary": _truncate_summary(message),
                                    "url": (
                                        f"https://github.com/{ev_repo}/commit/{full_sha}"
                                        if ev_repo and full_sha
                                        else None
                                    ),
                                    "updated_at": str(ev.get("created_at") or get_now().isoformat()),
                                }
                            )

                if not items:
                    search_resp = await client.get(
                        "https://api.github.com/search/commits",
                        params={
                            "q": f"author:{github_login} committer-date:>={since_date_str}",
                            "per_page": capped_items,
                            "sort": "committer-date",
                            "order": "desc",
                        },
                    )
                    if search_resp.is_success:
                        for row in search_resp.json().get("items") or []:
                            if len(items) >= capped_items:
                                break
                            sha = str(row.get("sha") or "")[:10]
                            if sha and sha in seen_shas:
                                continue
                            if sha:
                                seen_shas.add(sha)
                            commit = row.get("commit") or {}
                            message = str(commit.get("message") or "").strip()
                            first_line = message.splitlines()[0] if message else "(无提交说明)"
                            c_date = str(
                                (commit.get("committer") or {}).get("date")
                                or get_now().isoformat()
                            )
                            c_dt = _parse_iso_dt(c_date)
                            if c_dt is not None and c_dt < since_dt:
                                continue
                            repo_name = str((row.get("repository") or {}).get("full_name") or "")
                            items.append(
                                {
                                    "source": "github",
                                    "ref_id": f"{repo_name}@{sha}",
                                    "title": f"[{repo_name}] {first_line[:120]}",
                                    "summary": _truncate_summary(message),
                                    "url": row.get("html_url"),
                                    "updated_at": c_date,
                                }
                            )
            else:
                return {
                    "source": "github",
                    "items": [],
                    "note": "已绑定 GitHub，但未获取到账号名或默认仓库。请在「我的 → GitHub 代码关联」填写默认仓库（owner/repo）或重新授权。",
                }
    except httpx.TimeoutException:
        return {"source": "github", "items": [], "note": "连接 GitHub API 超时，请稍后再试。"}
    except httpx.HTTPStatusError as exc:
        return {
            "source": "github",
            "items": [],
            "note": f"GitHub API 返回 HTTP {exc.response.status_code}，请稍后再试。",
        }
    except Exception as exc:
        logger.warning("github_evidence_fetch_failed", owner=owner_username, error=str(exc))
        return {"source": "github", "items": [], "note": "暂时无法连接 GitHub，请稍后再试。"}

    return {"source": "github", "items": items}
