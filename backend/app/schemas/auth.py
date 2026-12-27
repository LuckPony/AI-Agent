from __future__ import annotations

import re

from pydantic import BaseModel, Field, field_validator

_LETTER_RE = re.compile(r"[A-Za-z]")
_DIGIT_RE = re.compile(r"\d")
_SPACE_RE = re.compile(r"\s")


class CaptchaResponse(BaseModel):
    captcha_id: str
    image_data_url: str
    expires_in: int = 180


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("username", "password")
    @classmethod
    def _reject_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("用户名和密码不能为空。")
        return value


class RegisterRequest(BaseModel):
    username: str = Field(min_length=3, max_length=32, pattern=r"^[a-zA-Z0-9_.-]+$")
    password: str = Field(min_length=8, max_length=64)
    display_name: str = Field(default="", max_length=64)
    captcha_id: str = Field(min_length=8, max_length=64)
    captcha_code: str = Field(min_length=4, max_length=8)

    @field_validator("username", "captcha_code", mode="before")
    @classmethod
    def _strip_text(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip()
        return value

    @field_validator("password")
    @classmethod
    def _validate_password_strength(cls, value: str) -> str:
        if _SPACE_RE.search(value):
            raise ValueError("密码不能包含空格或空白字符。")
        if not (_LETTER_RE.search(value) and _DIGIT_RE.search(value)):
            raise ValueError("密码必须同时包含英文字母和数字。")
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
