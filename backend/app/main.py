"""FastAPI application initialization, routing, and lifecycle management."""

from __future__ import annotations

import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.admin.router import router as admin_router
from app.core.config import get_settings
from app.core.db import assert_db_at_head, check_db_revision, engine
from app.users.router import router as users_router

logger = logging.getLogger(__name__)


class HealthResponse(BaseModel):
    """Health check response schema."""

    status: str
    database: str
    migration: str



async def perform_health_check(db_engine: AsyncEngine) -> tuple[int, dict[str, str]]:
    """Ping database via SELECT 1 and verify migration schema is at head revision."""
    # 1. Ping database: SELECT 1
    try:
        async with db_engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:
        logger.warning("Health check database ping failed: %s", exc)
        return (
            status.HTTP_503_SERVICE_UNAVAILABLE,
            {"status": "unhealthy", "database": "disconnected", "migration": "unknown"},
        )

    # 2. Check revision: check_db_revision(db_engine)
    try:
        is_at_head, msg = await check_db_revision(db_engine)
    except Exception as exc:
        logger.warning("Health check revision check failed: %s", exc)
        return (
            status.HTTP_503_SERVICE_UNAVAILABLE,
            {"status": "unhealthy", "database": "connected", "migration": "mismatched"},
        )

    if not is_at_head:
        logger.warning("Health check database not at head: %s", msg)
        return (
            status.HTTP_503_SERVICE_UNAVAILABLE,
            {"status": "unhealthy", "database": "connected", "migration": "mismatched"},
        )

    return (
        status.HTTP_200_OK,
        {"status": "ok", "database": "connected", "migration": "head"},
    )


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Application lifespan managing startup schema assertions and teardown."""
    settings = get_settings()
    if settings.env != "test":
        await assert_db_at_head(engine)
    yield


app = FastAPI(
    title="Media Tracker API",
    description="Self-hosted Trakt replacement for Movies, TV, and Anime",
    version="0.1.0",
    lifespan=lifespan,
)

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/healthz", tags=["health"], response_model=HealthResponse)
async def healthz() -> JSONResponse:
    """Unauthenticated health check endpoint verifying DB connectivity and schema migration head."""
    status_code, payload = await perform_health_check(engine)
    return JSONResponse(status_code=status_code, content=payload)


# Mount API routers
app.include_router(users_router, prefix="/api/v1")
app.include_router(admin_router, prefix="/api/v1")


def _resolve_spa_static_dir() -> Path | None:
    container_static = Path("/app/static")
    if container_static.is_dir():
        return container_static
    local_build = Path(__file__).resolve().parent.parent.parent / "frontend" / "build"
    if local_build.is_dir():
        return local_build
    return None


_static_dir = _resolve_spa_static_dir()
if _static_dir is not None:
    _assets_dir = _static_dir / "_app"
    if _assets_dir.is_dir():
        app.mount("/_app", StaticFiles(directory=_assets_dir), name="spa_assets")


@app.get("/{full_path:path}", include_in_schema=False, response_model=None)
async def serve_spa_route(full_path: str) -> Response:
    """Serve static files from SPA build directory with index.html fallback for client routing."""
    if full_path.startswith("api/") or full_path == "api" or full_path == "healthz":
        return JSONResponse(status_code=status.HTTP_404_NOT_FOUND, content={"detail": "Not Found"})
    sdir = _resolve_spa_static_dir()
    if sdir is None:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content={"detail": "Not Found"},
        )
    target_file = sdir / full_path
    if full_path and target_file.is_file():
        return FileResponse(target_file)
    html_candidate = sdir / f"{full_path}.html"
    if full_path and html_candidate.is_file():
        return FileResponse(html_candidate)
    index_file = sdir / "index.html"
    if index_file.is_file():
        return FileResponse(index_file)
    return JSONResponse(
        status_code=status.HTTP_404_NOT_FOUND,
        content={"detail": "SPA index.html not found"},
    )

