from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.security import (
    create_access_token,
    get_current_user,
    hash_password,
    verify_admin_credentials,
    verify_password,
)
from app.repositories.user_repo import PairingRepository, UserRepository
from app.schemas.auth import (
    LoginRequest,
    PairExchangeRequest,
    RegisterRequest,
    TokenResponse,
    UserInfoResponse,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
async def register(
    payload: RegisterRequest,
    session: AsyncSession = Depends(get_db),
) -> TokenResponse:
    repo = UserRepository(session)
    username = payload.username.strip()
    if await repo.get_by_username(username) is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="该用户名已被注册，请更换用户名或直接登录。",
        )

    role = "admin" if username == settings.admin_username else "user"
    user = await repo.create_user(
        username=username,
        password_hash=hash_password(payload.password),
        display_name=payload.display_name,
        role=role,
    )
    token, expires_in = create_access_token(subject=user.username, role=user.role)
    return TokenResponse(
        access_token=token,
        expires_in=expires_in,
        username=user.username,
        role=user.role,
        display_name=user.display_name,
    )


@router.post("/login", response_model=TokenResponse)
async def login(
    payload: LoginRequest,
    session: AsyncSession = Depends(get_db),
) -> TokenResponse:
    repo = UserRepository(session)
    username = payload.username.strip()
    user = await repo.get_by_username(username)

    if user is None:
        if not verify_admin_credentials(username, payload.password):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="用户名或密码错误。",
            )
        user = await repo.ensure_admin_user()
    else:
        pw_ok = verify_password(payload.password, user.password_hash)
        if not pw_ok and username == settings.admin_username:
            pw_ok = verify_admin_credentials(username, payload.password)
        if not pw_ok:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="用户名或密码错误。",
            )

    token, expires_in = create_access_token(subject=user.username, role=user.role)
    return TokenResponse(
        access_token=token,
        expires_in=expires_in,
        username=user.username,
        role=user.role,
        display_name=user.display_name,
    )


@router.post("/pair-exchange", response_model=TokenResponse)
async def exchange_pairing_code(
    payload: PairExchangeRequest,
    session: AsyncSession = Depends(get_db),
) -> TokenResponse:
    """一次性电脑端配对链接换取短期登录令牌，避免用户在手机小屏手动输入长凭证。"""
    pairing_repo = PairingRepository(session)
    user = await pairing_repo.consume_code(payload.code)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="配对链接已失效或已被使用，请在手机「我的」重新生成。",
        )
    token, expires_in = create_access_token(subject=user.username, role=user.role)
    return TokenResponse(
        access_token=token,
        expires_in=expires_in,
        username=user.username,
        role=user.role,
        display_name=user.display_name,
    )


@router.get("/me", response_model=UserInfoResponse)
async def get_me(
    current_user: str = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> UserInfoResponse:
    repo = UserRepository(session)
    user = await repo.get_by_username(current_user)
    if user is None and current_user == settings.admin_username:
        user = await repo.ensure_admin_user()
    if user is None:
        return UserInfoResponse(username=current_user, display_name=current_user)
    return UserInfoResponse(
        username=user.username,
        display_name=user.display_name,
        role=user.role,
        daily_capacity_minutes=user.daily_capacity_minutes,
        nightly_rollover_hour=user.nightly_rollover_hour,
        nightly_rollover_minute=user.nightly_rollover_minute,
    )
