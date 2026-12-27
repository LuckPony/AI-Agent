from __future__ import annotations

import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.crypto import decrypt_secret, encrypt_secret, mask_secret
from app.core.security import hash_password
from app.models.event import Event
from app.models.user import DesktopPairingSession, User, UserIntegration


class UserRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_id(self, user_id: uuid.UUID) -> User | None:
        return await self._session.get(User, user_id)

    async def get_by_username(self, username: str) -> User | None:
        stmt = select(User).where(User.username == username.strip())
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def get_by_ics_token(self, token: str) -> User | None:
        stmt = select(User).where(User.ics_token == token.strip())
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def create_user(
        self,
        *,
        username: str,
        password_hash: str,
        display_name: str = "",
        role: str = "user",
        ics_token: str | None = None,
    ) -> User:
        user = User(
            username=username.strip(),
            display_name=display_name.strip() or username.strip(),
            password_hash=password_hash,
            role=role,
            ics_token=ics_token or secrets.token_urlsafe(24),
            daily_capacity_minutes=max(60, int(settings.daily_capacity_minutes)),
            nightly_rollover_hour=int(settings.nightly_rollover_hour),
            nightly_rollover_minute=int(settings.nightly_rollover_minute),
        )
        self._session.add(user)
        await self._session.commit()
        await self._session.refresh(user)
        return user

    async def ensure_admin_user(self) -> User:
        existing = await self.get_by_username(settings.admin_username)
        if existing is not None:
            return existing
        desired_ics = settings.ics_feed_token.strip()
        if desired_ics and await self.get_by_ics_token(desired_ics) is not None:
            desired_ics = secrets.token_urlsafe(24)
        pw_hash = (
            settings.admin_password_hash.strip()
            if settings.admin_password_hash.strip()
            else hash_password(settings.admin_password)
        )
        return await self.create_user(
            username=settings.admin_username,
            password_hash=pw_hash,
            display_name="管理员空间",
            role="admin",
            ics_token=desired_ics or secrets.token_urlsafe(24),
        )

    async def update_preferences(
        self,
        user: User,
        *,
        display_name: str | None = None,
        daily_capacity_minutes: int | None = None,
        nightly_rollover_hour: int | None = None,
        nightly_rollover_minute: int | None = None,
    ) -> User:
        if display_name is not None:
            user.display_name = display_name.strip() or user.username
        if daily_capacity_minutes is not None:
            user.daily_capacity_minutes = daily_capacity_minutes
        if nightly_rollover_hour is not None:
            user.nightly_rollover_hour = nightly_rollover_hour
        if nightly_rollover_minute is not None:
            user.nightly_rollover_minute = nightly_rollover_minute
        await self._session.commit()
        await self._session.refresh(user)
        return user

    async def list_all_users_with_stats(self) -> list[dict[str, Any]]:
        users_stmt = select(User).order_by(User.created_at.desc())
        users = list((await self._session.execute(users_stmt)).scalars().all())

        ev_stmt = (
            select(Event.owner_username, func.count(Event.id))
            .group_by(Event.owner_username)
        )
        ev_counts = {str(owner): int(cnt) for owner, cnt in (await self._session.execute(ev_stmt)).all()}

        int_stmt = (
            select(UserIntegration.user_id, func.count(UserIntegration.id))
            .group_by(UserIntegration.user_id)
        )
        int_counts = {
            uid: int(cnt) for uid, cnt in (await self._session.execute(int_stmt)).all()
        }

        return [
            {
                "id": str(u.id),
                "username": u.username,
                "display_name": u.display_name or u.username,
                "role": u.role,
                "event_count": ev_counts.get(u.username, 0),
                "integration_count": int_counts.get(u.id, 0),
                "created_at": u.created_at,
            }
            for u in users
        ]

    async def reset_password(self, user: User, new_password_hash: str) -> User:
        user.password_hash = new_password_hash
        await self._session.commit()
        await self._session.refresh(user)
        return user


class IntegrationRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_by_user(self, user_id: uuid.UUID) -> list[UserIntegration]:
        stmt = select(UserIntegration).where(UserIntegration.user_id == user_id)
        return list((await self._session.execute(stmt)).scalars().all())

    async def get_by_provider(
        self,
        user_id: uuid.UUID,
        provider: str,
    ) -> UserIntegration | None:
        stmt = select(UserIntegration).where(
            UserIntegration.user_id == user_id,
            UserIntegration.provider == provider,
        )
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def upsert_integration(
        self,
        *,
        user_id: uuid.UUID,
        provider: str,
        config_json: dict[str, Any],
        secret: str | None = None,
        clear_secret: bool = False,
        is_enabled: bool = True,
    ) -> UserIntegration:
        aad = f"{user_id}:{provider}"
        record = await self.get_by_provider(user_id, provider)
        if record is None:
            enc_secret: str | None = None
            mask_val: str | None = None
            if secret and secret.strip():
                enc_secret = encrypt_secret(secret, aad=aad)
                mask_val = mask_secret(secret)
            record = UserIntegration(
                user_id=user_id,
                provider=provider,
                config_json=dict(config_json),
                encrypted_secret=enc_secret,
                secret_mask=mask_val,
                is_enabled=is_enabled,
            )
            self._session.add(record)
        else:
            record.config_json = dict(config_json)
            record.is_enabled = is_enabled
            if clear_secret:
                record.encrypted_secret = None
                record.secret_mask = None
            elif secret is not None and secret.strip():
                record.encrypted_secret = encrypt_secret(secret, aad=aad)
                record.secret_mask = mask_secret(secret)
        await self._session.commit()
        await self._session.refresh(record)
        return record

    def get_decrypted_secret(self, record: UserIntegration) -> str | None:
        if not record.encrypted_secret:
            return None
        aad = f"{record.user_id}:{record.provider}"
        return decrypt_secret(record.encrypted_secret, aad=aad)

    async def delete_integration(self, user_id: uuid.UUID, provider: str) -> bool:
        record = await self.get_by_provider(user_id, provider)
        if record is None:
            return False
        await self._session.delete(record)
        await self._session.commit()
        return True


class PairingRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create_session(
        self,
        user_id: uuid.UUID,
        *,
        ttl_minutes: int = 15,
    ) -> DesktopPairingSession:
        session_obj = DesktopPairingSession(
            user_id=user_id,
            code=secrets.token_urlsafe(18),
            expires_at=datetime.now(UTC) + timedelta(minutes=ttl_minutes),
        )
        self._session.add(session_obj)
        await self._session.commit()
        await self._session.refresh(session_obj)
        return session_obj

    async def consume_code(self, code: str) -> User | None:
        cleaned = code.strip()
        if not cleaned:
            return None
        stmt = select(DesktopPairingSession).where(DesktopPairingSession.code == cleaned)
        pairing = (await self._session.execute(stmt)).scalar_one_or_none()
        if pairing is None or pairing.used_at is not None:
            return None
        now = datetime.now(UTC)
        if pairing.expires_at <= now:
            return None
        user = await self._session.get(User, pairing.user_id)
        if user is None:
            return None
        pairing.used_at = now
        await self._session.commit()
        return user
