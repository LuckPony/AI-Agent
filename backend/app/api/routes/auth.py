from __future__ import annotations

import secrets
import string

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.captcha import (
    check_register_rate_limit,
    create_captcha,
    verify_and_consume_captcha,
)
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
    CaptchaResponse,
    LoginRequest,
    PairExchangeRequest,
    RegisterRequest,
    TokenResponse,
    UserInfoResponse,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])

_DEFAULT_NICKNAME_ALPHABET = string.ascii_letters + string.digits


def _generate_default_display_name() -> str:
    suffix = "".join(secrets.choice(_DEFAULT_NICKNAME_ALPHABET) for _ in range(6))
    return f"懂事助手{suffix}"


def _extract_client_ip(request: Request) -> str:
    real_ip = request.headers.get("x-real-ip", "").strip()
    if real_ip:
        return real_ip
    forwarded = request.headers.get("x-forwarded-for", "").strip()
    if forwarded:
        return forwarded.split(",", maxsplit=1)[0].strip()
    return request.client.host if request.client else "unknown"


@router.get("/captcha", response_model=CaptchaResponse)
async def get_register_captcha() -> CaptchaResponse:
    """签发一次性 SVG 图形验证码（绝不向前端暴露明文答案）。"""
    captcha_id, image_data_url, expires_in, _ = await create_captcha()
    return CaptchaResponse(
        captcha_id=captcha_id,
        image_data_url=image_data_url,
        expires_in=expires_in,
    )


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
async def register(
    payload: RegisterRequest,
    request: Request,
    session: AsyncSession = Depends(get_db),
) -> TokenResponse:
    client_ip = _extract_client_ip(request)
    if not await check_register_rate_limit(client_ip):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="注册过于频繁，请 10 分钟后再试。",
        )

    if not await verify_and_consume_captcha(payload.captcha_id, payload.captcha_code):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="图形验证码错误或已过期，请点击图片刷新后重试。",
        )

    repo = UserRepository(session)
    email = payload.username.strip().lower()
    if (
        await repo.get_by_username(email) is not None
        or email == settings.admin_username.strip().lower()
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="该邮箱已被注册，请直接登录或更换邮箱。",
        )

    display_name = payload.display_name.strip() or _generate_default_display_name()
    # 公共注册入口严格固定为普通用户角色，绝不提权为管理员
    try:
        user = await repo.create_user(
            username=email,
            password_hash=hash_password(payload.password),
            display_name=display_name,
            role="user",
        )
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="该邮箱已被注册，请直接登录或更换邮箱。",
        ) from exc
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
    raw_username = payload.username.strip()
    user = await repo.get_by_username(raw_username)
    if user is None and "@" in raw_username:
        user = await repo.get_by_username(raw_username.lower())

    wrong_cred_msg = (
        "管理员账号或密码错误。"
        if payload.portal == "admin"
        else "邮箱或密码错误，请核对后重试。"
    )

    if user is None:
        if not verify_admin_credentials(raw_username, payload.password):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=wrong_cred_msg,
            )
        user = await repo.ensure_admin_user()
    else:
        pw_ok = verify_password(payload.password, user.password_hash)
        if not pw_ok and user.username == settings.admin_username:
            pw_ok = verify_admin_credentials(raw_username, payload.password)
        if not pw_ok:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=wrong_cred_msg,
            )

    if payload.portal == "user" and user.role == "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="管理员账号请进入「我的 → 开发者管理与调试后台」单独登录。",
        )
    if payload.portal == "admin" and user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="该账号不是管理员，无权进入开发者后台。",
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
