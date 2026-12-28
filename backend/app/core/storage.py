from __future__ import annotations

import asyncio
import io
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Protocol

from minio import Minio

from app.core.config import settings


class StorageService(Protocol):
    async def ensure_bucket(self) -> None: ...
    async def upload_bytes(
        self,
        *,
        data: bytes,
        content_type: str,
        filename: str | None = None,
        prefix: str = "uploads",
    ) -> str: ...
    async def put_bytes_at_key(
        self,
        *,
        object_key: str,
        data: bytes,
        content_type: str,
    ) -> str: ...
    async def put_file_at_key(
        self,
        *,
        object_key: str,
        file_path: Path,
        content_type: str,
    ) -> str: ...
    async def download_bytes(self, object_key: str) -> bytes: ...
    async def presign_get_url(
        self,
        object_key: str,
        expires_seconds: int = 3600,
        response_headers: dict[str, str | list[str] | tuple[str]] | None = None,
    ) -> str: ...
    async def cleanup_expired_objects(
        self,
        prefixes: tuple[str, ...],
        max_age_seconds: int = 1800,
    ) -> int: ...
    async def check_health(self) -> bool: ...


class MinIOStorageService:
    """S3 兼容对象存储实现（开发期对接本地 MinIO，上云后改环境变量即可切换 OSS/R2/S3）。"""

    def __init__(self) -> None:
        self._bucket = settings.minio_bucket
        self._client = Minio(
            endpoint=settings.minio_endpoint,
            access_key=settings.minio_access_key,
            secret_key=settings.minio_secret_key,
            secure=settings.minio_secure,
            region="us-east-1",
        )
        # 使用公网/浏览器可达端点签发预签名 URL，允许内外网独立控制 HTTP/HTTPS
        public_secure = (
            settings.minio_secure
            if settings.minio_public_secure is None
            else settings.minio_public_secure
        )
        self._presign_client = Minio(
            endpoint=settings.minio_public_endpoint,
            access_key=settings.minio_access_key,
            secret_key=settings.minio_secret_key,
            secure=public_secure,
            region="us-east-1",
        )

    def _ensure_bucket_sync(self) -> None:
        if not self._client.bucket_exists(self._bucket):
            self._client.make_bucket(self._bucket)

    async def ensure_bucket(self) -> None:
        await asyncio.to_thread(self._ensure_bucket_sync)

    def _upload_sync(self, object_key: str, data: bytes, content_type: str) -> None:
        self._ensure_bucket_sync()
        stream = io.BytesIO(data)
        self._client.put_object(
            bucket_name=self._bucket,
            object_name=object_key,
            data=stream,
            length=len(data),
            content_type=content_type,
        )

    async def upload_bytes(
        self,
        *,
        data: bytes,
        content_type: str,
        filename: str | None = None,
        prefix: str = "uploads",
    ) -> str:
        ext = Path(filename or "file.bin").suffix.lower() or ".bin"
        object_key = f"{prefix}/{uuid.uuid4().hex}{ext}"
        await asyncio.to_thread(self._upload_sync, object_key, data, content_type)
        return object_key

    async def put_bytes_at_key(
        self,
        *,
        object_key: str,
        data: bytes,
        content_type: str,
    ) -> str:
        """按固定键覆盖写入对象（例如仅保留最新版本的桌面端安装包，不堆积历史文件）。"""
        await asyncio.to_thread(self._upload_sync, object_key, data, content_type)
        return object_key

    def _put_file_sync(self, object_key: str, file_path: Path, content_type: str) -> None:
        self._ensure_bucket_sync()
        self._client.fput_object(
            bucket_name=self._bucket,
            object_name=object_key,
            file_path=str(file_path),
            content_type=content_type,
        )

    async def put_file_at_key(
        self,
        *,
        object_key: str,
        file_path: Path,
        content_type: str,
    ) -> str:
        """流式按固定键覆盖上传本地文件（低内存占用）。"""
        await asyncio.to_thread(self._put_file_sync, object_key, file_path, content_type)
        return object_key

    def _download_sync(self, object_key: str) -> bytes:
        resp = self._client.get_object(bucket_name=self._bucket, object_name=object_key)
        try:
            return resp.read()
        finally:
            resp.close()
            resp.release_conn()

    async def download_bytes(self, object_key: str) -> bytes:
        return await asyncio.to_thread(self._download_sync, object_key)

    def _presign_sync(
        self,
        object_key: str,
        expires_seconds: int,
        response_headers: dict[str, str | list[str] | tuple[str]] | None = None,
    ) -> str:
        return self._presign_client.presigned_get_object(
            bucket_name=self._bucket,
            object_name=object_key,
            expires=timedelta(seconds=expires_seconds),
            response_headers=response_headers,
        )

    async def presign_get_url(
        self,
        object_key: str,
        expires_seconds: int = 3600,
        response_headers: dict[str, str | list[str] | tuple[str]] | None = None,
    ) -> str:
        return await asyncio.to_thread(
            self._presign_sync, object_key, expires_seconds, response_headers
        )

    def _cleanup_expired_sync(self, prefixes: tuple[str, ...], max_age_seconds: int) -> int:
        if not self._client.bucket_exists(self._bucket):
            return 0
        cutoff = datetime.now(UTC) - timedelta(seconds=max_age_seconds)
        removed = 0
        for prefix in prefixes:
            for obj in self._client.list_objects(self._bucket, prefix=prefix, recursive=True):
                last_mod = getattr(obj, "last_modified", None)
                if last_mod is None:
                    continue
                if last_mod.tzinfo is None:
                    last_mod = last_mod.replace(tzinfo=UTC)
                if last_mod < cutoff:
                    self._client.remove_object(self._bucket, obj.object_name)
                    removed += 1
        return removed

    async def cleanup_expired_objects(
        self,
        prefixes: tuple[str, ...],
        max_age_seconds: int = 1800,
    ) -> int:
        return await asyncio.to_thread(self._cleanup_expired_sync, prefixes, max_age_seconds)

    def _health_sync(self) -> bool:
        self._client.bucket_exists(self._bucket)
        return True

    async def check_health(self) -> bool:
        return await asyncio.to_thread(self._health_sync)


storage_service: StorageService = MinIOStorageService()