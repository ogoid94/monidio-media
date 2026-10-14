"""TMDB API client module alias matching .agents/rules/backend.md (screen/tmdb_client.py)."""

from app.screen.client import (
    ANIMATION_GENRE_ID,
    ANIME_KEYWORD_ID,
    TMDB_BASE_URL,
    TMDB_MOVIE_GENRES,
    TMDB_TV_GENRES,
    TmdbApiClient,
    TmdbApiError,
    TmdbNotFoundError,
    get_tmdb_client,
)

__all__ = [
    "ANIMATION_GENRE_ID",
    "ANIME_KEYWORD_ID",
    "TMDB_BASE_URL",
    "TMDB_MOVIE_GENRES",
    "TMDB_TV_GENRES",
    "TmdbApiClient",
    "TmdbApiError",
    "TmdbNotFoundError",
    "get_tmdb_client",
]
