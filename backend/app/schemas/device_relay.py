from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field


class DeviceRpcToolEnum(StrEnum):
    """允许经反向长连接下发至对端电脑的结构化能力白名单（严禁任意 Shell）。"""

    GET_SYSTEM_STATUS = "get_system_status"
    TAIL_LOG = "tail_log"
    LAUNCH_APP = "launch_app"
    LIST_DIR = "list_dir"
    READ_FILE = "read_file"
    WRITE_FILE = "write_file"
    MOVE_FILE = "move_file"
    TRASH_FILE = "trash_file"
    CAPTURE_SCREENSHOT = "capture_screenshot"
    SEND_FILE_TO_PHONE = "send_file_to_phone"
    GET_CLIPBOARD = "get_clipboard"
    SET_CLIPBOARD = "set_clipboard"
    SELF_UPDATE = "self_update"


class PairInitRequest(BaseModel):
    device_name: str = Field(min_length=1, max_length=120)
    hostname: str = Field(default="", max_length=120)
    os_info: str = Field(default="", max_length=160)


class PairInitResponse(BaseModel):
    code: str
    poll_secret: str
    verify_url: str
    expires_at: datetime


class PairInfoResponse(BaseModel):
    code: str
    device_name: str
    hostname: str
    os_info: str
    status: str
    expires_at: datetime


class PairApproveRequest(BaseModel):
    code: str = Field(min_length=4, max_length=16)
    device_name: str | None = Field(default=None, max_length=120)


class PairApproveResponse(BaseModel):
    device_id: UUID
    device_name: str
    owner_username: str
    status: str = "approved"


class PairPollRequest(BaseModel):
    code: str = Field(min_length=4, max_length=16)
    poll_secret: str = Field(min_length=16, max_length=128)


class PairPollResponse(BaseModel):
    status: str  # pending | approved | expired | claimed
    device_id: UUID | None = None
    device_name: str | None = None
    device_token: str | None = None
    owner_username: str | None = None


class UserDeviceRead(BaseModel):
    id: UUID
    device_name: str
    hostname: str
    os_info: str
    is_online: bool = False
    capabilities: list[str] = Field(default_factory=list)
    allowed_dirs: list[str] = Field(default_factory=list)
    agent_version: str | None = None
    last_seen_at: datetime | None = None
    created_at: datetime


class DeviceListResponse(BaseModel):
    devices: list[UserDeviceRead] = Field(default_factory=list)


class DeviceRenameRequest(BaseModel):
    device_name: str = Field(min_length=1, max_length=120)


class DeviceRpcRequest(BaseModel):
    tool: DeviceRpcToolEnum
    args: dict[str, Any] = Field(default_factory=dict)
    timeout_seconds: float = Field(default=20.0, ge=3.0, le=60.0)


class DeviceRpcResponse(BaseModel):
    device_id: UUID
    device_name: str
    tool: str
    ok: bool
    data: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None
    duration_ms: float = 0.0


class DesktopAgentReleaseResponse(BaseModel):
    available: bool
    version: str = ""
    tag: str = ""
    filename: str = "chief-agent.exe"
    size_bytes: int = 0
    sha256: str = ""
    published_at: str | None = None
    notes: str = ""
    source: str = "none"
    download_path: str = "/api/devices/agent/download"


class DeviceUpdateResponse(BaseModel):
    device_id: UUID
    device_name: str
    target_version: str
    ok: bool
    restarting: bool = False
    message: str = ""
    error: str | None = None