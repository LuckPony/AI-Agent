from __future__ import annotations

import asyncio
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import (
    admin,
    analytics,
    auth,
    chat,
    device,
    events,
    health,
    knowledge,
    schedule,
    traces,
    workspace,
)
from app.api.routes import settings as settings_route
from app.core.checkpointer import close_checkpointer, init_checkpointer
from app.core.config import settings
from app.core.database import dispose_engine
from app.core.logging import configure_logging, get_logger, request_id_ctx_var
from app.core.redis_lock import close_redis
from app.core.storage import storage_service
from app.workers.scheduler import start_scheduler, stop_scheduler

configure_logging()
logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI):
    logger.info(
        "app_starting",
        env=settings.app_env,
        stage="V4-capacity-calibration-weekly-report-fullstack",
    )
    try:
        await init_checkpointer()
    except Exception as exc:
        logger.warning("checkpointer_init_warning", error=str(exc))
    try:
        await storage_service.ensure_bucket()
        logger.info("minio_bucket_ready", bucket=settings.minio_bucket)
    except Exception as exc:
        logger.warning("minio_init_warning", error=str(exc))
    try:
        start_scheduler()
    except Exception as exc:
        logger.warning("scheduler_init_warning", error=str(exc))
    yield
    stop_scheduler()
    for name, coro in (
        ("checkpointer", close_checkpointer()),
        ("redis", close_redis()),
        ("db_engine", dispose_engine()),
    ):
        try:
            await asyncio.wait_for(coro, timeout=2.0)
        except Exception as exc:
            logger.warning("shutdown_cleanup_timeout", resource=name, error=str(exc))
    logger.info("app_stopped")


app = FastAPI(
    title="AI 首席幕僚与跨设备个人 Agent (V4)",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def request_context_middleware(request: Request, call_next):
    req_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex
    token = request_id_ctx_var.set(req_id)
    start = time.perf_counter()
    try:
        response = await call_next(request)
        duration_ms = round((time.perf_counter() - start) * 1000, 1)
        response.headers["X-Request-ID"] = req_id
        logger.info(
            "http_request",
            method=request.method,
            path=request.url.path,
            status_code=response.status_code,
            duration_ms=duration_ms,
        )
        return response
    finally:
        request_id_ctx_var.reset(token)


app.include_router(health.router)
app.include_router(auth.router)
app.include_router(admin.router)
app.include_router(events.router)
app.include_router(chat.router)
app.include_router(traces.router)
app.include_router(schedule.router)
app.include_router(knowledge.router)
app.include_router(workspace.router)
app.include_router(device.router)
app.include_router(analytics.router)
app.include_router(settings_route.router)