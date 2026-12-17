"""FastAPI application entry point."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
from fastapi import FastAPI
from fastapi.responses import FileResponse, RedirectResponse
from sqlalchemy import text

from .config import get_llm_config, get_settings
from .db import create_all, get_engine, init_engine
from .errors import install_error_handlers
from .logging_setup import setup_logging
from .routers import analyses, email_connections, internal
from .services import watchdog

log = logging.getLogger("app")
STATIC = Path(__file__).resolve().parent / "static"


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    setup_logging(settings.LOG_LEVEL)
    for problem in settings.validate_runtime():
        log.warning("config: %s", problem)
    engine = get_llm_config().active(settings.LLM_ENGINE)
    log.info("LLM engine: %s (%s / %s)", engine.name, engine.provider, engine.model)
    init_engine(settings.DATABASE_URL)
    await create_all()
    task = asyncio.create_task(watchdog.run_forever()) if app.state.run_watchdog else None
    yield
    if task:
        task.cancel()
    await get_engine().dispose()


def create_app(*, run_watchdog: bool = True) -> FastAPI:
    app = FastAPI(
        title="Competitive Analysis API",
        version="0.1.0",
        description="Python backend that triggers a reusable n8n workflow, produces evidence-backed competitive "
                    "analysis reports with an LLM, and emails them from each customer's own connected Gmail account.",
        lifespan=lifespan,
    )
    app.state.run_watchdog = run_watchdog
    install_error_handlers(app)
    app.include_router(analyses.router)
    app.include_router(email_connections.router)
    app.include_router(internal.router)

    @app.get("/healthz", tags=["health"])
    async def healthz() -> dict:
        s = get_settings()
        db_ok = n8n_ok = False
        try:
            async with get_engine().connect() as conn:
                await conn.execute(text("SELECT 1"))
            db_ok = True
        except Exception:
            pass
        try:
            base = s.N8N_WEBHOOK_URL.split("/webhook")[0]
            async with httpx.AsyncClient(timeout=3) as client:
                n8n_ok = (await client.get(f"{base}/healthz")).status_code == 200
        except httpx.HTTPError:
            pass
        engine = get_llm_config().active(s.LLM_ENGINE)
        return {"status": "ok" if db_ok else "degraded", "database": db_ok, "n8n": n8n_ok,
                "llm_engine": f"{engine.name}:{engine.model}"}

    @app.get("/", include_in_schema=False)
    async def root() -> RedirectResponse:
        return RedirectResponse("/ui")

    @app.get("/ui", include_in_schema=False)
    async def ui() -> FileResponse:
        return FileResponse(STATIC / "index.html")

    return app


app = create_app()
