from __future__ import annotations

from typing import Any

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.core.logging import get_logger
from app.repositories.user_repo import IntegrationRepository, UserRepository

logger = get_logger(__name__)


def _allows_global_fallback(cleaned_owner: str) -> bool:
    return bool(cleaned_owner) and cleaned_owner == settings.admin_username


async def resolve_user_device_config(owner_username: str = "") -> dict[str, Any]:
    """按租户严格隔离地解析对端电脑设备配置（普通用户未绑定时绝不回退云端全局地址）。"""
    cleaned_owner = owner_username.strip()
    user_url = ""
    user_token = ""
    device_name = ""
    default_log_alias = ""
    decrypt_error: str | None = None

    if cleaned_owner:
        async with AsyncSessionLocal() as session:
            user = await UserRepository(session).get_by_username(cleaned_owner)
            if user is not None:
                int_repo = IntegrationRepository(session)
                record = await int_repo.get_by_provider(user.id, "device_probe")
                if record is not None and record.is_enabled:
                    cfg = dict(record.config_json or {})
                    user_url = str(cfg.get("mcp_url") or "").strip()
                    device_name = str(cfg.get("device_name") or "").strip()
                    default_log_alias = str(cfg.get("default_log_alias") or "").strip()
                    if record.encrypted_secret:
                        try:
                            user_token = (int_repo.get_decrypted_secret(record) or "").strip()
                        except Exception as exc:
                            logger.warning(
                                "device_secret_decrypt_failed",
                                owner=cleaned_owner,
                                error=str(exc),
                            )
                            decrypt_error = (
                                "已保存对端电脑口令，但解密失败，请前往「我的 → 对端电脑设备绑定」重新填写。"
                            )

    if decrypt_error:
        return {
            "configured": False,
            "mcp_url": "",
            "auth_token": "",
            "device_name": device_name,
            "default_log_alias": default_log_alias,
            "allow_local_fallback": False,
            "error": decrypt_error,
        }

    # 用户已绑定自己的对端电脑：禁用云端本地回退，避免查到 103 云服务器自己
    if user_url:
        return {
            "configured": True,
            "mcp_url": user_url,
            "auth_token": user_token,
            "device_name": device_name,
            "default_log_alias": default_log_alias,
            "allow_local_fallback": False,
            "error": None,
        }

    if _allows_global_fallback(cleaned_owner):
        return {
            "configured": True,
            "mcp_url": settings.mcp_device_url.strip(),
            "auth_token": settings.mcp_auth_token,
            "device_name": device_name or "默认实验电脑",
            "default_log_alias": default_log_alias or settings.device_default_log_alias.strip(),
            "allow_local_fallback": settings.mcp_auto_fallback_local,
            "error": None,
        }

    return {
        "configured": False,
        "mcp_url": "",
        "auth_token": "",
        "device_name": device_name,
        "default_log_alias": default_log_alias,
        "allow_local_fallback": False,
        "error": "你还没有绑定对端电脑，请先前往「我的 → 对端电脑设备绑定」完成配置。",
    }


async def resolve_user_notion_token(owner_username: str = "") -> str:
    """按租户严格隔离地解析 Notion Integration Token。"""
    cleaned_owner = owner_username.strip()
    if cleaned_owner:
        async with AsyncSessionLocal() as session:
            user = await UserRepository(session).get_by_username(cleaned_owner)
            if user is not None:
                int_repo = IntegrationRepository(session)
                record = await int_repo.get_by_provider(user.id, "notion")
                if record is not None and record.is_enabled and record.encrypted_secret:
                    try:
                        token = (int_repo.get_decrypted_secret(record) or "").strip()
                        if token:
                            return token
                    except Exception as exc:
                        logger.warning(
                            "notion_secret_decrypt_failed",
                            owner=cleaned_owner,
                            error=str(exc),
                        )
                        return ""

    if _allows_global_fallback(cleaned_owner):
        return settings.notion_token.strip()
    return ""


async def resolve_user_feishu_webhook(owner_username: str = "") -> str:
    """按租户严格隔离地解析飞书自定义机器人 Webhook 地址。"""
    cleaned_owner = owner_username.strip()
    if cleaned_owner:
        async with AsyncSessionLocal() as session:
            user = await UserRepository(session).get_by_username(cleaned_owner)
            if user is not None:
                int_repo = IntegrationRepository(session)
                record = await int_repo.get_by_provider(user.id, "feishu")
                if record is not None and record.is_enabled:
                    if record.encrypted_secret:
                        try:
                            webhook = (int_repo.get_decrypted_secret(record) or "").strip()
                            if webhook:
                                return webhook
                        except Exception as exc:
                            logger.warning(
                                "feishu_secret_decrypt_failed",
                                owner=cleaned_owner,
                                error=str(exc),
                            )
                            return ""
                    fallback_cfg = str((record.config_json or {}).get("webhook_url") or "").strip()
                    if fallback_cfg:
                        return fallback_cfg

    if _allows_global_fallback(cleaned_owner):
        return settings.feishu_webhook_url.strip()
    return ""
