from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class IntegrationProviderEnum(StrEnum):
    GITHUB = "github"
    NOTION = "notion"
    DEVICE_PROBE = "device_probe"
    FEISHU = "feishu"
    WEATHER = "weather"


class IntegrationRead(BaseModel):
    provider: str
    configured: bool
    has_secret: bool
    secret_mask: str | None = None
    is_enabled: bool = True
    config: dict[str, Any] = Field(default_factory=dict)
    updated_at: datetime | None = None


class IntegrationUpsertRequest(BaseModel):
    config: dict[str, Any] = Field(default_factory=dict)
    secret: str | None = Field(default=None, max_length=2048)
    clear_secret: bool = False
    is_enabled: bool = True


class UserProfileUpdateRequest(BaseModel):
    display_name: str | None = Field(default=None, max_length=64)
    daily_capacity_minutes: int | None = Field(default=None, ge=60, le=960)
    nightly_rollover_hour: int | None = Field(default=None, ge=0, le=23)
    nightly_rollover_minute: int | None = Field(default=None, ge=0, le=59)


class UserProfileSettingsResponse(BaseModel):
    username: str
    display_name: str
    role: str
    daily_capacity_minutes: int
    nightly_rollover_hour: int
    nightly_rollover_minute: int
    ics_path: str
    integrations: list[IntegrationRead] = Field(default_factory=list)


class PairingCodeResponse(BaseModel):
    code: str
    setup_path: str
    expires_at: datetime


class GithubOAuthStartResponse(BaseModel):
    oauth_configured: bool
    authorize_url: str | None = None
    callback_url: str
    guide: str


class WeatherCityCandidate(BaseModel):
    name: str
    region: str = ""
    country: str = ""
    latitude: float
    longitude: float


class WeatherCitySearchResponse(BaseModel):
    cities: list[WeatherCityCandidate] = Field(default_factory=list)


class WeatherPreviewResponse(BaseModel):
    city_name: str
    latitude: float
    longitude: float
    current_temp_c: float
    temp_max_c: float
    temp_min_c: float
    wind_speed_ms: float
    wind_level: str
    current_label: str
    daily_label: str
    icon: str
    precipitation_prob_max: int
    title: str
    body: str
    updated_at: str


class WeatherTestPushResponse(BaseModel):
    title: str
    body: str
    delivered_web_push: bool
    delivered_sse: bool