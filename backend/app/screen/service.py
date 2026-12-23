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
from app.catalog.exceptions import AnimeSegregationError
from app.screen.client import (
    ANIMATION_GENRE_ID,
    ANIME_KEYWORD_ID,
    TmdbApiClient,
    TmdbApiError,
    TmdbNotFoundError,
    get_tmdb_client,
)
from app.screen.comparison import get_tmdb_show_seasons_for_comparison
from app.screen.details import (
    _extract_cast_and_directors,
    get_movie_detail,
    get_season_detail,
    get_show_detail,
)
from app.screen.imdb_discover import (
    _apply_imdb_keyset,
    _coerce_imdb_cursor_value,
    decode_imdb_cursor,
    encode_imdb_cursor,
    execute_imdb_discovery,
)
from app.screen.imdb_enrichment import (
    _match_imdb_ratings_by_title_and_year,
    _parse_year,
    get_episode_imdb_ratings,
    get_imdb_ratings_by_tconsts,
)
from app.screen.job import run_tmdb_refresh_library
from app.screen.live_browse import (
    assemble_live_page,
)
from app.screen.live_params import (
    TALK_SHOW_GENRE_ID,
    TALK_SHOW_KEYWORDS,
    _build_tmdb_discover_params,
    _map_genre_names,
    decode_live_cursor,
    encode_live_cursor,
    extract_youtube_trailer_url,
    is_raw_item_unreleased,
    is_talk_show,
)
from app.screen.mdblist import get_mdblist_client
from app.screen.person import (
    _SELF_ROLES,
    _get_user_screen_library_status_map,
    get_person_detail,
)
from app.screen.posters import (
    FIND_CONCURRENCY_LIMIT,
    MAX_POSTER_BATCH,
    NEGATIVE_CACHE_TTL_DAYS,
    _is_map_entry_fresh,
    is_map_entry_fresh,
    resolve_imdb_posters,
    resolve_imdb_posters_with_status,
)
from app.screen.schemas import ExternalRatingItem
from app.screen.segregation import (
    _batch_upsert_tmdb_externals,
    _clean_imdb_id,
    _get_cached_tmdb_externals_map,
    _upsert_tmdb_external,
    extract_credit_stingers,
    extract_keywords_from_details,
    filter_anime,
    get_overrides_map,
    is_an_seg_2_fallback_anime,
    is_anime_title,
    map_tmdb_genre_to_imdb,
    resolve_tmdb_external,
)
from app.screen.similar import (
    MAX_SIMILAR_ITEMS,
    _extract_and_enrich_similar_items,
)
from app.screen.storage import (
    _parse_iso_date,
    ensure_stored,
    find_tmdb_by_external_id,
    get_screen_summaries_by_media_ids,
    get_stored_aired_episode_positions,
    is_screen_media_stored,
)

__all__ = [
    "ANIMATION_GENRE_ID",
    "ANIME_KEYWORD_ID",
    "FIND_CONCURRENCY_LIMIT",
    "MAX_POSTER_BATCH",
    "MAX_SIMILAR_ITEMS",
    "NEGATIVE_CACHE_TTL_DAYS",
    "TALK_SHOW_GENRE_ID",
    "TALK_SHOW_KEYWORDS",
    "_SELF_ROLES",
    "AnimeSegregationError",
    "ExternalRatingItem",
    "TmdbApiClient",
    "TmdbApiError",
    "TmdbNotFoundError",
    "_apply_imdb_keyset",
    "_batch_upsert_tmdb_externals",
    "_build_tmdb_discover_params",
    "_clean_imdb_id",
    "_coerce_imdb_cursor_value",
    "_extract_and_enrich_similar_items",
    "_extract_cast_and_directors",
    "_get_cached_tmdb_externals_map",
    "_get_user_screen_library_status_map",
    "_is_map_entry_fresh",
    "_map_genre_names",
    "_match_imdb_ratings_by_title_and_year",
    "_parse_iso_date",
    "_parse_year",
    "_upsert_tmdb_external",
    "assemble_live_page",
    "decode_imdb_cursor",
    "decode_live_cursor",
    "encode_imdb_cursor",
    "encode_live_cursor",
    "ensure_stored",
    "execute_imdb_discovery",
    "extract_credit_stingers",
    "extract_keywords_from_details",
    "extract_youtube_trailer_url",
    "filter_anime",
    "find_tmdb_by_external_id",
    "get_anibridge_anilist_id_for_tmdb",
    "get_anibridge_mapped_show_ids",
    "get_episode_imdb_ratings",
    "get_imdb_ratings_by_tconsts",
    "get_mdblist_client",
    "get_movie_detail",
    "get_overrides_map",
    "get_person_detail",
    "get_screen_summaries_by_media_ids",
    "get_season_detail",
    "get_show_detail",
    "get_stored_aired_episode_positions",
    "get_tmdb_client",
    "get_tmdb_show_seasons_for_comparison",
    "is_an_seg_2_fallback_anime",
    "is_anime_title",
    "is_map_entry_fresh",
    "is_raw_item_unreleased",
    "is_screen_media_stored",
    "is_talk_show",
    "map_tmdb_genre_to_imdb",
    "resolve_imdb_posters",
    "resolve_imdb_posters_with_status",
    "resolve_tmdb_external",
    "run_tmdb_refresh_library",
]
