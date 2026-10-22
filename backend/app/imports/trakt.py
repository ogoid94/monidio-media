"""Parser for Trakt export ZIP archives and JSON files (INGESTION §5)."""

from __future__ import annotations

import json
import posixpath
import zipfile
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from app.core.uploads import (
    MAX_DECOMPRESSED_BYTES,
    MAX_ZIP_FILES,
    InvalidUploadArchiveError,
    iter_zip_json_members,
    read_bounded_stream,
)


@dataclass(slots=True)
class TraktMediaRef:
    """External identifiers extracted from a Trakt movie or show object."""

    kind: Literal["movie", "tv"]
    title: str
    year: int | None = None
    tmdb_id: int | None = None
    imdb_id: str | None = None
    tvdb_id: int | None = None


@dataclass(slots=True)
class TraktWatchItem:
    """Single play event from Trakt history or watched export."""

    media: TraktMediaRef
    season_number: int | None
    episode_number: int | None
    watched_at: datetime | None


@dataclass(slots=True)
class TraktRatingItem:
    """Single rating from Trakt ratings export."""

    media: TraktMediaRef
    season_number: int | None
    episode_number: int | None
    rating: int
    rated_at: datetime | None


@dataclass(slots=True)
class TraktWatchlistItem:
    """Single Plan-to-Watch item from Trakt watchlist export."""

    media: TraktMediaRef
    listed_at: datetime | None


@dataclass(slots=True)
class TraktCustomListItem:
    """Single item inside a Trakt custom list."""

    media: TraktMediaRef
    rank: int | None = None
    listed_at: datetime | None = None


@dataclass(slots=True)
class TraktCustomList:
    """Custom list from Trakt lists export."""

    name: str
    description: str | None
    items: list[TraktCustomListItem] = field(default_factory=list)


@dataclass(slots=True)
class TraktWatchedSummary:
    """Summary entry from Trakt `watched-*.json` used when history is incomplete."""

    media: TraktMediaRef
    last_watched_at: datetime | None = None
    episodes: list[tuple[int, int, datetime | None]] = field(default_factory=list)


@dataclass(slots=True)
class ParsedTraktExport:
    """Aggregated Trakt data across all JSON files in the export."""

    watches: list[TraktWatchItem] = field(default_factory=list)
    ratings: list[TraktRatingItem] = field(default_factory=list)
    watchlist: list[TraktWatchlistItem] = field(default_factory=list)
    lists: list[TraktCustomList] = field(default_factory=list)
    watched_summaries: list[TraktWatchedSummary] = field(default_factory=list)


def parse_trakt_datetime(val: Any) -> datetime | None:
    """Parse an ISO-8601 timestamp from Trakt into a timezone-aware UTC datetime."""
    if not val or not isinstance(val, str):
        return None
    cleaned = val.strip()
    if not cleaned:
        return None
    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(cleaned)
        if dt.tzinfo is None:
            return dt.replace(tzinfo=UTC)
        return dt.astimezone(UTC)
    except ValueError:
        return None


def _parse_pos_int(val: Any) -> int | None:
    if isinstance(val, bool) or val is None:
        return None
    try:
        num = int(val)
        return num if num > 0 else None
    except (ValueError, TypeError):
        return None


def _parse_non_neg_int(val: Any) -> int | None:
    if isinstance(val, bool) or val is None:
        return None
    try:
        num = int(val)
        return num if num >= 0 else None
    except (ValueError, TypeError):
        return None


def _extract_media_ref(entry: dict[str, Any]) -> TraktMediaRef | None:
    """Extract movie or show reference from a Trakt export item."""
    if isinstance(entry.get("movie"), dict):
        m_obj = entry["movie"]
        ids = m_obj.get("ids") if isinstance(m_obj.get("ids"), dict) else {}
        return TraktMediaRef(
            kind="movie",
            title=str(m_obj.get("title") or "Untitled Movie"),
            year=_parse_pos_int(m_obj.get("year")),
            tmdb_id=_parse_pos_int(ids.get("tmdb")),
            imdb_id=str(ids["imdb"]).strip() if ids.get("imdb") else None,
            tvdb_id=_parse_pos_int(ids.get("tvdb")),
        )

    if isinstance(entry.get("show"), dict):
        s_obj = entry["show"]
        ids = s_obj.get("ids") if isinstance(s_obj.get("ids"), dict) else {}
        return TraktMediaRef(
            kind="tv",
            title=str(s_obj.get("title") or "Untitled Show"),
            year=_parse_pos_int(s_obj.get("year")),
            tmdb_id=_parse_pos_int(ids.get("tmdb")),
            imdb_id=str(ids["imdb"]).strip() if ids.get("imdb") else None,
            tvdb_id=_parse_pos_int(ids.get("tvdb")),
        )

    return None


def _extract_position(
    entry: dict[str, Any],
    media_kind: Literal["movie", "tv"],
) -> tuple[int | None, int | None] | None:
    """Extract (season_number, episode_number) from a Trakt history or rating entry."""
    if media_kind == "movie":
        return (None, None)

    ep_obj = entry.get("episode")
    if isinstance(ep_obj, dict):
        s_num = _parse_non_neg_int(ep_obj.get("season"))
        e_num = _parse_pos_int(ep_obj.get("number"))
        if s_num is None or e_num is None:
            return None
        return (s_num, e_num)

    season_obj = entry.get("season")
    if isinstance(season_obj, dict):
        s_num = _parse_non_neg_int(season_obj.get("number"))
        if s_num is None:
            return None
        return (s_num, None)

    return (None, None)


def _ingest_history_list(rows: list[Any], out: ParsedTraktExport) -> None:
    for item in rows:
        if not isinstance(item, dict):
            continue
        media = _extract_media_ref(item)
        if media is None:
            continue
        pos = _extract_position(item, media.kind)
        if pos is None:
            continue
        season_num, ep_num = pos
        if media.kind == "tv" and (season_num is None or ep_num is None):
            continue
        watched_at = parse_trakt_datetime(item.get("watched_at"))
        out.watches.append(
            TraktWatchItem(
                media=media,
                season_number=season_num,
                episode_number=ep_num,
                watched_at=watched_at,
            )
        )


def _ingest_ratings_list(rows: list[Any], out: ParsedTraktExport) -> None:
    for item in rows:
        if not isinstance(item, dict):
            continue
        rating_val = _parse_pos_int(item.get("rating"))
        if rating_val is None or rating_val < 1 or rating_val > 10:
            continue
        media = _extract_media_ref(item)
        if media is None:
            continue
        pos = _extract_position(item, media.kind)
        if pos is None:
            continue
        season_num, ep_num = pos
        rated_at = parse_trakt_datetime(item.get("rated_at"))
        out.ratings.append(
            TraktRatingItem(
                media=media,
                season_number=season_num,
                episode_number=ep_num,
                rating=rating_val,
                rated_at=rated_at,
            )
        )


def _ingest_watchlist_list(rows: list[Any], out: ParsedTraktExport) -> None:
    for item in rows:
        if not isinstance(item, dict):
            continue
        media = _extract_media_ref(item)
        if media is None:
            continue
        listed_at = parse_trakt_datetime(item.get("listed_at"))
        out.watchlist.append(TraktWatchlistItem(media=media, listed_at=listed_at))


def _ingest_watched_list(rows: list[Any], out: ParsedTraktExport) -> None:
    for item in rows:
        if not isinstance(item, dict):
            continue
        media = _extract_media_ref(item)
        if media is None:
            continue
        last_watched = parse_trakt_datetime(item.get("last_watched_at"))
        eps: list[tuple[int, int, datetime | None]] = []
        if media.kind == "tv" and isinstance(item.get("seasons"), list):
            for s_obj in item["seasons"]:
                if not isinstance(s_obj, dict):
                    continue
                s_num = _parse_non_neg_int(s_obj.get("number"))
                if s_num is None or not isinstance(s_obj.get("episodes"), list):
                    continue
                for ep_obj in s_obj["episodes"]:
                    if not isinstance(ep_obj, dict):
                        continue
                    e_num = _parse_pos_int(ep_obj.get("number"))
                    if e_num is None:
                        continue
                    ep_dt = parse_trakt_datetime(ep_obj.get("last_watched_at")) or last_watched
                    eps.append((s_num, e_num, ep_dt))
        out.watched_summaries.append(
            TraktWatchedSummary(
                media=media,
                last_watched_at=last_watched,
                episodes=eps,
            )
        )


def _ingest_custom_list_obj(list_obj: dict[str, Any], out: ParsedTraktExport) -> None:
    name = str(list_obj.get("name") or "").strip()
    if not name:
        return
    description = (
        str(list_obj["description"]).strip()
        if isinstance(list_obj.get("description"), str) and list_obj["description"].strip()
        else None
    )
    raw_val = list_obj.get("items")
    raw_items: list[Any] = raw_val if isinstance(raw_val, list) else []
    parsed_items: list[TraktCustomListItem] = []
    for idx, entry in enumerate(raw_items, start=1):
        if not isinstance(entry, dict):
            continue
        media = _extract_media_ref(entry)
        if media is None:
            continue
        rank = _parse_pos_int(entry.get("rank")) or idx
        listed_at = parse_trakt_datetime(entry.get("listed_at"))
        parsed_items.append(
            TraktCustomListItem(media=media, rank=rank, listed_at=listed_at)
        )
    out.lists.append(
        TraktCustomList(name=name, description=description, items=parsed_items)
    )


def _ingest_json_document(filename: str, data: Any, out: ParsedTraktExport) -> None:
    base = posixpath.basename(filename.replace("\\", "/")).lower()

    if isinstance(data, dict):
        # Support combined bundle dict {"history": [...], "ratings": [...], ...}
        if any(
            k in data
            for k in ("history", "ratings", "watchlist", "lists", "watched")
        ):
            if isinstance(data.get("history"), list):
                _ingest_history_list(data["history"], out)
            if isinstance(data.get("ratings"), list):
                _ingest_ratings_list(data["ratings"], out)
            if isinstance(data.get("watchlist"), list):
                _ingest_watchlist_list(data["watchlist"], out)
            if isinstance(data.get("watched"), list):
                _ingest_watched_list(data["watched"], out)
            if isinstance(data.get("lists"), list):
                for l_obj in data["lists"]:
                    if isinstance(l_obj, dict):
                        _ingest_custom_list_obj(l_obj, out)
            return

        if "name" in data and isinstance(data.get("items"), list):
            _ingest_custom_list_obj(data, out)
            return

    if not isinstance(data, list):
        return

    if base.startswith("history") or base.startswith("watched-history"):
        _ingest_history_list(data, out)
    elif base.startswith(
        (
            "watched-playback",
            "user-",
            "hidden-",
            "network-",
            "likes-",
            "comments-",
            "notes-",
            "collection-",
        )
    ):
        return
    elif base.startswith("ratings"):
        _ingest_ratings_list(data, out)
    elif base.startswith("watchlist") or base.startswith("lists-watchlist"):
        _ingest_watchlist_list(data, out)
    elif base.startswith("watched"):
        _ingest_watched_list(data, out)
    elif base.startswith("lists") or "/lists/" in filename.replace("\\", "/").lower():
        for entry in data:
            if isinstance(entry, dict) and "name" in entry:
                _ingest_custom_list_obj(entry, out)
    else:
        # Auto-detect list contents when uploaded as a generic .json filename
        if not data:
            return
        first = data[0]
        if not isinstance(first, dict):
            return
        if "rating" in first:
            _ingest_ratings_list(data, out)
        elif "watched_at" in first or "action" in first:
            _ingest_history_list(data, out)
        elif "seasons" in first or "plays" in first:
            _ingest_watched_list(data, out)
        elif "listed_at" in first:
            _ingest_watchlist_list(data, out)
        elif "name" in first and "items" in first:
            for entry in data:
                if isinstance(entry, dict):
                    _ingest_custom_list_obj(entry, out)


def parse_trakt_file(
    path: Path,
    *,
    original_filename: str,
    max_decompressed_bytes: int = MAX_DECOMPRESSED_BYTES,
    max_zip_files: int = MAX_ZIP_FILES,
) -> ParsedTraktExport:
    """Parse a Trakt `.zip` archive or `.json` file into a `ParsedTraktExport`."""
    export = ParsedTraktExport()
    lower_name = original_filename.lower()

    if lower_name.endswith(".zip") or zipfile.is_zipfile(path):
        for member_name, raw_bytes in iter_zip_json_members(
            path,
            max_decompressed_bytes=max_decompressed_bytes,
            max_zip_files=max_zip_files,
        ):
            try:
                parsed = json.loads(raw_bytes.decode("utf-8"))
            except Exception as exc:
                raise InvalidUploadArchiveError(
                    f"Invalid JSON in ZIP entry {member_name!r}: {exc}"
                ) from exc
            _ingest_json_document(member_name, parsed, export)
        return export

    with path.open("rb") as fh:
        raw_bytes, _ = read_bounded_stream(fh, max_bytes=max_decompressed_bytes)
    try:
        parsed = json.loads(raw_bytes.decode("utf-8"))
    except Exception as exc:
        raise InvalidUploadArchiveError(f"Invalid Trakt JSON file: {exc}") from exc

    _ingest_json_document(original_filename, parsed, export)
    return export
