import logging
import time
import uuid
from contextlib import asynccontextmanager
import psycopg
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from psycopg_pool import PoolTimeout

from app.api.deps import close_llm_providers, get_generation_llm, get_llm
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
    try:
        get_llm()
        get_generation_llm()
        yield
    finally:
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
async def unhandled(_: Request, exc: Exception) -> JSONResponse:
    log.exception("Unhandled error")
    return JSONResponse(status_code=500, content={"error": "internal_error",
                                                  "message": "Unexpected server error"})
