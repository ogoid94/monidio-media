"""Screen domain package managing Movies, TV Shows, TMDB integration, and IMDb lookups."""

from app.screen.router import router as screen_router
from app.screen.service import (
    assemble_live_page,
    ensure_dismissal_media,
    ensure_stored,
    filter_anime,
    get_movie_detail,
    get_season_detail,
    get_show_detail,
    resolve_tmdb_external,
)

__all__ = [
    "assemble_live_page",
    "ensure_dismissal_media",
    "ensure_stored",
    "filter_anime",
    "get_movie_detail",
    "get_season_detail",
    "get_show_detail",
    "resolve_tmdb_external",
    "screen_router",
]
