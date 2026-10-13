"""Unit tests for SPA static serving and fallback behavior."""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app


@pytest.mark.asyncio
async def test_spa_root_serves_index_html() -> None:
    """Verify that GET / returns the SPA index.html shell."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.get("/")
        assert res.status_code == 200
        assert "text/html" in res.headers.get("content-type", "")
        assert "Monidio Media" in res.text


@pytest.mark.asyncio
async def test_spa_route_fallback_or_prerendered() -> None:
    """Verify that client route /movies serves 200 HTML."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.get("/movies")
        assert res.status_code == 200
        assert "text/html" in res.headers.get("content-type", "")


@pytest.mark.asyncio
async def test_api_404_does_not_return_html() -> None:
    """Verify that unknown API routes return 404 JSON rather than HTML index."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.get("/api/v1/unknown_route_xyz")
        assert res.status_code == 404
        assert "application/json" in res.headers.get("content-type", "")
        data = res.json()
        assert data.get("detail") == "Not Found"
