from __future__ import annotations

from fastapi import APIRouter

from app.core.config import settings
from app.core.database import check_db_connection
from app.core.redis_lock import check_redis_connection
from app.core.storage import storage_service
from app.schemas.event import HealthResponse

router = APIRouter(prefix="/api", tags=["health"])


@router.get("/health", response_model=HealthResponse)
async def health_check() -> HealthResponse:
    db_ok = False
    db_error: str | None = None
    try:
        db_ok = await check_db_connection()
    except Exception:
        db_error = "database_unavailable"

    redis_ok = False
    redis_error: str | None = None
    try:
        redis_ok = await check_redis_connection()
    except Exception:
        redis_error = "redis_unavailable"

    storage_ok = False
    storage_error: str | None = None
    try:
        storage_ok = await storage_service.check_health()
    except Exception:
        storage_error = "storage_unavailable"

    overall_status = "ok" if (db_ok and redis_ok and storage_ok) else "degraded"
    return HealthResponse(
        status=overall_status,
        stage="V3c-device-probe-mcp-enum-guard",
        database="postgresql+asyncpg+pgvector",
        db_connected=db_ok,
        db_error=db_error,
        redis="redis-7",
        redis_connected=redis_ok,
        redis_error=redis_error,
        storage="minio-s3",
        storage_connected=storage_ok,
        storage_error=storage_error,
        model=settings.llm_model,
    )