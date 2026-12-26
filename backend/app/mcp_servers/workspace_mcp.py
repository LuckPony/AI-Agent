from __future__ import annotations

import asyncio
import hmac
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import uvicorn
from mcp.server.mcpserver import MCPServer
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app.core.calendar_anchor import get_local_tz, get_now
from app.core.config import BACKEND_ROOT, settings

mcp = MCPServer("workspace-mcp")

ALLOWED_DOC_SUFFIXES = {".md", ".txt", ".rst", ".py", ".ts", ".tsx", ".json", ".yaml", ".yml"}
BLOCKED_SENSITIVE_MARKERS = (".env", ".pem", ".key", ".p12", "id_rsa", "secret", "credentials")


def truncate_server_side(text: str, max_chars: int = 3000) -> tuple[str, bool]:
    """服务端强制截断：防止超大文档或 Diff 撑爆 LLM 上下文水位线。"""
    capped = max(200, min(max_chars, 8000))
    if len(text) <= capped:
        return text, False
    notice = f"\n...[已由 workspace-mcp 服务端截断，原文 {len(text)} 字符，保留前 {capped} 字符]"
    return text[:capped] + notice, True


def is_sensitive_path(path: Path) -> bool:
    lower_parts = "/".join(part.lower() for part in path.parts)
    name = path.name.lower()
    return any(marker in name or marker in lower_parts for marker in BLOCKED_SENSITIVE_MARKERS)


def resolve_whitelisted_path(
    relative_path: str,
    allowed_roots: list[Path] | None = None,
) -> Path:
    """严格路径白名单校验：拦截路径穿越（..）、越界绝对路径和敏感密钥文件。"""
    cleaned = relative_path.strip()
    if not cleaned or "\x00" in cleaned:
        raise ValueError("非法的文档路径。")

    roots = [r.resolve() for r in (allowed_roots or settings.workspace_local_root_paths)]
    raw_path = Path(cleaned)

    candidates: list[Path] = []
    if raw_path.is_absolute():
        candidates.append(raw_path.resolve())
    else:
        for root in roots:
            candidates.append((root / raw_path).resolve())

    for cand in candidates:
        in_whitelist = any(cand.is_relative_to(root) for root in roots)
        if not in_whitelist:
            continue
        if is_sensitive_path(cand):
            raise ValueError(f"安全门禁拦截：禁止读取敏感文件「{cand.name}」。")
        if cand.exists() and cand.is_file():
            return cand

    raise ValueError(
        f"安全门禁拦截：路径「{relative_path}」不在白名单目录内或文件不存在。"
    )


async def handle_fetch_github_commits(
    *,
    repo: str = "",
    since_days: int = 7,
    max_items: int = 15,
) -> dict[str, Any]:
    target_repo = (repo or settings.github_default_repo).strip()
    if not target_repo:
        return {
            "source": "github",
            "items": [],
            "note": "未配置 GITHUB_DEFAULT_REPO（格式 owner/repo），已跳过 GitHub 拉取。",
        }

    capped_items = max(1, min(max_items, 30))
    since_iso = (datetime.now(UTC) - timedelta(days=max(1, min(since_days, 30)))).isoformat()
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "ai-chief-of-staff-workspace-mcp",
    }
    if settings.github_token.strip():
        headers["Authorization"] = f"Bearer {settings.github_token.strip()}"

    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.get(
            f"https://api.github.com/repos/{target_repo}/commits",
            headers=headers,
            params={"since": since_iso, "per_page": capped_items},
        )

    if resp.status_code != 200:
        return {
            "source": "github",
            "items": [],
            "note": f"GitHub API 返回 HTTP {resp.status_code}（私有仓库需配置 GITHUB_TOKEN）。",
        }

    items: list[dict[str, Any]] = []
    for row in resp.json()[:capped_items]:
        sha = str(row.get("sha") or "")[:10]
        commit = row.get("commit") or {}
        message = str(commit.get("message") or "").strip()
        first_line = message.splitlines()[0] if message else "(无提交说明)"
        summary, _ = truncate_server_side(message, max_chars=280)
        author_date = (commit.get("author") or {}).get("date") or get_now().isoformat()
        items.append(
            {
                "source": "github",
                "ref_id": f"{target_repo}@{sha}",
                "title": f"[{target_repo}] {first_line[:120]}",
                "summary": summary,
                "url": row.get("html_url"),
                "updated_at": author_date,
            }
        )
    return {"source": "github", "items": items}


def _git_log_sync(repo_dir: Path, since_days: int, max_items: int) -> list[dict[str, Any]]:
    capped = max(1, min(max_items, 30))
    proc = subprocess.run(
        [
            "git",
            "log",
            f"--since={max(1, min(since_days, 30))}.days",
            f"-n{capped}",
            "--pretty=format:%h%x1f%s%x1f%aI",
        ],
        cwd=str(repo_dir),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=8,
        check=False,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        return []

    items: list[dict[str, Any]] = []
    for line in proc.stdout.splitlines():
        parts = line.split("\x1f")
        if len(parts) < 3:
            continue
        short_sha, subject, authored_at = parts[0].strip(), parts[1].strip(), parts[2].strip()
        items.append(
            {
                "source": "local_git",
                "ref_id": short_sha,
                "title": f"[git:{short_sha}] {subject[:120]}",
                "summary": subject[:300],
                "url": None,
                "updated_at": authored_at,
            }
        )
    return items


async def handle_scan_local_git_commits(
    *,
    since_days: int = 7,
    max_items: int = 15,
) -> dict[str, Any]:
    """只读读取当前项目仓库的近期本地 Git Commit（固定参数列表，严禁 shell=True）。"""
    repo_root = BACKEND_ROOT.parent
    if not (repo_root / ".git").exists():
        return {"source": "local_git", "items": [], "note": "当前工作区尚未初始化 Git 仓库。"}
    items = await asyncio.to_thread(_git_log_sync, repo_root, since_days, max_items)
    return {"source": "local_git", "items": items}


async def handle_fetch_notion_pages(
    *,
    query: str = "",
    max_items: int = 10,
) -> dict[str, Any]:
    token = settings.notion_token.strip()
    if not token:
        return {
            "source": "notion",
            "items": [],
            "note": "未配置 NOTION_TOKEN，已跳过 Notion 文档拉取。",
        }

    capped = max(1, min(max_items, 20))
    body: dict[str, Any] = {
        "page_size": capped,
        "sort": {"direction": "descending", "timestamp": "last_edited_time"},
    }
    if query.strip():
        body["query"] = query.strip()

    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post(
            "https://api.notion.com/v1/search",
            headers={
                "Authorization": f"Bearer {token}",
                "Notion-Version": "2022-06-28",
                "Content-Type": "application/json",
            },
            json=body,
        )

    if resp.status_code != 200:
        return {
            "source": "notion",
            "items": [],
            "note": f"Notion API 返回 HTTP {resp.status_code}。",
        }

    items: list[dict[str, Any]] = []
    for page in resp.json().get("results", [])[:capped]:
        page_id = str(page.get("id") or "")
        props = page.get("properties") or {}
        title_str = "Notion 页面"
        for prop_val in props.values():
            if isinstance(prop_val, dict) and prop_val.get("type") == "title":
                title_arr = prop_val.get("title") or []
                extracted = "".join(str(t.get("plain_text") or "") for t in title_arr).strip()
                if extracted:
                    title_str = extracted
                    break
        items.append(
            {
                "source": "notion",
                "ref_id": page_id,
                "title": f"[Notion] {title_str[:120]}",
                "summary": f"最近编辑时间：{page.get('last_edited_time') or ''}",
                "url": page.get("url"),
                "updated_at": page.get("last_edited_time") or get_now().isoformat(),
            }
        )
    return {"source": "notion", "items": items}


def _scan_local_docs_sync(
    roots: list[Path],
    since_days: int,
    max_items: int,
) -> list[dict[str, Any]]:
    cutoff_ts = (datetime.now(UTC) - timedelta(days=max(1, min(since_days, 30)))).timestamp()
    tz = get_local_tz()
    found: list[tuple[float, dict[str, Any]]] = []

    for root in roots:
        if not root.exists() or not root.is_dir():
            continue
        for file_path in root.rglob("*"):
            if not file_path.is_file():
                continue
            if file_path.suffix.lower() not in ALLOWED_DOC_SUFFIXES:
                continue
            if is_sensitive_path(file_path):
                continue
            try:
                stat = file_path.stat()
            except OSError:
                continue
            if stat.st_mtime < cutoff_ts:
                continue
            try:
                raw_text = file_path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                raw_text = ""
            preview, _ = truncate_server_side(raw_text.strip(), max_chars=260)
            rel = str(file_path.relative_to(root)).replace("\\", "/")
            updated_iso = datetime.fromtimestamp(stat.st_mtime, tz=tz).isoformat()
            found.append(
                (
                    stat.st_mtime,
                    {
                        "source": "local_file",
                        "ref_id": f"{root.name}/{rel}",
                        "title": f"[文档] {file_path.name}",
                        "summary": preview or f"本地文档（{stat.st_size} bytes）",
                        "url": None,
                        "updated_at": updated_iso,
                    },
                )
            )

    found.sort(key=lambda pair: pair[0], reverse=True)
    return [item for _, item in found[: max(1, min(max_items, 20))]]


async def handle_scan_local_docs(
    *,
    since_days: int = 7,
    max_items: int = 10,
) -> dict[str, Any]:
    roots = settings.workspace_local_root_paths
    items = await asyncio.to_thread(_scan_local_docs_sync, roots, since_days, max_items)
    return {
        "source": "local_file",
        "roots": [str(r) for r in roots],
        "items": items,
    }


async def handle_read_local_doc(
    *,
    relative_path: str,
    max_chars: int = 3000,
) -> dict[str, Any]:
    safe_path = resolve_whitelisted_path(relative_path)
    raw = await asyncio.to_thread(safe_path.read_text, encoding="utf-8", errors="ignore")
    content, truncated = truncate_server_side(raw, max_chars=max_chars)
    return {
        "path": safe_path.name,
        "truncated": truncated,
        "content": content,
    }


@mcp.tool()
async def fetch_github_commits(
    repo: str = "",
    since_days: int = 7,
    max_items: int = 15,
) -> dict[str, Any]:
    """只读拉取指定 GitHub 仓库近期 Commit 摘要（服务端截断）。"""
    return await handle_fetch_github_commits(repo=repo, since_days=since_days, max_items=max_items)


@mcp.tool()
async def scan_local_git_commits(
    since_days: int = 7,
    max_items: int = 15,
) -> dict[str, Any]:
    """只读读取当前工作区近期本地 Git Commit 记录。"""
    return await handle_scan_local_git_commits(since_days=since_days, max_items=max_items)


@mcp.tool()
async def fetch_notion_pages(
    query: str = "",
    max_items: int = 10,
) -> dict[str, Any]:
    """只读检索 Notion 最近更新的页面摘要。"""
    return await handle_fetch_notion_pages(query=query, max_items=max_items)


@mcp.tool()
async def scan_local_docs(
    since_days: int = 7,
    max_items: int = 10,
) -> dict[str, Any]:
    """只读扫描白名单目录内近期改动过的本地文档（自动过滤敏感密钥文件）。"""
    return await handle_scan_local_docs(since_days=since_days, max_items=max_items)


@mcp.tool()
async def read_local_doc(
    relative_path: str,
    max_chars: int = 3000,
) -> dict[str, Any]:
    """只读读取白名单目录内单个文档内容并执行服务端强制截断。"""
    return await handle_read_local_doc(relative_path=relative_path, max_chars=max_chars)


class _BearerAuthMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        auth = request.headers.get("Authorization", "")
        expected = f"Bearer {settings.mcp_auth_token}"
        if not hmac.compare_digest(auth, expected):
            return JSONResponse({"detail": "Invalid MCP Bearer token"}, status_code=401)
        return await call_next(request)


def create_app():
    app = mcp.streamable_http_app(stateless_http=True)
    app.add_middleware(_BearerAuthMiddleware)
    return app


if __name__ == "__main__":
    uvicorn.run(create_app(), host="127.0.0.1", port=8003)