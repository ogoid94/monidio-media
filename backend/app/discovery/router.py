"""FastAPI router for IMDb Discover (M5)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session
from app.discovery.schemas import (
    ImdbPostersResponse,
    ImdbSectionLiteral,
)
from app.discovery.service import (
    resolve_imdb_posters,
)
from app.users.dependencies import get_current_user
from app.users.models import User

router = APIRouter(tags=["discovery"])


@router.get("/imdb/posters", response_model=ImdbPostersResponse)
async def get_imdb_posters_batch(
    tconst: list[str] = Query(..., max_length=50),
    section: ImdbSectionLiteral | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> ImdbPostersResponse:
    """Resolve TMDB posters for up to 50 visible IMDb tconsts (D-10)."""
    posters = await resolve_imdb_posters(session, tconst, section=section)
    return ImdbPostersResponse(posters=posters)
