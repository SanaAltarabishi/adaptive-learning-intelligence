import asyncio
import logging
import time
import uuid
from contextlib import asynccontextmanager
import psycopg
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from psycopg_pool import PoolTimeout

from app.api.deps import (
    close_llm_providers,
    get_change_bus,
    get_generation_llm,
    get_llm,
    preload_models,
)
from app.api.v1 import (
    auth,
    courses,
    health,
    learning,
    placement,
    plans,
    quiz,
    reports,
    stage_chat,
    stages,
    tutor,
)
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.logging import setup_logging

settings = get_settings()
setup_logging(settings.log_level)
log = logging.getLogger("app")


@asynccontextmanager
async def lifespan(_: FastAPI):
    bus = get_change_bus()
    try:
        get_llm()
        get_generation_llm()
        if get_settings().preload_models:
            try:
                await asyncio.to_thread(preload_models)
            except Exception:  # noqa: BLE001 - never block startup; models load lazily instead
                log.warning("model preload failed; will load on first use", exc_info=True)
        bus.start(asyncio.get_running_loop())
        yield
    finally:
        await asyncio.to_thread(bus.stop)
        await close_llm_providers()


app = FastAPI(title="Adaptive Learning Intelligence", version="0.3.0",
              lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins.split(","),
                   allow_methods=["*"], allow_headers=["*"])
for r in (health.router, auth.router, tutor.router, stages.router, quiz.router,
          stage_chat.router, reports.router, learning.router, placement.router,
          courses.router, plans.router):
    app.include_router(r, prefix="/api/v1")


@app.middleware("http")
async def request_log(request: Request, call_next):
    rid = uuid.uuid4().hex[:8]
    start = time.perf_counter()
    response = await call_next(request)
    log.info("rid=%s %s %s -> %s %.0fms", rid, request.method, request.url.path,
             response.status_code, (time.perf_counter() - start) * 1000)
    response.headers["X-Request-ID"] = rid
    return response


@app.exception_handler(AppError)
async def app_error(_: Request, exc: AppError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code,
                        content={"error": exc.code, "message": exc.message})


@app.exception_handler(psycopg.OperationalError)
@app.exception_handler(psycopg.InterfaceError)
@app.exception_handler(PoolTimeout)
async def database_unavailable(_: Request, exc: Exception) -> JSONResponse:
    log.warning("Database temporarily unavailable: %s", exc)
    return JSONResponse(
        status_code=503,
        content={"detail": "Database temporarily unavailable, please retry"},
        headers={"Retry-After": "2"},
    )


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception) -> JSONResponse:
    log.exception("Unhandled error")
    # This handler runs OUTSIDE the CORS middleware: without these headers the browser hides the
    # real 500 behind "Failed to fetch". Add them so the app shows a proper error.
    headers = {}
    origin = request.headers.get("origin")
    if origin and origin in settings.cors_origins.split(","):
        headers = {"Access-Control-Allow-Origin": origin, "Vary": "Origin"}
    return JSONResponse(status_code=500, headers=headers,
                        content={"error": "internal_error", "message": "Unexpected server error"})
