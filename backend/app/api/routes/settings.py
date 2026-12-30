from __future__ import annotations

import ipaddress
import re
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode, urlparse

import httpx
import jwt
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.logging import get_logger
from app.core.notifier import notifier
from app.core.security import get_current_user
from app.models.user import User, UserIntegration
from app.repositories.user_repo import (
    IntegrationRepository,
    PairingRepository,
    UserRepository,
)
from app.schemas.settings import (
    GithubOAuthStartResponse,
    IntegrationProviderEnum,
    IntegrationRead,
    IntegrationUpsertRequest,
    PairingCodeResponse,
    UserProfileSettingsResponse,
    UserProfileUpdateRequest,
    WeatherCityCandidate,
    WeatherCitySearchResponse,
    WeatherPreviewResponse,
    WeatherTestPushResponse,
)
from app.services.weather_service import (
    fetch_weather_snapshot,
    format_weather_notification,
    search_cities,
)

logger = get_logger(__name__)

router = APIRouter(prefix="/api/settings", tags=["settings-phase-a"])


_GITHUB_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


def _validate_safe_outbound_url(
    raw_url: str,
    *,
    require_https: bool,
    allow_tailscale: bool,
    allow_loopback: bool = False,
) -> None:
    """校验用户配置的外呼 URL，防止 SSRF 探测云元数据或内网本地服务。"""
    parsed = urlparse(raw_url.strip())
    scheme = (parsed.scheme or "").lower()
    if require_https:
        if scheme != "https":
            raise HTTPException(status_code=400, detail="Webhook 地址必须使用 https:// 协议。")
    elif scheme not in {"http", "https"}:
        raise HTTPException(status_code=400, detail="服务地址仅支持 http:// 或 https:// 协议。")

    host = (parsed.hostname or "").strip().lower()
    if not host:
        raise HTTPException(status_code=400, detail="服务地址缺少合法主机名。")
    if host in {"localhost", "0.0.0.0", "::1"} or host.endswith(".local"):
        if not allow_loopback:
            raise HTTPException(status_code=400, detail="出于安全限制，不允许配置本机回环地址。")
        return

    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return

    # 始终禁止访问云元数据链路本地地址 169.254.0.0/16 / fe80::/10
    if ip.is_link_local or ip.is_multicast or ip.is_unspecified:
        raise HTTPException(status_code=400, detail="出于安全限制，不允许配置该保留网段地址。")
    if ip.is_loopback and not allow_loopback:
        raise HTTPException(status_code=400, detail="出于安全限制，不允许配置本机回环 IP。")
    if ip.is_private:
        in_tailscale = isinstance(ip, ipaddress.IPv4Address) and ip in ipaddress.ip_network(
            "100.64.0.0/10"
        )
        if not (allow_tailscale and in_tailscale) and not allow_loopback:
            raise HTTPException(
                status_code=400,
                detail="出于安全限制，不允许配置内网私有 IP 地址。",
            )


def _validate_integration_payload(
    provider: IntegrationProviderEnum,
    config_json: dict[str, Any],
    secret: str | None,
    is_admin: bool,
) -> None:
    if provider == IntegrationProviderEnum.FEISHU:
        for candidate in (secret, config_json.get("webhook_url")):
            if isinstance(candidate, str) and candidate.strip():
                _validate_safe_outbound_url(
                    candidate,
                    require_https=True,
                    allow_tailscale=False,
                    allow_loopback=False,
                )
    elif provider == IntegrationProviderEnum.DEVICE_PROBE:
        mcp_url = config_json.get("mcp_url")
        if isinstance(mcp_url, str) and mcp_url.strip():
            _validate_safe_outbound_url(
                mcp_url,
                require_https=False,
                allow_tailscale=True,
                allow_loopback=is_admin,
            )
    elif provider == IntegrationProviderEnum.GITHUB:
        repo = config_json.get("repo")
        if isinstance(repo, str) and repo.strip():
            cleaned = repo.strip()
            if ".." in cleaned or not _GITHUB_REPO_RE.fullmatch(cleaned):
                raise HTTPException(
                    status_code=400,
                    detail="GitHub 仓库格式不合法，应为 owner/repo（如 octocat/hello-world）。",
                )
    elif provider == IntegrationProviderEnum.WEATHER:
        try:
            lat = float(config_json.get("latitude", 0))
            lon = float(config_json.get("longitude", 0))
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=400, detail="天气位置经纬度格式不正确。") from exc
        if not (-90.0 <= lat <= 90.0) or not (-180.0 <= lon <= 180.0):
            raise HTTPException(status_code=400, detail="天气位置经纬度超出合法范围。")
        city = str(config_json.get("city_name") or "").strip()
        if len(city) > 64:
            raise HTTPException(status_code=400, detail="城市名称过长（不超过 64 字）。")


async def _get_or_provision_user(session: AsyncSession, username: str) -> User:
    repo = UserRepository(session)
    user = await repo.get_by_username(username)
    if user is not None:
        return user
    if username == settings.admin_username:
        return await repo.ensure_admin_user()
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="当前账号不存在或已失效，请重新登录。",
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


def _build_github_oauth_state(user_id: uuid.UUID) -> str:
    now = datetime.now(UTC)
    payload = {
        "purpose": "github_oauth",
        "uid": str(user_id),
        "nonce": secrets.token_urlsafe(12),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=10)).timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def _parse_github_oauth_state(state_token: str) -> uuid.UUID | None:
    try:
        payload: dict[str, Any] = jwt.decode(
            state_token,
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm],
        )
    except jwt.InvalidTokenError:
        return None
    if payload.get("purpose") != "github_oauth":
        return None
    raw_uid = payload.get("uid")
    if not isinstance(raw_uid, str):
        return None
    try:
        return uuid.UUID(raw_uid)
    except ValueError:
        return None


def _profile_redirect(params: dict[str, str]) -> RedirectResponse:
    base = settings.frontend_base_url.rstrip("/")
    query = urlencode({"tab": "profile", **params})
    return RedirectResponse(url=f"{base}/?{query}", status_code=status.HTTP_302_FOUND)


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
    _validate_integration_payload(
        provider=provider,
        config_json=payload.config,
        secret=payload.secret,
        is_admin=(user.username == settings.admin_username or user.role == "admin"),
    )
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


@router.get("/oauth/github/start", response_model=GithubOAuthStartResponse)
async def start_github_oauth(
    current_user: str = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> GithubOAuthStartResponse:
    """生成 GitHub 官方 OAuth 授权页面跳转链接；若尚未在服务端配置 OAuth App 则返回引导说明。"""
    client_id = settings.github_oauth_client_id.strip()
    client_secret = settings.github_oauth_client_secret.strip()
    callback_url = settings.github_oauth_redirect_uri.strip()

    if not client_id or not client_secret:
        return GithubOAuthStartResponse(
            oauth_configured=False,
            authorize_url=None,
            callback_url=callback_url,
            guide=(
                "当前服务器尚未配置 GitHub OAuth 应用。"
                "请前往 GitHub → Settings → Developer settings → OAuth Apps 新建应用，"
                f"将回调地址填为 {callback_url}，并将 Client ID / Client Secret 写入 backend/.env。"
                "也可以先展开下方「手动填写访问令牌」完成关联。"
            ),
        )

    user = await _get_or_provision_user(session, current_user)
    state_token = _build_github_oauth_state(user.id)
    query = urlencode(
        {
            "client_id": client_id,
            "redirect_uri": callback_url,
            "scope": "repo read:user",
            "state": state_token,
        }
    )
    return GithubOAuthStartResponse(
        oauth_configured=True,
        authorize_url=f"https://github.com/login/oauth/authorize?{query}",
        callback_url=callback_url,
        guide="点击后将跳转至 GitHub 官方页面完成授权，授权后自动返回本应用。",
    )


@router.get("/oauth/github/callback")
async def github_oauth_callback(
    code: str = Query(default=""),
    state: str = Query(default=""),
    error: str = Query(default=""),
    session: AsyncSession = Depends(get_db),
) -> RedirectResponse:
    """GitHub OAuth 授权回调：校验 state、换取 access_token 并加密写入当前租户配置。"""
    if error:
        logger.warning("github_oauth_cancelled", oauth_error=error)
        return _profile_redirect({"github": "cancelled"})

    user_id = _parse_github_oauth_state(state)
    if user_id is None or not code.strip():
        logger.warning(
            "github_oauth_invalid_state",
            has_code=bool(code.strip()),
            state_valid=user_id is not None,
        )
        return _profile_redirect({"github": "error", "reason": "invalid_state"})

    client_id = settings.github_oauth_client_id.strip()
    client_secret = settings.github_oauth_client_secret.strip()
    callback_url = settings.github_oauth_redirect_uri.strip()
    if not client_id or not client_secret:
        logger.warning("github_oauth_not_configured")
        return _profile_redirect({"github": "error", "reason": "not_configured"})

    user = await UserRepository(session).get_by_id(user_id)
    if user is None:
        logger.warning("github_oauth_user_not_found", user_id=str(user_id))
        return _profile_redirect({"github": "error", "reason": "user_not_found"})

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            token_resp = await client.post(
                "https://github.com/login/oauth/access_token",
                headers={"Accept": "application/json"},
                data={
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "code": code.strip(),
                    "redirect_uri": callback_url,
                },
            )
            token_resp.raise_for_status()
            token_data: dict[str, Any] = token_resp.json()
            access_token = str(token_data.get("access_token") or "").strip()
            if not access_token:
                logger.warning(
                    "github_oauth_token_exchange_failed",
                    user_id=str(user.id),
                    gh_error=str(token_data.get("error") or ""),
                    gh_error_desc=str(token_data.get("error_description") or ""),
                )
                return _profile_redirect({"github": "error", "reason": "token_exchange_failed"})

            gh_login = ""
            gh_avatar = ""
            user_resp = await client.get(
                "https://api.github.com/user",
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Accept": "application/vnd.github+json",
                },
            )
            if user_resp.is_success:
                gh_profile: dict[str, Any] = user_resp.json()
                gh_login = str(gh_profile.get("login") or "").strip()
                gh_avatar = str(gh_profile.get("avatar_url") or "").strip()
            else:
                logger.warning(
                    "github_oauth_user_fetch_failed",
                    user_id=str(user.id),
                    status_code=user_resp.status_code,
                )
    except Exception as exc:
        logger.warning(
            "github_oauth_network_error",
            user_id=str(user.id),
            error=str(exc),
        )
        return _profile_redirect({"github": "error", "reason": "network_error"})

    int_repo = IntegrationRepository(session)
    existing = await int_repo.get_by_provider(user.id, IntegrationProviderEnum.GITHUB.value)
    merged_config: dict[str, Any] = dict(existing.config_json or {}) if existing else {}
    merged_config["auth_mode"] = "oauth"
    if gh_login:
        merged_config["github_login"] = gh_login
    if gh_avatar:
        merged_config["avatar_url"] = gh_avatar

    await int_repo.upsert_integration(
        user_id=user.id,
        provider=IntegrationProviderEnum.GITHUB.value,
        config_json=merged_config,
        secret=access_token,
        is_enabled=True,
    )
    return _profile_redirect({"github": "connected", "login": gh_login})


# ===================== 天气城市检索、实时预览与测试推送 =====================


@router.get("/weather/search-city", response_model=WeatherCitySearchResponse)
async def search_weather_city(
    q: str = Query(..., min_length=1, max_length=64),
    _current_user: str = Depends(get_current_user),
) -> WeatherCitySearchResponse:
    try:
        rows = await search_cities(q, count=6)
    except Exception as exc:
        logger.warning("weather_city_search_failed", query=q, error=str(exc))
        raise HTTPException(status_code=502, detail="暂时无法连接城市搜索服务，请稍后重试。") from exc
    return WeatherCitySearchResponse(
        cities=[WeatherCityCandidate.model_validate(item) for item in rows]
    )


async def _resolve_user_weather_coords(
    session: AsyncSession,
    username: str,
    lat: float | None,
    lon: float | None,
    city: str | None,
) -> tuple[float, float, str]:
    if lat is not None and lon is not None:
        if not (-90.0 <= lat <= 90.0) or not (-180.0 <= lon <= 180.0):
            raise HTTPException(status_code=400, detail="经纬度超出合法范围。")
        return float(lat), float(lon), (city or "").strip()

    user = await _get_or_provision_user(session, username)
    rec = await IntegrationRepository(session).get_by_provider(
        user.id, IntegrationProviderEnum.WEATHER.value
    )
    if rec is None or not rec.config_json:
        raise HTTPException(status_code=404, detail="请先定位或选择城市后再预览天气。")
    cfg = rec.config_json
    try:
        saved_lat = float(cfg["latitude"])
        saved_lon = float(cfg["longitude"])
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="已保存的天气坐标异常，请重新设置。") from exc
    return saved_lat, saved_lon, str(cfg.get("city_name") or "").strip()


@router.get("/weather/preview", response_model=WeatherPreviewResponse)
async def preview_user_weather(
    lat: float | None = Query(default=None),
    lon: float | None = Query(default=None),
    city: str | None = Query(default=None, max_length=64),
    current_user: str = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> WeatherPreviewResponse:
    latitude, longitude, city_name = await _resolve_user_weather_coords(
        session, current_user, lat, lon, city
    )
    try:
        snap = await fetch_weather_snapshot(
            latitude=latitude, longitude=longitude, city_name=city_name
        )
    except Exception as exc:
        logger.warning("weather_preview_failed", user=current_user, error=str(exc))
        raise HTTPException(status_code=502, detail="拉取实时天气失败，请稍后重试。") from exc
    title, body = format_weather_notification(snap, slot="morning")
    return WeatherPreviewResponse(
        city_name=snap["city_name"],
        latitude=snap["latitude"],
        longitude=snap["longitude"],
        current_temp_c=snap["current_temp_c"],
        temp_max_c=snap["temp_max_c"],
        temp_min_c=snap["temp_min_c"],
        wind_speed_ms=snap["wind_speed_ms"],
        wind_level=snap["wind_level"],
        current_label=snap["current_label"],
        daily_label=snap["daily_label"],
        icon=snap["icon"],
        precipitation_prob_max=snap["precipitation_prob_max"],
        title=title,
        body=body,
        updated_at=snap["updated_at"],
    )


@router.post("/weather/test-push", response_model=WeatherTestPushResponse)
async def send_weather_test_push(
    current_user: str = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> WeatherTestPushResponse:
    latitude, longitude, city_name = await _resolve_user_weather_coords(
        session, current_user, None, None, None
    )
    try:
        snap = await fetch_weather_snapshot(
            latitude=latitude, longitude=longitude, city_name=city_name
        )
    except Exception as exc:
        logger.warning("weather_test_push_fetch_failed", user=current_user, error=str(exc))
        raise HTTPException(status_code=502, detail="拉取实时天气失败，请稍后重试。") from exc
    title, body = format_weather_notification(snap, slot="test")
    results = await notifier.dispatch(
        event_type="weather",
        title=title,
        body=body,
        payload={"weather": snap, "slot": "test"},
        target_user=current_user,
    )
    return WeatherTestPushResponse(
        title=title,
        body=body,
        delivered_web_push=bool(results.get("WebPushNotifier")),
        delivered_sse=bool(results.get("RedisSSENotifier")),
    )