from __future__ import annotations

import base64
import hashlib
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import settings

_VERSION_PREFIX = "v1:"
_NONCE_LEN = 12


def _derive_master_key() -> bytes:
    """派生 32 字节 AES-256 主密钥（生产务必在 .env 单独配置 MASTER_ENCRYPTION_KEY）。"""
    raw = settings.master_encryption_key.strip()
    if not raw:
        raw = f"{settings.jwt_secret_key}:phase-a-envelope-key"
    return hashlib.sha256(raw.encode("utf-8")).digest()


def encrypt_secret(plaintext: str, *, aad: str) -> str:
    """使用 AES-256-GCM 加密敏感凭证，并绑定租户/集成 AAD 防止密文跨行挪用。"""
    cleaned = plaintext.strip()
    if not cleaned:
        raise ValueError("待加密凭证不能为空。")
    nonce = os.urandom(_NONCE_LEN)
    aesgcm = AESGCM(_derive_master_key())
    ciphertext = aesgcm.encrypt(nonce, cleaned.encode("utf-8"), aad.encode("utf-8"))
    blob = base64.urlsafe_b64encode(nonce + ciphertext).decode("ascii")
    return f"{_VERSION_PREFIX}{blob}"


def decrypt_secret(blob: str, *, aad: str) -> str:
    """解密 AES-256-GCM 密文并校验 AAD 完整性。"""
    if not blob.startswith(_VERSION_PREFIX):
        raise ValueError("无效的密文格式或版本前缀。")
    encoded = blob[len(_VERSION_PREFIX) :]
    try:
        raw = base64.urlsafe_b64decode(encoded.encode("ascii"))
    except Exception as exc:
        raise ValueError("密文 Base64 解码失败。") from exc
    if len(raw) <= _NONCE_LEN:
        raise ValueError("密文长度不合法。")
    nonce, ciphertext = raw[:_NONCE_LEN], raw[_NONCE_LEN:]
    aesgcm = AESGCM(_derive_master_key())
    try:
        plaintext_bytes = aesgcm.decrypt(nonce, ciphertext, aad.encode("utf-8"))
    except InvalidTag as exc:
        raise ValueError("密文认证校验失败（密钥变更或 AAD 跨租户篡改）。") from exc
    return plaintext_bytes.decode("utf-8")


def mask_secret(secret: str | None) -> str | None:
    """生成前端安全展示的脱敏掩码（永远不回传明文）。"""
    if not secret:
        return None
    cleaned = secret.strip()
    if not cleaned:
        return None
    if len(cleaned) <= 8:
        return "****"
    return f"{cleaned[:4]}****{cleaned[-4:]}"
