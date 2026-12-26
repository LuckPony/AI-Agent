from __future__ import annotations

from pathlib import Path

import pytest
from httpx import AsyncClient

from app.mcp_servers.workspace_mcp import (
    resolve_whitelisted_path,
    truncate_server_side,
)
from app.services.briefing_service import build_fallback_briefing_markdown


def test_workspace_path_whitelist_blocks_traversal_and_secrets(tmp_path: Path) -> None:
    allowed = tmp_path / "docs"
    allowed.mkdir()
    safe_file = allowed / "notes.md"
    safe_file.write_text("# 项目笔记", encoding="utf-8")

    env_file = allowed / ".env"
    env_file.write_text("SECRET=123", encoding="utf-8")

    outside = tmp_path / "outside.md"
    outside.write_text("secret outside", encoding="utf-8")

    assert resolve_whitelisted_path("notes.md", allowed_roots=[allowed]) == safe_file.resolve()

    with pytest.raises(ValueError, match="安全门禁拦截"):
        resolve_whitelisted_path("../outside.md", allowed_roots=[allowed])

    with pytest.raises(ValueError, match="禁止读取敏感文件"):
        resolve_whitelisted_path(".env", allowed_roots=[allowed])


def test_workspace_server_side_truncation() -> None:
    long_text = "A" * 5000
    truncated, was_cut = truncate_server_side(long_text, max_chars=500)
    assert was_cut is True
    assert "workspace-mcp 服务端截断" in truncated
    assert len(truncated) < 650

    short_text, not_cut = truncate_server_side("hello", max_chars=500)
    assert not_cut is False
    assert short_text == "hello"


def test_briefing_fallback_synthesizes_three_sources() -> None:
    md = build_fallback_briefing_markdown(
        event_title="导师组会",
        reflections=[
            {
                "summary": "补齐第三章消融实验对比。",
                "open_issues": ["核对 MCP 延迟指标"],
            }
        ],
        evidence=[{"title": "[git:a1b2c3] feat: add workspace-mcp"}],
        ledger_versions=[
            {"version": 1, "change_type": "create"},
            {"version": 2, "change_type": "update"},
        ],
    )
    assert "导师组会" in md
    assert "消融实验" in md
    assert "workspace-mcp" in md
    assert "调整过 1 次" in md


async def test_workspace_evidence_endpoint_requires_jwt(client: AsyncClient) -> None:
    res = await client.get("/api/workspace/evidence")
    assert res.status_code == 401