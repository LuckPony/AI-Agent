from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel


class AdminUserItem(BaseModel):
    id: str
    username: str
    display_name: str
    role: str
    event_count: int = 0
    integration_count: int = 0
    created_at: datetime


class AdminUserListResponse(BaseModel):
    users: list[AdminUserItem]
    total: int


class AdminResetPasswordResponse(BaseModel):
    user_id: str
    username: str
    display_name: str
    default_password: str = "123456"
    message: str
