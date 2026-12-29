from __future__ import annotations

from app.core.calendar_anchor import build_anchored_calendar_table, get_now
from app.core.hashing import count_tokens
from app.graph import agent_graph as ag
from app.services.briefing_service import BRIEFING_SYSTEM_PROMPT
from app.services.communication_service import DRAFT_SYSTEM_PROMPT
from app.services.device_agent_service import _DEVICE_PLANNER_PROMPT


def test_real_prod_queries_hit_zero_token_or_casual_fast_path() -> None:
    # 0-token 路由：查 GitHub commit 与查近期日程
    assert ag._is_workspace_query("今天有多少commit") is True
    assert ag._is_workspace_query("我今天有多少提交") is True
    assert ag._is_query_schedule("我最近的安排怎么样") is True

    # 闲聊路由：命中轻量 casual_chat_node，不再误入昂贵的 parse_node
    assert ag._is_casual_chat("你能干些什么") is True
    assert ag._is_casual_chat("我感觉很多事都不顺利") is True
    assert ag._is_casual_chat("今天天气如何") is True

    # 精确率护栏：带明确建单/时间信号的句子不得被劫持
    assert ag._is_query_schedule("明天计划去健身") is False
    assert ag._is_query_schedule("今天晚上安排洗澡去") is False
    assert ag._is_workspace_query("明天下午3点提交代码") is False
    assert ag._is_casual_chat("今天天气如何，明天早上9点提醒我签到") is False


def test_system_prompts_stay_compact() -> None:
    cal = build_anchored_calendar_table(get_now())
    parse_prompt = ag.SYSTEM_PROMPT_TEMPLATE.format(calendar_table=cal)
    assert count_tokens(parse_prompt) <= 480
    assert count_tokens(cal) <= 210
    assert count_tokens(ag.CASUAL_CHAT_SYSTEM_PROMPT) <= 120
    assert count_tokens(ag.RECALL_SYSTEM_PROMPT) <= 110
    assert count_tokens(_DEVICE_PLANNER_PROMPT) <= 270
    assert count_tokens(BRIEFING_SYSTEM_PROMPT) <= 130
    assert count_tokens(DRAFT_SYSTEM_PROMPT) <= 90
