"""Screen domain service facade.

Decomposed into focused modules:
- segregation: TMDB external upserts, anime filtering & exclusion rules.
- imdb_enrichment: IMDb ratings by tconst/title/year, episode ratings.
- imdb_discover: IMDb browse/search queries with keyset pagination.
- live_browse: TMDB live browse/search, trailer extraction, pagination.
- posters: IMDb poster resolution and TMDB mapping cache.
- storage: Postgres persistence (ensure_stored, presence, summaries).
- job: TMDB library refresh background task.
- comparison: AniBridge read-only show comparison bundles.
- person: Person details and filmography.
- details: Movie, show, and season details with enriched metadata.
"""

from __future__ import annotations

from app.catalog.anibridge import (
    get_anibridge_anilist_id_for_tmdb,
    get_anibridge_mapped_show_ids,
)
from app.screen.client import (
    TmdbApiClient,
    TmdbNotFoundError,
    get_tmdb_client,
)
from app.screen.comparison import (
    fetch_tmdb_episode_dates,
    get_tmdb_show_seasons_for_comparison,
)
from app.screen.details import (
    get_movie_detail,
    get_season_detail,
    get_show_detail,
)
from app.screen.imdb_discover import (
    encode_imdb_cursor,
)
from app.screen.imdb_enrichment import (
    get_imdb_ratings_by_tconsts,
)
from app.screen.job import run_tmdb_refresh_library
from app.screen.live_browse import (
    assemble_live_page,
)
from app.screen.live_params import (
    decode_live_cursor,
    extract_youtube_trailer_url,
    is_raw_item_unreleased,
)
from app.screen.mdblist import get_mdblist_client
from app.screen.person import (
    get_person_detail,
)
from app.screen.posters import (
    resolve_imdb_posters,
)
from app.screen.schemas import ExternalRatingItem
from app.screen.segregation import (
    TALK_SHOW_GENRE_ID,
    extract_credit_stingers,
    filter_anime,
    get_cached_tmdb_externals_map,
    get_overrides_map,
    is_talk_show,
    map_tmdb_genre_to_imdb,
)
from app.screen.similar import (
    _extract_and_enrich_similar_items,
)
from app.screen.storage import (
    ensure_stored,
    fetch_imdb_ids,
    find_tmdb_by_external_id,
    get_screen_summaries_by_media_ids,
    get_stored_aired_episode_positions,
    get_stored_episode_positions,
    is_screen_media_stored,
)

__all__ = [
    "TALK_SHOW_GENRE_ID",
    "ExternalRatingItem",
    "TmdbApiClient",
    "TmdbNotFoundError",
    "_extract_and_enrich_similar_items",
    "assemble_live_page",
    "decode_live_cursor",
    "encode_imdb_cursor",
    "ensure_stored",
    "extract_credit_stingers",
    "extract_youtube_trailer_url",
    "fetch_imdb_ids",
    "fetch_tmdb_episode_dates",
    "filter_anime",
    "find_tmdb_by_external_id",
    "get_anibridge_anilist_id_for_tmdb",
    "get_anibridge_mapped_show_ids",
    "get_cached_tmdb_externals_map",
    "get_imdb_ratings_by_tconsts",
    "get_mdblist_client",
    "get_movie_detail",
    "get_overrides_map",
    "get_person_detail",
    "get_screen_summaries_by_media_ids",
    "get_season_detail",
    "get_show_detail",
    "get_stored_aired_episode_positions",
    "get_stored_episode_positions",
    "get_tmdb_client",
    "get_tmdb_show_seasons_for_comparison",
    "is_raw_item_unreleased",
    "is_screen_media_stored",
    "is_talk_show",
    "map_tmdb_genre_to_imdb",
    "resolve_imdb_posters",
    "run_tmdb_refresh_library",
]
