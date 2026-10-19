"""Trending, discover, recommendations, and dismissals package."""

from app.discovery.models import RecDismissal
from app.discovery.router import router as discovery_router
from app.discovery.service import (
    ImdbMappingError,
    ImdbUpstreamUnavailableError,
    add_imdb_title_to_library,
    discover_imdb_titles,
    dismiss_media,
    get_for_you_recommendations,
    get_section_seeds,
    list_dismissals,
    resolve_earliest_unseen_prequel,
    resolve_imdb_posters,
    resolve_single_imdb_tconst,
    undismiss_media,
)

__all__ = [
    "ImdbMappingError",
    "ImdbUpstreamUnavailableError",
    "RecDismissal",
    "add_imdb_title_to_library",
    "discover_imdb_titles",
    "discovery_router",
    "dismiss_media",
    "get_for_you_recommendations",
    "get_section_seeds",
    "list_dismissals",
    "resolve_earliest_unseen_prequel",
    "resolve_imdb_posters",
    "resolve_single_imdb_tconst",
    "undismiss_media",
]
