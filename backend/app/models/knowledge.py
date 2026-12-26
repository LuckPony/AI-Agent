from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

EMBEDDING_VECTOR_DIM = 1536


class EventReflection(Base):
    """事件后复盘感悟与遗留问题知识库表（内置 pgvector 向量列支持语义召回）。"""

    __tablename__ = "event_reflections"
    __table_args__ = (
        Index("idx_event_reflections_event_id", "event_id"),
        Index("idx_event_reflections_category_created", "category", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    event_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("events.id", ondelete="CASCADE"),
        nullable=False,
    )
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    open_issues: Mapped[list[str]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    actual_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    category: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        default="general",
        server_default=text("'general'"),
    )
    audio_object_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    embedding: Mapped[Any] = mapped_column(Vector(EMBEDDING_VECTOR_DIM), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class VoiceJob(Base):
    """ARQ 异步语音转写任务表（追踪 MinIO 音频存证与 ASR 转写状态）。"""

    __tablename__ = "voice_jobs"
    __table_args__ = (
        Index("idx_voice_jobs_status_created", "status", "created_at"),
        Index("idx_voice_jobs_owner_created", "owner_username", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    owner_username: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        default="admin",
        server_default=text("'admin'"),
    )
    object_key: Mapped[str] = mapped_column(Text, nullable=False)
    filename: Mapped[str | None] = mapped_column(String(255), nullable=True)
    content_type: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        default="audio/webm",
        server_default=text("'audio/webm'"),
    )
    mode: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="chat",
        server_default=text("'chat'"),
    )
    event_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("events.id", ondelete="SET NULL"),
        nullable=True,
    )
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="queued",
        server_default=text("'queued'"),
    )
    transcript: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )