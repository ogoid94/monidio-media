"""Screen domain package managing Movies, TV Shows, TMDB integration, and IMDb lookups."""

from app.screen.router import router as screen_router
from app.screen.service import (
    assemble_live_page,
    ensure_dismissal_media,
    ensure_stored,
    filter_anime,
    find_tmdb_by_external_id,
    get_anibridge_anilist_id_for_tmdb,
    get_anibridge_mapped_show_ids,
    get_movie_detail,
    get_season_detail,
    get_show_detail,
    get_stored_aired_episode_positions,
    resolve_tmdb_external,
    run_tmdb_refresh_library,
)

__all__ = [
    "assemble_live_page",
    "ensure_dismissal_media",
    "ensure_stored",
    "filter_anime",
    "find_tmdb_by_external_id",
    "get_anibridge_anilist_id_for_tmdb",
    "get_anibridge_mapped_show_ids",
    "get_movie_detail",
    "get_season_detail",
    "get_show_detail",
    "get_stored_aired_episode_positions",
    "resolve_tmdb_external",
    "run_tmdb_refresh_library",
    "screen_router",
]
