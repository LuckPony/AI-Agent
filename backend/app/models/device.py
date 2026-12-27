from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, Index, String, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class UserDevice(Base):
    """用户绑定的对端电脑设备（每台电脑拥有独立不可逆哈希令牌，支持一人多机与即时吊销）。"""

    __tablename__ = "user_devices"
    __table_args__ = (
        Index("idx_user_devices_owner_active", "owner_username", "is_revoked"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    owner_username: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    device_name: Mapped[str] = mapped_column(String(120), nullable=False)
    hostname: Mapped[str] = mapped_column(
        String(120),
        nullable=False,
        default="",
        server_default=text("''"),
    )
    os_info: Mapped[str] = mapped_column(
        String(160),
        nullable=False,
        default="",
        server_default=text("''"),
    )
    token_hash: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    capabilities_json: Mapped[list[str]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    allowed_dirs_json: Mapped[list[str]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    is_revoked: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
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


class DevicePairRequest(Base):
    """Tailscale 式电脑端配对申请（电脑发起短码 -> 网页点确认 -> 电脑一次性领取独立设备令牌）。"""

    __tablename__ = "device_pair_requests"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    code: Mapped[str] = mapped_column(String(16), nullable=False, unique=True, index=True)
    device_name: Mapped[str] = mapped_column(String(120), nullable=False)
    hostname: Mapped[str] = mapped_column(
        String(120),
        nullable=False,
        default="",
        server_default=text("''"),
    )
    os_info: Mapped[str] = mapped_column(
        String(160),
        nullable=False,
        default="",
        server_default=text("''"),
    )
    poll_secret_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="pending",
        server_default=text("'pending'"),
    )
    approved_owner: Mapped[str | None] = mapped_column(String(64), nullable=True)
    issued_device_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    issued_token_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    extra_meta: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )