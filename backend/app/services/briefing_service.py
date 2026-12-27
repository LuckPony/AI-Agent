from __future__ import annotations

import uuid
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from pydantic import SecretStr

from app.core.calendar_anchor import get_local_tz, get_now
from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.core.logging import get_logger
from app.core.notifier import notifier
from app.repositories.event_repo import EventRepository
from app.repositories.workspace_repo import WorkspaceLinkRepository
from app.services.github_query_service import has_user_github_binding
from app.services.mcp_client import mcp_client

logger = get_logger(__name__)

BRIEFING_SYSTEM_PROMPT = """你是用户的私人日程助理。
请在重要日程开始前，根据以下信息整理一张简洁易读的「会前提醒」（不超过 200 字，使用简洁要点列表）：
1. 上次复盘与待核对事项（提醒别漏掉）；
2. 近期相关进展（代码或文档改动，没有则写“暂无”）；
3. 时间与耗时提醒（若有改期或上次超时，用自然中文提示注意留足时间）。
严格要求：
- 仅依据输入事实作答，严禁编造；
- 严禁出现任何英文状态码或内部开发术语（如 pending、done、v2、reflect、MCP、pgvector、账本版本号等），全部转化为自然亲民的中文表达。"""


def build_fallback_briefing_markdown(
    *,
    event_title: str,
    reflections: list[dict[str, Any]],
    evidence: list[dict[str, Any]],
    ledger_versions: list[dict[str, Any]],
) -> str:
    lines = [f"会前提醒：{event_title}"]

    if reflections:
        top = reflections[0]
        issues = top.get("open_issues") or []
        lines.append(f"- **上次复盘**：{str(top.get('summary') or '')[:120]}")
        if issues:
            lines.append("- **待确认事项**：" + "；".join(str(x) for x in issues[:3]))
    else:
        lines.append("- **上次复盘**：暂无历史记录")

    if evidence:
        ev_titles = "；".join(str(item.get("title") or "")[:50] for item in evidence[:3])
        lines.append(f"- **近期进展**：{ev_titles}")
    else:
        lines.append("- **近期进展**：暂无关联进展")

    if len(ledger_versions) > 1:
        lines.append(f"- **日程变更**：该日程近期调整过 {len(ledger_versions) - 1} 次，请注意最新时间安排")
    else:
        lines.append("- **日程变更**：按原计划推进，暂无中途改期")

    return "\n".join(lines)


async def generate_pre_meeting_briefing(
    event_id: uuid.UUID,
    *,
    dispatch_notification: bool = True,
) -> dict[str, Any]:
    async with AsyncSessionLocal() as session:
        event_repo = EventRepository(session)
        ws_repo = WorkspaceLinkRepository(session)
        event = await event_repo.get_by_id(event_id)
        if event is None:
            raise ValueError(f"未找到日程 ID: {event_id}")
        linked_rows = await ws_repo.list_by_event(event_id)

    mcp_calls: list[dict[str, Any]] = []

    # 1. knowledge-mcp：拉取上次同类事件复盘与遗留问题（按租户隔离）
    reflections, knowledge_trace = await mcp_client.search_reflections(
        query=event.title,
        top_k=2,
        owner_username=event.owner_username,
    )
    mcp_calls.append(knowledge_trace)

    # 2. workspace-mcp：融合已关联证据 + 近期本地文档 / Git Commit
    workspace_evidence: list[dict[str, Any]] = [
        {
            "source": row.source,
            "ref_id": row.ref_id,
            "title": row.title,
            "summary": row.summary,
            "url": row.url,
            "updated_at": row.updated_at.isoformat(),
            "linked": True,
        }
        for row in linked_rows
    ]
    seen_refs = {(item["source"], item["ref_id"]) for item in workspace_evidence}

    is_admin = event.owner_username == settings.admin_username
    if is_admin:
        docs_res, docs_trace = await mcp_client.scan_local_docs(since_days=7, max_items=4)
        mcp_calls.append(docs_trace)
        for item in docs_res.get("items") or []:
            key = (str(item.get("source")), str(item.get("ref_id")))
            if key not in seen_refs:
                workspace_evidence.append({**item, "linked": False})
                seen_refs.add(key)

    commit_items: list[dict[str, Any]] = []
    if await has_user_github_binding(event.owner_username):
        gh_res, gh_trace = await mcp_client.fetch_github_commits(
            since_days=7,
            max_items=5,
            owner_username=event.owner_username,
        )
        mcp_calls.append(gh_trace)
        commit_items = gh_res.get("items") or []
    elif is_admin:
        git_res, git_trace = await mcp_client.scan_local_git_commits(since_days=7, max_items=4)
        mcp_calls.append(git_trace)
        commit_items = git_res.get("items") or []

    for item in commit_items:
        key = (str(item.get("source")), str(item.get("ref_id")))
        if key not in seen_refs:
            workspace_evidence.append({**item, "linked": False})
            seen_refs.add(key)

    # 3. calendar-ledger-mcp：拉取账本历史版本轨迹
    ledger_versions, ledger_trace = await mcp_client.get_event_ledger(event_id=str(event.id))
    mcp_calls.append(ledger_trace)

    # 4. 轻量模型汇总精简会前提醒（异常时自动回退确定性模板）
    briefing_md = ""
    if settings.llm_api_key:
        try:
            local_start = (
                event.start_time.astimezone(get_local_tz()).strftime("%Y-%m-%d %H:%M")
                if event.start_time
                else "未指定"
            )
            prompt = (
                f"日程标题：{event.title}\n"
                f"开始时间：{local_start}\n"
                f"历史复盘：{reflections[:2]}\n"
                f"近期代码与文档进展：{workspace_evidence[:5]}\n"
                f"近期日程调整记录：{ledger_versions[-3:]}"
            )
            llm = ChatOpenAI(
                base_url=settings.llm_base_url,
                api_key=SecretStr(settings.llm_api_key),
                model=settings.llm_fast_model,
                temperature=0.2,
            )
            resp = await llm.ainvoke(
                [SystemMessage(content=BRIEFING_SYSTEM_PROMPT), HumanMessage(content=prompt)]
            )
            briefing_md = resp.content.strip() if isinstance(resp.content, str) else ""
        except Exception as exc:
            logger.warning("briefing_llm_fallback", error=str(exc))

    if not briefing_md:
        briefing_md = build_fallback_briefing_markdown(
            event_title=event.title,
            reflections=reflections,
            evidence=workspace_evidence,
            ledger_versions=ledger_versions,
        )

    payload: dict[str, Any] = {
        "event_id": str(event.id),
        "event_title": event.title,
        "start_time": event.start_time.isoformat() if event.start_time else None,
        "location": event.location,
        "authority_level": event.authority_level,
        "briefing_markdown": briefing_md,
        "previous_reflections": reflections[:2],
        "workspace_evidence": workspace_evidence[:6],
        "ledger_changes": ledger_versions[-5:],
        "mcp_calls": mcp_calls,
        "generated_at": get_now().isoformat(),
    }

    if dispatch_notification:
        time_str = (
            event.start_time.astimezone(get_local_tz()).strftime("%H:%M") if event.start_time else ""
        )
        await notifier.dispatch(
            event_type="briefing",
            title=f"会前提醒：{event.title}（{time_str} 开始）",
            body=briefing_md[:240],
            payload=payload,
            target_user=event.owner_username,
        )

    return payload