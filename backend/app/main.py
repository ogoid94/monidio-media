"""FastAPI application initialization, routing, and lifecycle management."""

from __future__ import annotations

import logging
import mimetypes
import posixpath
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.admin.router import router as admin_router
from app.anime.router import router as anime_router
from app.boardgames.router import router as boardgames_router
from app.books.router import router as books_router
from app.books.service import close_openlibrary_client
from app.calendar.router import router as calendar_router
from app.core.config import get_settings
from app.core.db import assert_db_at_head, check_db_revision, engine
from app.core.errors import register_exception_handlers
from app.games.router import router as games_router
from app.games.service import close_igdb_client
from app.imports.router import router as imports_router
from app.screen.client import TmdbApiClient
from app.screen.router import router as screen_router
from app.stats.router import router as stats_router
from app.sync.router import router as sync_router
from app.tracking.router import router as tracking_router
from app.users.router import router as users_router

logger = logging.getLogger(__name__)

# Ensure consistent PWA asset MIME types across host OSes and slim containers
mimetypes.add_type("application/manifest+json", ".webmanifest")
mimetypes.add_type("application/javascript", ".js")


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
    if settings.env == "production" and not (
        settings.cf_access_aud.strip() and settings.cf_access_team_url
    ):
        raise RuntimeError(
            "CF_ACCESS_TEAM_DOMAIN and CF_ACCESS_AUD are required when ENV=production."
        )
    if settings.env != "test":
        await assert_db_at_head(engine)
    try:
        yield
    finally:
        await TmdbApiClient.close_shared_client()
        await close_openlibrary_client()
        await close_igdb_client()
        await engine.dispose()


settings = get_settings()
is_prod = settings.env == "production"

app = FastAPI(
    title="Media Tracker API",
    description="Self-hosted tracker for movies, TV, anime, books, board games and video games",
    version="0.1.0",
    lifespan=lifespan,
    docs_url=None if is_prod else "/docs",
    redoc_url=None if is_prod else "/redoc",
    openapi_url=None if is_prod else "/openapi.json",
)

register_exception_handlers(app)

if settings.env == "development":
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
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
app.include_router(screen_router, prefix="/api/v1")
app.include_router(anime_router, prefix="/api/v1")
app.include_router(books_router, prefix="/api/v1")
app.include_router(boardgames_router, prefix="/api/v1")
app.include_router(games_router, prefix="/api/v1")
app.include_router(calendar_router, prefix="/api/v1")
app.include_router(stats_router, prefix="/api/v1")
app.include_router(tracking_router, prefix="/api/v1")
app.include_router(imports_router, prefix="/api/v1")
app.include_router(sync_router, prefix="/api/v1")
app.include_router(admin_router, prefix="/api/v1")


def create_app() -> FastAPI:
    """Return the configured FastAPI application instance."""
    return app


def _resolve_spa_static_dir() -> Path | None:
    container_static = Path("/app/static")
    if container_static.is_dir():
        return container_static
    local_build = Path(__file__).resolve().parent.parent.parent / "frontend" / "build"
    if local_build.is_dir():
        return local_build
    return None


class SpaAssets(StaticFiles):
    """Build output: files under immutable/ have a content hash in their name."""

    def file_response(self, full_path: Any, *args: Any, **kwargs: Any) -> Response:
        response = super().file_response(full_path, *args, **kwargs)
        hashed = "immutable" in Path(full_path).parts
        response.headers["Cache-Control"] = (
            "public, max-age=31536000, immutable" if hashed else "no-cache"
        )
        return response


def _spa_file(path: Path) -> FileResponse:
    """Serve a page or root file. Without no-cache, a phone keeps opening the version from
    before an update, whose hashed files are gone from the server."""
    always_check = path.suffix in {".html", ".js", ".webmanifest"}
    return FileResponse(
        path, headers={"Cache-Control": "no-cache" if always_check else "public, max-age=86400"}
    )


_static_dir = _resolve_spa_static_dir()
if _static_dir is not None:
    _assets_dir = _static_dir / "_app"
    if _assets_dir.is_dir():
        app.mount("/_app", SpaAssets(directory=_assets_dir), name="spa_assets")


@app.get("/{full_path:path}", include_in_schema=False, response_model=None)
async def serve_spa_route(full_path: str) -> Response:
    """Serve SPA build static files with containment check and route fallback."""
    # 1. Normalize path separators and strip leading/trailing slashes
    clean_path = full_path.replace("\\", "/").strip("/")
    norm_path = posixpath.normpath("/" + clean_path).lstrip("/")

    # 2. Strict route isolation for API and health check endpoints
    if (
        norm_path == "api"
        or norm_path.startswith("api/")
        or norm_path == "healthz"
        or norm_path.startswith("healthz/")
    ):
        return JSONResponse(status_code=status.HTTP_404_NOT_FOUND, content={"detail": "Not Found"})

    # 3. Resolve static directory
    sdir = _resolve_spa_static_dir()
    if sdir is None:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content={"detail": "Not Found"},
        )

    resolved_sdir = sdir.resolve()

    # 4. Handle root route (GET /)
    if not clean_path:
        index_file = resolved_sdir / "index.html"
        if index_file.is_file():
            return _spa_file(index_file)
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content={"detail": "SPA index.html not found"},
        )

    # 5. Canonical containment verification for direct target file
    try:
        target_file = (resolved_sdir / clean_path).resolve()
    except (ValueError, OSError, RuntimeError):
        return JSONResponse(status_code=status.HTTP_404_NOT_FOUND, content={"detail": "Not Found"})

    if not target_file.is_relative_to(resolved_sdir):
        return JSONResponse(status_code=status.HTTP_404_NOT_FOUND, content={"detail": "Not Found"})

    # 6. Serve static file if it exists inside sdir
    if target_file.is_file():
        return _spa_file(target_file)

    # 7. Safe prerendered HTML candidate handling (.html)
    try:
        html_candidate = (resolved_sdir / f"{clean_path}.html").resolve()
        if html_candidate.is_relative_to(resolved_sdir) and html_candidate.is_file():
            return _spa_file(html_candidate)
    except (ValueError, OSError, RuntimeError):
        pass

    # 8. Prevent missing static assets from falling back to HTML (avoids MIME mismatch)
    ext = target_file.suffix.lower()
    if ext and ext != ".html":
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content={"detail": "Not Found"},
        )

    # 9. SPA fallback to index.html for client-side routing
    index_file = resolved_sdir / "index.html"
    if index_file.is_file():
        return _spa_file(index_file)

    return JSONResponse(
        status_code=status.HTTP_404_NOT_FOUND,
        content={"detail": "SPA index.html not found"},
    )

