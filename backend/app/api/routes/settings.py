from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.security import get_current_user, hash_password
from app.models.user import User, UserIntegration
from app.repositories.user_repo import (
    IntegrationRepository,
    PairingRepository,
    UserRepository,
)
from app.schemas.settings import (
    IntegrationProviderEnum,
    IntegrationRead,
    IntegrationUpsertRequest,
    PairingCodeResponse,
    UserProfileSettingsResponse,
    UserProfileUpdateRequest,
)

router = APIRouter(prefix="/api/settings", tags=["settings-phase-a"])


async def _get_or_provision_user(session: AsyncSession, username: str) -> User:
    repo = UserRepository(session)
    user = await repo.get_by_username(username)
    if user is not None:
        return user
    if username == settings.admin_username:
        return await repo.ensure_admin_user()
    return await repo.create_user(
        username=username,
        password_hash=hash_password(settings.admin_password),
        display_name=username,
    )


def _to_integration_read(
    provider: str,
    record: UserIntegration | None,
) -> IntegrationRead:
    if record is None:
        return IntegrationRead(
            provider=provider,
            configured=False,
            has_secret=False,
            secret_mask=None,
            is_enabled=False,
            config={},
            updated_at=None,
        )
    has_secret = bool(record.encrypted_secret)
    has_config = any(bool(v) for v in (record.config_json or {}).values())
    return IntegrationRead(
        provider=provider,
        configured=has_secret or has_config,
        has_secret=has_secret,
        secret_mask=record.secret_mask,
        is_enabled=record.is_enabled,
        config=dict(record.config_json or {}),
        updated_at=record.updated_at,
    )


@router.get("/profile", response_model=UserProfileSettingsResponse)
async def get_user_profile_settings(
    current_user: str = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> UserProfileSettingsResponse:
    """获取当前租户个人偏好、专属 .ics 日历订阅地址与全部第三方集成脱敏状态。"""
    user = await _get_or_provision_user(session, current_user)
    int_repo = IntegrationRepository(session)
    records = await int_repo.list_by_user(user.id)
    by_provider = {rec.provider: rec for rec in records}

    integrations = [
        _to_integration_read(prov.value, by_provider.get(prov.value))
        for prov in IntegrationProviderEnum
    ]
    return UserProfileSettingsResponse(
        username=user.username,
        display_name=user.display_name,
        role=user.role,
        daily_capacity_minutes=user.daily_capacity_minutes,
        nightly_rollover_hour=user.nightly_rollover_hour,
        nightly_rollover_minute=user.nightly_rollover_minute,
        ics_path=f"/api/calendar/feed.ics?token={user.ics_token}",
        integrations=integrations,
    )


@router.patch("/profile", response_model=UserProfileSettingsResponse)
async def update_user_profile_settings(
    payload: UserProfileUpdateRequest,
    current_user: str = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> UserProfileSettingsResponse:
    user = await _get_or_provision_user(session, current_user)
    user_repo = UserRepository(session)
    updated = await user_repo.update_preferences(
        user,
        display_name=payload.display_name,
        daily_capacity_minutes=payload.daily_capacity_minutes,
        nightly_rollover_hour=payload.nightly_rollover_hour,
        nightly_rollover_minute=payload.nightly_rollover_minute,
    )
    int_repo = IntegrationRepository(session)
    by_provider = {rec.provider: rec for rec in await int_repo.list_by_user(updated.id)}
    return UserProfileSettingsResponse(
        username=updated.username,
        display_name=updated.display_name,
        role=updated.role,
        daily_capacity_minutes=updated.daily_capacity_minutes,
        nightly_rollover_hour=updated.nightly_rollover_hour,
        nightly_rollover_minute=updated.nightly_rollover_minute,
        ics_path=f"/api/calendar/feed.ics?token={updated.ics_token}",
        integrations=[
            _to_integration_read(prov.value, by_provider.get(prov.value))
            for prov in IntegrationProviderEnum
        ],
    )


@router.put("/integrations/{provider}", response_model=IntegrationRead)
async def upsert_user_integration(
    provider: IntegrationProviderEnum,
    payload: IntegrationUpsertRequest,
    current_user: str = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> IntegrationRead:
    """Write-Only 加密写入租户私有集成配置（AES-256-GCM 绑定 user_id:provider AAD）。"""
    user = await _get_or_provision_user(session, current_user)
    repo = IntegrationRepository(session)
    record = await repo.upsert_integration(
        user_id=user.id,
        provider=provider.value,
        config_json=payload.config,
        secret=payload.secret,
        clear_secret=payload.clear_secret,
        is_enabled=payload.is_enabled,
    )
    return _to_integration_read(provider.value, record)


@router.delete("/integrations/{provider}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_user_integration(
    provider: IntegrationProviderEnum,
    current_user: str = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> None:
    user = await _get_or_provision_user(session, current_user)
    repo = IntegrationRepository(session)
    deleted = await repo.delete_integration(user.id, provider.value)
    if not deleted:
        raise HTTPException(status_code=404, detail="未找到该集成配置。")


@router.post("/pairing-code", response_model=PairingCodeResponse)
async def create_desktop_pairing_code(
    current_user: str = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> PairingCodeResponse:
    """生成 15 分钟有效的一次性电脑端宽屏绑定链接。"""
    user = await _get_or_provision_user(session, current_user)
    pairing_repo = PairingRepository(session)
    pairing = await pairing_repo.create_session(user.id, ttl_minutes=15)
    return PairingCodeResponse(
        code=pairing.code,
        setup_path=f"/setup/desktop?code={pairing.code}",
        expires_at=pairing.expires_at,
    )
