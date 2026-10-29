"""Anime catalog domain package."""

from app.anime.router import router as anime_router
from app.anime.service import resolve_anime_by_mal_id, resolve_anime_by_mal_ids

__all__ = ["anime_router", "resolve_anime_by_mal_id", "resolve_anime_by_mal_ids"]
