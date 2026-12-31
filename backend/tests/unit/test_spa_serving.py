"""Unit tests for SPA static serving, path traversal defense, and route fallback behavior."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app


@pytest.mark.asyncio
async def test_spa_root_serves_index_html() -> None:
    """Verify that GET / returns the SPA index.html shell with 200 OK."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.get("/")
        assert res.status_code == 200
        assert "text/html" in res.headers.get("content-type", "")
        assert "Monidio Media" in res.text


@pytest.mark.asyncio
async def test_cache_headers_let_phones_pick_up_updates() -> None:
    """Pages are always re-checked, hashed files are kept, icons for a day (NF-2)."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        index = await client.get("/")
        for path in ("/", "/movies", "/movies/123", "/sw.js", "/manifest.webmanifest"):
            res = await client.get(path)
            assert res.headers["cache-control"] == "no-cache", path
        assert (await client.get("/_app/version.json")).headers["cache-control"] == "no-cache"
        assert (await client.get("/icon-192.png")).headers["cache-control"].endswith("86400")

        hashed = re.search(r"/_app/immutable/[^\"']+\.js", index.text)
        assert hashed is not None
        assert "immutable" in (await client.get(hashed[0])).headers["cache-control"]


@pytest.mark.asyncio
async def test_spa_prerendered_route_serves_html() -> None:
    """Verify that prerendered client route /about or /about.html serves 200 HTML."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.get("/about")
        assert res.status_code == 200
        assert "text/html" in res.headers.get("content-type", "")

        res_html = await client.get("/about.html")
        assert res_html.status_code == 200
        assert "text/html" in res_html.headers.get("content-type", "")

        res_movies = await client.get("/movies")
        assert res_movies.status_code == 200
        assert "text/html" in res_movies.headers.get("content-type", "")


@pytest.mark.asyncio
async def test_spa_dynamic_client_route_falls_back_to_index() -> None:
    """Verify that dynamic client route /movies/123 falls back to index.html with 200 OK."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.get("/movies/123")
        assert res.status_code == 200
        assert "text/html" in res.headers.get("content-type", "")
        assert "Monidio Media" in res.text

        res_anime = await client.get("/anime/12345")
        assert res_anime.status_code == 200
        assert "text/html" in res_anime.headers.get("content-type", "")
        assert "Monidio Media" in res_anime.text

        res_list = await client.get("/lists/00000000-0000-0000-0000-000000000001")
        assert res_list.status_code == 200
        assert "text/html" in res_list.headers.get("content-type", "")
        assert "Monidio Media" in res_list.text


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "attack_path",
    [
        "/..%2f..%2fbackend%2fpyproject.toml",
        "/..%2F..%2Fbackend%2Fpyproject.toml",
        "/..%5c..%5cbackend%2fpyproject.toml",
        "/..%2f..%2fbackend%2falembic.ini",
        "/..%2f..%2fpackage.json",
        "/..%2f..%2fbackend%2fpyproject",
        "/..%2f..%2f..%2fetc%2fpasswd",
        "/..%2f..%2f..%2fWindows%2fwin.ini",
        "/..%2fapi/v1/unknown",
    ],
)
async def test_path_traversal_attacks_return_404(attack_path: str) -> None:
    """Verify that URL-encoded and backslash directory traversal attempts return 404 JSON."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.get(attack_path)
        assert res.status_code == 404
        assert "application/json" in res.headers.get("content-type", "")
        assert res.json().get("detail") == "Not Found"
        # Verify no sensitive project tokens or configuration leaked
        assert "[project]" not in res.text
        assert "mediatracker" not in res.text


@pytest.mark.asyncio
async def test_raw_asgi_path_traversal_returns_404() -> None:
    """Verify that raw un-normalized ASGI path traversal (/../../...) returns 404 JSON."""
    scope = {
        "type": "http",
        "http_version": "1.1",
        "method": "GET",
        "path": "/../../backend/pyproject.toml",
        "raw_path": b"/../../backend/pyproject.toml",
        "headers": [],
        "query_string": b"",
    }
    events: list[dict[str, object]] = []

    async def receive() -> dict[str, object]:
        return {"type": "http.request"}

    async def send(event: dict[str, object]) -> None:
        events.append(event)

    await app(scope, receive, send)

    status_code: int | None = None
    for ev in events:
        if ev.get("type") == "http.response.start":
            status_code = ev.get("status")  # type: ignore[assignment]
    body = b"".join([ev.get("body", b"") for ev in events])  # type: ignore[misc]

    assert status_code == 404
    assert b"[project]" not in body


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "api_path",
    [
        "/api",
        "/api/",
        "//api",
        "//api/",
        "///api",
        "/api/v1/unknown_route_xyz",
        "//api/v1/unknown_route_xyz",
        "///api/v1/unknown_route_xyz",
        "//api//v1//unknown",
        "/healthz/",
        "//healthz",
        "//healthz/",
        "//healthz/extra",
    ],
)
async def test_api_and_health_routes_isolate_from_spa(api_path: str) -> None:
    """Verify that API routes and healthcheck endpoints return 404 JSON, not HTML index."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Use explicit URL to prevent RFC 3986 scheme-relative authority resolution on '//...'
        url = f"http://test{api_path}" if api_path.startswith("//") else api_path
        res = await client.get(url)
        assert res.status_code == 404
        assert "application/json" in res.headers.get("content-type", "")
        assert "text/html" not in res.headers.get("content-type", "")
        assert res.json().get("detail") == "Not Found"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "missing_asset_path",
    [
        "/favicon.ico",
        "/missing.png",
        "/missing.jpg",
        "/style.css",
        "/missing_style.css",
        "/missing_script.js",
        "/assets/bundle.js",
        "/missing_data.json",
        "/data.json",
        "/fonts/custom.woff2",
    ],
)
async def test_missing_static_assets_return_404_not_html(missing_asset_path: str) -> None:
    """Verify that non-existent static assets return 404 JSON rather than HTML index fallback."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.get(missing_asset_path)
        assert res.status_code == 404
        assert "application/json" in res.headers.get("content-type", "")
        assert "text/html" not in res.headers.get("content-type", "")
        assert res.json().get("detail") == "Not Found"


@pytest.mark.asyncio
async def test_existing_static_asset_serves_file() -> None:
    """Verify that existing static assets (e.g. favicon.png) serve 200 with proper content type."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.get("/favicon.png")
        assert res.status_code == 200
        assert "image/png" in res.headers.get("content-type", "")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("asset_path", "expected_mime_prefix"),
    [
        ("/manifest.webmanifest", "application/manifest+json"),
        ("/sw.js", "javascript"),
        ("/icon.svg", "image/svg+xml"),
        ("/logo-mark.png", "image/png"),
        ("/apple-touch-icon.png", "image/png"),
        ("/icon-192.png", "image/png"),
        ("/icon-512.png", "image/png"),
        ("/icon-maskable-512.png", "image/png"),
    ],
)
async def test_pwa_manifest_and_assets_served(asset_path: str, expected_mime_prefix: str) -> None:
    """Verify PWA manifest, service worker, and icon assets serve 200 with valid MIME types."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.get(asset_path)
        assert res.status_code == 200
        assert expected_mime_prefix in res.headers.get("content-type", "")


@pytest.mark.asyncio
async def test_missing_spa_directory_returns_404(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify that when static build directory is missing, endpoint returns 404 JSON."""
    from app import main

    monkeypatch.setattr(main, "_resolve_spa_static_dir", lambda: None)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.get("/")
        assert res.status_code == 404
        assert "application/json" in res.headers.get("content-type", "")


def test_build_contains_the_app_version() -> None:
    """The version of package.json, which the About page shows, is in the build (R110)."""
    frontend = Path(__file__).resolve().parents[3] / "frontend"
    version = json.loads((frontend / "package.json").read_text(encoding="utf-8"))["version"]
    lock = json.loads((frontend / "package-lock.json").read_text(encoding="utf-8"))
    assert lock["version"] == lock["packages"][""]["version"] == version
    pages = (frontend / "build" / "_app" / "immutable" / "nodes").glob("*.js")
    assert any(f"version {version}" in page.read_text(encoding="utf-8") for page in pages)
