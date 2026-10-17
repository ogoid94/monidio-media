"""Trending, discover, recommendations, and dismissals package."""

from app.discovery.models import RecDismissal
from app.discovery.router import router as discovery_router
from app.discovery.service import (
    ImdbMappingError,
    ImdbUpstreamUnavailableError,
    add_imdb_title_to_library,
    discover_imdb_titles,
    resolve_imdb_posters,
    resolve_single_imdb_tconst,
)

__all__ = [
    "ImdbMappingError",
    "ImdbUpstreamUnavailableError",
    "RecDismissal",
    "add_imdb_title_to_library",
    "discover_imdb_titles",
    "discovery_router",
    "resolve_imdb_posters",
    "resolve_single_imdb_tconst",
]
