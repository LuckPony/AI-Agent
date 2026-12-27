from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.security import get_current_user, hash_password
from app.models.user import User
from app.repositories.user_repo import UserRepository
from app.schemas.admin import (
    AdminResetPasswordResponse,
    AdminUserItem,
    AdminUserListResponse,
)

router = APIRouter(prefix="/api/admin", tags=["admin"])

DEFAULT_RESET_PASSWORD = "123456"


async def require_admin_user(
    current_user: str = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> User:
    repo = UserRepository(session)
    user = await repo.get_by_username(current_user)
    if user is None and current_user == settings.admin_username:
        user = await repo.ensure_admin_user()
    if user is None or user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="需要管理员权限才能访问此接口。",
        )
    return user


@router.get("/users", response_model=AdminUserListResponse)
async def list_users(
    _admin: User = Depends(require_admin_user),
    session: AsyncSession = Depends(get_db),
) -> AdminUserListResponse:
    repo = UserRepository(session)
    rows = await repo.list_all_users_with_stats()
    items = [AdminUserItem.model_validate(row) for row in rows]
    return AdminUserListResponse(users=items, total=len(items))


@router.post(
    "/users/{user_id}/reset-password",
    response_model=AdminResetPasswordResponse,
)
async def reset_user_password(
    user_id: str,
    _admin: User = Depends(require_admin_user),
    session: AsyncSession = Depends(get_db),
) -> AdminResetPasswordResponse:
    try:
        target_uuid = uuid.UUID(user_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="用户 ID 格式无效。",
        ) from exc

    repo = UserRepository(session)
    target = await repo.get_by_id(target_uuid)
    if target is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="未找到该用户。",
        )
    if target.role == "admin":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="管理员密码请通过服务端环境变量修改。",
        )

    await repo.reset_password(target, hash_password(DEFAULT_RESET_PASSWORD))
    display = target.display_name or target.username
    return AdminResetPasswordResponse(
        user_id=str(target.id),
        username=target.username,
        display_name=display,
        default_password=DEFAULT_RESET_PASSWORD,
        message=f"已将「{display}」的密码重置为 {DEFAULT_RESET_PASSWORD}",
    )
