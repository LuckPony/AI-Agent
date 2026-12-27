from __future__ import annotations

import re
from typing import Literal

from pydantic import AliasChoices, BaseModel, Field, field_validator

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_SPACE_RE = re.compile(r"\s")


class CaptchaResponse(BaseModel):
    captcha_id: str
    image_data_url: str
    expires_in: int = 180


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)
    portal: Literal["any", "user", "admin"] = "any"

    @field_validator("username", "password")
    @classmethod
    def _reject_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("账号和密码不能为空。")
        return value


class RegisterRequest(BaseModel):
    username: str = Field(
        validation_alias=AliasChoices("email", "username"),
        min_length=5,
        max_length=64,
    )
    password: str = Field(min_length=6, max_length=64)
    display_name: str = Field(default="", max_length=64)
    captcha_id: str = Field(min_length=8, max_length=64)
    captcha_code: str = Field(min_length=4, max_length=8)

    @field_validator("username", mode="before")
    @classmethod
    def _normalize_email(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip().lower()
        return value

    @field_validator("captcha_code", mode="before")
    @classmethod
    def _strip_captcha(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip()
        return value

    @field_validator("username")
    @classmethod
    def _validate_email_format(cls, value: str) -> str:
        if not _EMAIL_RE.match(value):
            raise ValueError("请输入有效的邮箱地址（如 name@example.com）。")
        return value

    @field_validator("password")
    @classmethod
    def _validate_password_policy(cls, value: str) -> str:
        if _SPACE_RE.search(value):
            raise ValueError("密码不能包含空格或空白字符。")
        if not value.strip():
            raise ValueError("密码不能为空。")
        return value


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
