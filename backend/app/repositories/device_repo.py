from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.crypto import decrypt_secret, encrypt_secret
from app.models.device import DevicePairRequest, UserDevice

_PAIR_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"


def _sha256_hex(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _generate_pair_code(length: int = 6) -> str:
    return "".join(secrets.choice(_PAIR_ALPHABET) for _ in range(length))


class DeviceRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create_pair_request(
        self,
        *,
        device_name: str,
        hostname: str = "",
        os_info: str = "",
        ttl_minutes: int = 5,
    ) -> tuple[DevicePairRequest, str]:
        poll_secret = secrets.token_urlsafe(24)
        code = _generate_pair_code(6)
        for _ in range(5):
            existing = await self.get_pair_by_code(code)
            if existing is None:
                break
            code = _generate_pair_code(6)

        req = DevicePairRequest(
            code=code,
            device_name=device_name.strip() or hostname.strip() or "我的电脑",
            hostname=hostname.strip(),
            os_info=os_info.strip(),
            poll_secret_hash=_sha256_hex(poll_secret),
            status="pending",
            expires_at=datetime.now(UTC) + timedelta(minutes=ttl_minutes),
        )
        self._session.add(req)
        await self._session.commit()
        await self._session.refresh(req)
        return req, poll_secret

    async def get_pair_by_code(self, code: str) -> DevicePairRequest | None:
        cleaned = code.strip().upper()
        if not cleaned:
            return None
        stmt = select(DevicePairRequest).where(DevicePairRequest.code == cleaned)
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def approve_pair_request(
        self,
        *,
        code: str,
        owner_username: str,
        custom_device_name: str | None = None,
    ) -> UserDevice:
        pair = await self.get_pair_by_code(code)
        now = datetime.now(UTC)
        if pair is None:
            raise ValueError("未找到该配对码，请检查电脑端显示的配对码是否正确。")
        if pair.expires_at <= now:
            pair.status = "expired"
            await self._session.commit()
            raise ValueError("该配对码已过期，请在电脑端重新发起绑定。")
        if pair.status != "pending":
            raise ValueError("该配对码已被使用或失效。")

        raw_device_token = f"agt_{secrets.token_urlsafe(32)}"
        final_name = (
            custom_device_name.strip()
            if custom_device_name and custom_device_name.strip()
            else pair.device_name
        )

        device = UserDevice(
            owner_username=owner_username,
            device_name=final_name,
            hostname=pair.hostname,
            os_info=pair.os_info,
            token_hash=_sha256_hex(raw_device_token),
            capabilities_json=[],
            allowed_dirs_json=[],
            is_revoked=False,
        )
        self._session.add(device)
        await self._session.flush()

        pair.status = "approved"
        pair.approved_owner = owner_username
        pair.issued_device_id = device.id
        pair.issued_token_encrypted = encrypt_secret(
            raw_device_token,
            aad=f"device_pair:{pair.code}",
        )
        await self._session.commit()
        await self._session.refresh(device)
        return device

    async def poll_and_claim_pair(
        self,
        *,
        code: str,
        poll_secret: str,
    ) -> tuple[str, UserDevice | None, str | None]:
        pair = await self.get_pair_by_code(code)
        if pair is None:
            return "expired", None, None

        if not hmac.compare_digest(pair.poll_secret_hash, _sha256_hex(poll_secret)):
            raise PermissionError("轮询凭据校验失败。")

        now = datetime.now(UTC)
        if pair.status == "pending":
            if pair.expires_at <= now:
                pair.status = "expired"
                await self._session.commit()
                return "expired", None, None
            return "pending", None, None

        if pair.status == "approved" and pair.issued_device_id and pair.issued_token_encrypted:
            raw_token = decrypt_secret(
                pair.issued_token_encrypted,
                aad=f"device_pair:{pair.code}",
            )
            device = await self._session.get(UserDevice, pair.issued_device_id)
            pair.status = "claimed"
            pair.issued_token_encrypted = None
            await self._session.commit()
            return "approved", device, raw_token

        return pair.status, None, None

    async def authenticate_device(
        self,
        *,
        device_id: uuid.UUID,
        raw_token: str,
    ) -> UserDevice | None:
        device = await self._session.get(UserDevice, device_id)
        if device is None or device.is_revoked:
            return None
        if not hmac.compare_digest(device.token_hash, _sha256_hex(raw_token)):
            return None
        return device

    async def update_device_runtime(
        self,
        device_id: uuid.UUID,
        *,
        hostname: str | None = None,
        os_info: str | None = None,
        capabilities: list[str] | None = None,
        allowed_dirs: list[str] | None = None,
    ) -> None:
        device = await self._session.get(UserDevice, device_id)
        if device is None:
            return
        device.last_seen_at = datetime.now(UTC)
        if hostname is not None and hostname.strip():
            device.hostname = hostname.strip()[:120]
        if os_info is not None and os_info.strip():
            device.os_info = os_info.strip()[:160]
        if capabilities is not None:
            device.capabilities_json = list(capabilities)
        if allowed_dirs is not None:
            device.allowed_dirs_json = list(allowed_dirs)
        await self._session.commit()

    async def list_devices(self, owner_username: str) -> list[UserDevice]:
        stmt = (
            select(UserDevice)
            .where(
                UserDevice.owner_username == owner_username,
                UserDevice.is_revoked.is_(False),
            )
            .order_by(UserDevice.created_at.desc())
        )
        return list((await self._session.execute(stmt)).scalars().all())

    async def get_device(
        self,
        device_id: uuid.UUID,
        *,
        owner_username: str,
    ) -> UserDevice | None:
        stmt = select(UserDevice).where(
            UserDevice.id == device_id,
            UserDevice.owner_username == owner_username,
            UserDevice.is_revoked.is_(False),
        )
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def rename_device(
        self,
        device_id: uuid.UUID,
        *,
        owner_username: str,
        device_name: str,
    ) -> UserDevice | None:
        device = await self.get_device(device_id, owner_username=owner_username)
        if device is None:
            return None
        device.device_name = device_name.strip()
        await self._session.commit()
        await self._session.refresh(device)
        return device

    async def revoke_device(
        self,
        device_id: uuid.UUID,
        *,
        owner_username: str,
    ) -> bool:
        device = await self.get_device(device_id, owner_username=owner_username)
        if device is None:
            return False
        device.is_revoked = True
        await self._session.commit()
        return True