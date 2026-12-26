from __future__ import annotations

from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class RegisterRequest(BaseModel):
    username: str = Field(min_length=3, max_length=64, pattern=r"^[a-zA-Z0-9_.-]+$")
    password: str = Field(min_length=6, max_length=128)
    display_name: str = Field(default="", max_length=64)


class PairExchangeRequest(BaseModel):
    code: str = Field(min_length=8, max_length=64)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    username: str
    role: str = "user"
    display_name: str = ""


class UserInfoResponse(BaseModel):
    username: str
    display_name: str = ""
    role: str = "user"
    daily_capacity_minutes: int = 480
    nightly_rollover_hour: int = 21
    nightly_rollover_minute: int = 30
