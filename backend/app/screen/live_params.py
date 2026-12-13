"""Live discovery cursor, genre, and query parameter builders."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any, Literal

from app.core.errors import ValidationError
from app.core.pagination import decode_cursor, encode_cursor

TALK_SHOW_GENRE_ID = 10767
TALK_SHOW_KEYWORDS: tuple[str, ...] = ("talk show", "talk")

TMDB_MOVIE_GENRES: dict[int, str] = {
    28: "Action",
    12: "Adventure",
    16: "Animation",
    35: "Comedy",
    80: "Crime",
    99: "Documentary",
    18: "Drama",
    10751: "Family",
    14: "Fantasy",
    36: "History",
    27: "Horror",
    10402: "Music",
    9648: "Mystery",
    10749: "Romance",
    878: "Science Fiction",
    10770: "TV Movie",
    53: "Thriller",
    10752: "War",
    37: "Western",
}

TMDB_TV_GENRES: dict[int, str] = {
    10759: "Action & Adventure",
    16: "Animation",
    35: "Comedy",
    80: "Crime",
    99: "Documentary",
    18: "Drama",
    10751: "Family",
    10762: "Kids",
    9648: "Mystery",
    10763: "News",
    10764: "Reality",
    10765: "Sci-Fi & Fantasy",
    10766: "Soap",
    10767: "Talk",
    10768: "War & Politics",
    37: "Western",
}


def is_talk_show(raw_item: dict[str, Any], details: dict[str, Any] | None = None) -> bool:
    """Return True if a TMDB TV item is a Talk Show (type='Talk Show' or genre 10767)."""
    genre_ids = raw_item.get("genre_ids") or []
    if isinstance(genre_ids, list) and TALK_SHOW_GENRE_ID in genre_ids:
        return True
    for src in (raw_item, details or {}):
        show_type = str(src.get("type") or "").strip().lower()
        if show_type == "talk show":
            return True
        genres = src.get("genres") or []
        for g in genres:
            if isinstance(g, dict) and (
                g.get("id") == TALK_SHOW_GENRE_ID
                or str(g.get("name") or "").strip().lower() == "talk"
            ):
                return True
            if isinstance(g, str) and g.strip().lower() in ("talk", "talk show"):
                return True
    return False


def extract_youtube_trailer_url(raw_details: dict[str, Any]) -> str | None:
    """Return a YouTube watch URL from TMDB videos payload if available."""
    videos = (raw_details.get("videos") or {}).get("results") or []
    if not isinstance(videos, list):
        return None
    for preferred_type in ("Trailer", "Teaser"):
        for v in videos:
            if (
                isinstance(v, dict)
                and str(v.get("site") or "").lower() == "youtube"
                and str(v.get("type") or "") == preferred_type
                and v.get("key")
            ):
                return f"https://www.youtube.com/watch?v={v['key']}"
    return None


def encode_live_cursor(upstream_page: int, index_in_page: int) -> str:
    """Encode (upstream_page, index_in_page) into an URL-safe base64 cursor."""
    return encode_cursor({"p": int(upstream_page), "i": int(index_in_page)})


def decode_live_cursor(cursor: str | None) -> tuple[int, int]:
    """Decode opaque cursor into (upstream_page, index_in_page)."""
    if not cursor:
        return (1, 0)
    try:
        data = decode_cursor(cursor, required_keys=("p", "i"), error_status_code=400)
        page = int(data["p"])
        idx = int(data["i"])
        if page < 1 or idx < 0:
            raise ValidationError("Invalid cursor coordinates", status_code=400)
        return (page, idx)
    except ValidationError:
        raise
    except Exception as exc:
        raise ValidationError("Invalid pagination cursor", status_code=400) from exc


def _map_genre_names(kind: Literal["movie", "tv"], genre_ids: list[int]) -> list[str]:
    lookup = TMDB_MOVIE_GENRES if kind == "movie" else TMDB_TV_GENRES
    return [lookup[gid] for gid in genre_ids if gid in lookup]


def _build_tmdb_discover_params(
    kind: Literal["movie", "tv"],
    *,
    genre: str | Sequence[str] | None = None,
    excluded_genre: str | Sequence[str] | None = None,
    language: str | Sequence[str] | None = None,
    year_from: int | None = None,
    year_to: int | None = None,
    min_rating: float | None = None,
    min_votes: int | None = None,
    runtime_min: int | None = None,
    runtime_max: int | None = None,
    sort_by: str | None = None,
    hide_unreleased: bool = False,
) -> dict[str, Any]:
    params: dict[str, Any] = {}
    if sort_by:
        if not sort_by.startswith("imdb_"):
            params["sort_by"] = sort_by
        else:
            direction = "asc" if sort_by.endswith(".asc") else "desc"
            if "imdb_votes" in sort_by:
                params["sort_by"] = f"vote_count.{direction}"
            elif "imdb_rating" in sort_by or "imdb_wr" in sort_by:
                params["sort_by"] = f"vote_average.{direction}"
                params.setdefault("vote_count.gte", 200)
    if language:
        langs_list = [language] if isinstance(language, str) else list(language)
        clean_langs = [
            lang_code.strip().lower()
            for lang_code in langs_list
            if lang_code and lang_code.strip()
        ]
        if clean_langs:
            params["with_original_language"] = "|".join(dict.fromkeys(clean_langs))
    genre_map = TMDB_MOVIE_GENRES if kind == "movie" else TMDB_TV_GENRES
    if genre:
        genres_list = [genre] if isinstance(genre, str) else list(genre)
        matched_ids: list[str] = []
        for g in genres_list:
            if not g:
                continue
            g_clean = g.strip()
            if g_clean.isdigit():
                matched_ids.append(g_clean)
            else:
                m_id = next(
                    (gid for gid, gname in genre_map.items() if gname.lower() == g_clean.lower()),
                    None,
                )
                if m_id is not None:
                    matched_ids.append(str(m_id))
        if matched_ids:
            params["with_genres"] = ",".join(dict.fromkeys(matched_ids))
    if excluded_genre:
        ex_genres_list = (
            [excluded_genre]
            if isinstance(excluded_genre, str)
            else list(excluded_genre)
        )
        matched_ex_ids: list[str] = []
        for g in ex_genres_list:
            if not g:
                continue
            g_clean = g.strip()
            if g_clean.isdigit():
                matched_ex_ids.append(g_clean)
            else:
                m_id = next(
                    (gid for gid, gname in genre_map.items() if gname.lower() == g_clean.lower()),
                    None,
                )
                if m_id is not None:
                    matched_ex_ids.append(str(m_id))
        if matched_ex_ids:
            params["without_genres"] = ",".join(dict.fromkeys(matched_ex_ids))
    if year_from is not None:
        key = "primary_release_date.gte" if kind == "movie" else "first_air_date.gte"
        params[key] = f"{year_from:04d}-01-01"
    if year_to is not None:
        key = "primary_release_date.lte" if kind == "movie" else "first_air_date.lte"
        params[key] = f"{year_to:04d}-12-31"
    if hide_unreleased:
        today_iso = datetime.now(UTC).date().isoformat()
        key = "primary_release_date.lte" if kind == "movie" else "first_air_date.lte"
        if key in params:
            params[key] = min(params[key], today_iso)
        else:
            params[key] = today_iso
    if min_rating is not None:
        params["vote_average.gte"] = min_rating
    if min_votes is not None:
        params["vote_count.gte"] = min_votes
    if runtime_min is not None:
        params["with_runtime.gte"] = runtime_min
    if runtime_max is not None:
        params["with_runtime.lte"] = runtime_max
    return params


def is_raw_item_unreleased(
    kind: Literal["movie", "tv"],
    item: Mapping[str, Any],
    today_iso: str,
) -> bool:
    """Return True if the TMDB raw item has no release date or date is in the future."""
    date_val = item.get("release_date") if kind == "movie" else item.get("first_air_date")
    if not date_val or not isinstance(date_val, str) or not date_val.strip():
        return True
    return date_val.strip() > today_iso
