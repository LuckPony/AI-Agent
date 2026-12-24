from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status

from app.core.security import (
    create_access_token,
    get_current_user,
    verify_admin_credentials,
)
from app.schemas.auth import LoginRequest, TokenResponse, UserInfoResponse

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/login", response_model=TokenResponse)
async def login(payload: LoginRequest) -> TokenResponse:
    if not verify_admin_credentials(payload.username, payload.password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="用户名或密码错误。",
        )
    token, expires_in = create_access_token(subject=payload.username)
    return TokenResponse(
        access_token=token,
        expires_in=expires_in,
        username=payload.username,
    )


@router.get("/me", response_model=UserInfoResponse)
async def get_me(current_user: str = Depends(get_current_user)) -> UserInfoResponse:
    return UserInfoResponse(username=current_user)