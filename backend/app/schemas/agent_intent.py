from __future__ import annotations

from datetime import datetime, timedelta
from enum import StrEnum

from pydantic import BaseModel, Field, field_validator

from app.core.calendar_anchor import get_local_tz


class EventAction(StrEnum):
    CREATE = "create"
    UPDATE = "update"
    CANCEL = "cancel"
    IGNORE = "ignore"


class AuthorityLevel(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class EventStatus(StrEnum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    DONE = "done"
    CANCELLED = "cancelled"
    BLOCKED = "blocked"


class ParsedIntentPayload(BaseModel):
    """第一层校验：Pydantic v2 结构与类型强约束契约。"""

    action: EventAction = Field(
        description="动作枚举：create(新建日程/待办) / update(修改) / cancel(取消) / ignore(闲聊、查询或已发生的过去事件)"
    )
    title: str | None = Field(default=None, max_length=500)
    start_time: datetime | None = Field(
        default=None,
        description="ISO-8601 带时区时间，例如 2026-12-25T10:00:00+08:00；模糊无时间待办可为 null",
    )
    end_time: datetime | None = Field(
        default=None,
        description="ISO-8601 带时区结束时间；未明确给出时为 null",
    )
    location: str | None = Field(default=None, max_length=300)
    notes: str | None = Field(default=None, max_length=2000)
    authority_level: AuthorityLevel = Field(
        default=AuthorityLevel.MEDIUM,
        description="high(正式会议/答辩/面试/教务硬截止) / medium(常规学习工作) / low(生活杂事/可灵活顺延)",
    )
    is_hard_ddl: bool = Field(
        default=False,
        description="是否为不可推迟的硬性截止时间或正式会议",
    )
    estimated_minutes: int = Field(
        default=60,
        ge=5,
        le=720,
        description="预估耗时（分钟，范围 5~720）",
    )
    depends_on_titles: list[str] = Field(
        default_factory=list,
        description="前置依赖任务标题列表（若消息提到“在某事之后/依赖某前置任务”）",
    )
    reason: str | None = Field(
        default=None,
        max_length=500,
        description="简短判断理由，尤其是 action=ignore 或时间判断依据",
    )

    @field_validator("title", "location", "notes", "reason", mode="before")
    @classmethod
    def _strip_empty_strings(cls, value: object) -> object:
        if isinstance(value, str):
            stripped = value.strip()
            return stripped if stripped else None
        return value

    @field_validator("start_time", "end_time", mode="after")
    @classmethod
    def _ensure_timezone(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=get_local_tz())
        return value


def validate_intent_semantics(
    payload: ParsedIntentPayload,
    now: datetime,
    past_grace_minutes: int = 5,
) -> list[str]:
    """第二层校验：确定性领域语义规则，返回所有违规原因供报错回喂自纠。"""
    errors: list[str] = []

    current = now if now.tzinfo is not None else now.replace(tzinfo=get_local_tz())
    earliest_allowed = current - timedelta(minutes=past_grace_minutes)

    if payload.action in {EventAction.CREATE, EventAction.UPDATE, EventAction.CANCEL}:
        if not payload.title:
            errors.append(
                f"当 action='{payload.action.value}' 时，title 不能为空，请提取简洁明确的事项标题。"
            )

    if payload.start_time is not None and payload.end_time is not None:
        if payload.end_time <= payload.start_time:
            errors.append(
                f"end_time ({payload.end_time.isoformat()}) 必须严格晚于 start_time ({payload.start_time.isoformat()})。"
            )

    if payload.action == EventAction.CREATE and payload.start_time is not None:
        if payload.start_time < earliest_allowed:
            errors.append(
                f"禁止创建早于当前时间的日程：解析出的 start_time={payload.start_time.isoformat()} "
                f"早于当前时间 {current.isoformat(timespec='seconds')}。"
                "如果用户输入描述的是已经发生的过去事件（如“昨天已经汇报完了”），或该时刻今天已过且用户未要求改期，请将 action 设为 'ignore' 并在 reason 中说明原因。"
            )

    if payload.action == EventAction.IGNORE and payload.start_time is not None:
        # ignore 不入库，但允许保留 None 以保持结构整洁
        pass

    return errors