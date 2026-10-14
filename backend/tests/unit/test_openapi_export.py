"""Tests for OpenAPI specification export and schema integrity."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.main import app
from scripts.export_openapi import export_openapi


def test_openapi_schema_contains_required_endpoints() -> None:
    """Verify that app.openapi() includes all essential M0 API endpoints and schemas."""
    schema = app.openapi()
    paths = schema.get("paths", {})

    expected_paths = [
        "/healthz",
        "/api/v1/me",
        "/api/v1/me/settings",
        "/api/v1/admin/jobs",
        "/api/v1/admin/jobs/lanes",
        "/api/v1/admin/cache",
        "/api/v1/admin/backups",
        "/api/v1/admin/ingestion-runs",
        "/api/v1/admin/overrides",
        "/api/v1/anime",
        "/api/v1/anime/{anilist_id}",
        "/api/v1/movies",
        "/api/v1/movies/{tmdb_id}",
        "/api/v1/tv",
        "/api/v1/tv/{tmdb_id}",
        "/api/v1/tv/{tmdb_id}/season/{season_number}",
    ]
    for path in expected_paths:
        assert path in paths, f"Missing path in OpenAPI schema: {path}"

    components = schema.get("components", {}).get("schemas", {})
    expected_components = [
        "HealthResponse",
        "UserResponse",
        "UserSettingsResponse",
        "UserSettingsUpdate",
        "LanesStatusResponse",
        "BackupHistoryResponse",
        "EnqueueJobRequest",
        "EnqueueJobResponse",
        "AnimeCatalogResponse",
        "AnimeDetailResponse",
        "IngestionRunsResponse",
        "ScreenCardItem",
        "ScreenPageResponse",
        "MovieDetailResponse",
        "ShowDetailResponse",
        "SeasonDetailResponse",
        "TmdbOverrideItem",
        "TmdbOverrideCreate",
        "TmdbOverridesResponse",
    ]
    for comp in expected_components:
        assert comp in components, f"Missing component in OpenAPI schema: {comp}"


def test_export_openapi_script(tmp_path: Path) -> None:
    """Verify that export_openapi writes deterministic JSON to target destination."""
    out_file = tmp_path / "openapi.json"
    schema = export_openapi(out_file)
    assert out_file.is_file()
    assert out_file.stat().st_size > 0

    with open(out_file, encoding="utf-8") as f:
        loaded = json.load(f)
    assert loaded == schema


def test_frontend_openapi_drift_guard() -> None:
    """Verify that committed frontend/openapi.json matches backend app.openapi() if present."""
    repo_root = Path(__file__).resolve().parent.parent.parent.parent
    frontend_openapi = repo_root / "frontend" / "openapi.json"

    if not frontend_openapi.exists():
        pytest.skip("frontend/openapi.json does not exist yet.")

    with open(frontend_openapi, encoding="utf-8") as f:
        committed_schema = json.load(f)

    current_schema = app.openapi()
    assert (
        committed_schema == current_schema
    ), "frontend/openapi.json is out of sync with backend app.openapi()! Run `npm run gen:api`."
