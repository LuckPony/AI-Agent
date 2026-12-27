from __future__ import annotations

from datetime import datetime, timedelta
from enum import StrEnum

from pydantic import BaseModel, Field, field_validator, model_validator

from app.core.calendar_anchor import get_local_tz


class EventAction(StrEnum):
    CREATE = "create"
    UPDATE = "update"
    CANCEL = "cancel"
    QUERY = "query"
    WORKSPACE_QUERY = "workspace_query"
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

    action: EventAction
    title: str | None = Field(default=None, max_length=500)
    start_time: datetime | None = None
    end_time: datetime | None = None
    location: str | None = Field(default=None, max_length=300)
    notes: str | None = Field(default=None, max_length=2000)
    authority_level: AuthorityLevel = AuthorityLevel.MEDIUM
    is_hard_ddl: bool = False
    estimated_minutes: int = Field(default=60, ge=5, le=720)
    depends_on_titles: list[str] = Field(default_factory=list)
    query_scope: str | None = Field(default=None, max_length=32)
    reply_hint: str | None = Field(default=None, max_length=400)
    reason: str | None = Field(default=None, max_length=500)

    @model_validator(mode="before")
    @classmethod
    def _normalize_ignore_defaults(cls, data: object) -> object:
        """容错处理：action=ignore/query 时模型常将非必填字段置 null 或 0，回退默认值避免无谓自纠。"""
        if not isinstance(data, dict):
            return data
        copied = dict(data)
        if copied.get("action") in {"ignore", "query", "workspace_query"}:
            est = copied.get("estimated_minutes")
            if est is None or (isinstance(est, int) and est < 5):
                copied["estimated_minutes"] = 60
            if copied.get("authority_level") is None:
                copied["authority_level"] = "low"
            if copied.get("is_hard_ddl") is None:
                copied["is_hard_ddl"] = False
            if copied.get("depends_on_titles") is None:
                copied["depends_on_titles"] = []
        return copied

    @field_validator("title", "location", "notes", "query_scope", "reply_hint", "reason", mode="before")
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

    @model_validator(mode="after")
    def _backfill_start_time_for_deadline_only(self) -> ParsedIntentPayload:
        """若模型对“X点前截止”类硬DDL仅填了 end_time 而将 start_time 留空，自动回填至 start_time。"""
        if self.start_time is None and self.end_time is not None:
            self.start_time = self.end_time
            self.end_time = None
        return self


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
                "如果用户输入描述的是已经发生的过去事件，或该时刻今天已过且未要求改期，请将 action 设为 'ignore' 并在 reply_hint 中用友好中文提醒用户。"
            )

    return errors