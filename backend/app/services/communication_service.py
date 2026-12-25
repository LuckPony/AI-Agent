from __future__ import annotations

from datetime import datetime

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from pydantic import SecretStr

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)

# 安全护栏：仅允许产出文本草稿，绝不挂载任何外部发信工具
DRAFT_SYSTEM_PROMPT = """你是个人日程沟通文案助手。
你的唯一职责是：根据日程变动情况，为用户起草一段礼貌、简洁、可直接复制发送给对方的中文沟通文案草稿（80~140字）。
严格约束：
1. 仅输出可直接发送的正文草稿，不要加多余标题或解释；
2. 语气得体、客观诚恳、明确给出变更后的时间或协商请求；
3. 你只负责起草文案，不能声称自己已经代发。"""


def build_fallback_draft(
    *,
    audience: str,
    scenario: str,
    proposed_time: datetime | None = None,
) -> str:
    time_hint = (
        f"建议调整至 {proposed_time.strftime('%m月%d日 %H:%M')}"
        if proposed_time is not None
        else "不知您看哪个时间段更方便"
    )
    return (
        f"{audience}您好，非常抱歉临时打扰。因日程安排调整（{scenario}），"
        f"{time_hint}，不知是否方便？如有任何不便请随时告知，我会优先配合您的时间，谢谢理解！"
    )


async def generate_communication_draft(
    *,
    audience: str,
    scenario: str,
    proposed_time: datetime | None = None,
) -> str:
    """使用轻量小模型 LLM_FAST_MODEL 生成建议沟通文案草稿；API 异常时自动回退确定性模板。"""
    if not settings.llm_api_key:
        return build_fallback_draft(
            audience=audience,
            scenario=scenario,
            proposed_time=proposed_time,
        )

    time_str = proposed_time.isoformat(timespec="minutes") if proposed_time else "待对方确认"
    user_prompt = f"沟通对象：{audience}\n变更事项与原因：{scenario}\n建议新时间：{time_str}"

    try:
        llm = ChatOpenAI(
            base_url=settings.llm_base_url,
            api_key=SecretStr(settings.llm_api_key),
            model=settings.llm_fast_model,
            temperature=0.3,
        )
        resp = await llm.ainvoke(
            [SystemMessage(content=DRAFT_SYSTEM_PROMPT), HumanMessage(content=user_prompt)]
        )
        text = resp.content.strip() if isinstance(resp.content, str) else ""
        return text or build_fallback_draft(
            audience=audience,
            scenario=scenario,
            proposed_time=proposed_time,
        )
    except Exception as exc:
        logger.warning("communication_draft_fallback", error=str(exc))
        return build_fallback_draft(
            audience=audience,
            scenario=scenario,
            proposed_time=proposed_time,
        )