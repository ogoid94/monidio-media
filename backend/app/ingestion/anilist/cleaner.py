"""Streaming CSV and GraphQL cleaning logic for AniList catalog data (INGESTION §1)."""

from __future__ import annotations

import csv
import html
import io
import json
import re
import sys
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, TextIO

# Raise CSV field size limit for large JSON columns before streaming
try:
    csv.field_size_limit(sys.maxsize)
except OverflowError:
    csv.field_size_limit(2**31 - 1)

MAX_HEADER_CHARS = 100_000
TITLE_COLUMNS = {
    f"title{separator}{language}"
    for separator in "_."
    for language in ("english", "romaji", "native")
}
#: AniList marks nothing else as adult; tells it when a file has no `isAdult` column
ADULT_GENRE = "Hentai"

_BR_RE = re.compile(r"<br\s*/?>\s*\r?\n?", re.IGNORECASE)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_MULTI_NEWLINE_RE = re.compile(r"\n{2,}")


@dataclass(slots=True)
class CleanedAnimeRow:
    """Cleaned AniList entry and its child rows for batch insertion."""

    anilist_id: int
    mal_id: int | None
    anilist_url: str
    title_english: str | None
    title_romaji: str | None
    title_native: str | None
    display_title: str
    synonyms: list[str]
    format: str | None
    status: str | None
    source: str | None
    country_of_origin: str | None
    season: str | None
    season_year: int | None
    start_date: str | None
    end_date: str | None
    episodes: int | None
    duration_min: int | None
    genres: list[str]
    studios: list[str]
    synopsis: str | None
    cover_image: str | None
    banner_image: str | None
    cover_color: str | None
    is_adult: bool
    anilist_average_score: int | None
    anilist_popularity: int | None
    next_airing_episode: int | None
    next_airing_at: datetime | None
    tags: list[dict[str, Any]] = field(default_factory=list)
    relations: list[dict[str, Any]] = field(default_factory=list)
    recommendations: list[dict[str, Any]] = field(default_factory=list)
    json_warnings: int = 0


def parse_int_from_float_str(val: Any) -> int | None:
    """Convert float string (e.g. '24.0') or integer string to int, or None."""
    if val is None:
        return None
    s = str(val).strip()
    if not s or s.lower() in ("nan", "none", "null", "\\n"):
        return None
    try:
        return int(float(s))
    except (ValueError, TypeError):
        return None


def parse_bool_field(val: Any) -> bool:
    """Parse boolean CSV cell."""
    if isinstance(val, bool):
        return val
    if val is None:
        return False
    return str(val).strip().lower() in ("true", "1", "t", "yes")


def clean_str(val: Any) -> str | None:
    """Strip string and normalize empty/null markers to None."""
    if val is None:
        return None
    s = str(val).strip()
    if not s or s.lower() in ("nan", "none", "null"):
        return None
    return s


def clean_description(raw: Any) -> str | None:
    """Strip HTML tags, convert <br> to newline, and unescape HTML entities to plain text."""
    s = clean_str(raw)
    if not s:
        return None
    text = _BR_RE.sub("\n", s)
    text = html.unescape(text)
    text = _BR_RE.sub("\n", text)
    prev = None
    while prev != text:
        prev = text
        text = _HTML_TAG_RE.sub("", text)
    cleaned_lines = [line.strip() for line in text.splitlines()]
    result = _MULTI_NEWLINE_RE.sub("\n\n", "\n".join(cleaned_lines)).strip()
    return result or None


def format_iso_date(year_raw: Any, month_raw: Any, day_raw: Any) -> str | None:
    """Format startDate_* / endDate_* columns into ISO date strings (year-only allowed)."""
    year = parse_int_from_float_str(year_raw)
    if year is None or year < 1880 or year > 2100:
        return None
    month = parse_int_from_float_str(month_raw)
    day = parse_int_from_float_str(day_raw)
    if month is not None and 1 <= month <= 12:
        if day is not None and 1 <= day <= 31:
            try:
                date(year, month, day)
                return f"{year:04d}-{month:02d}-{day:02d}"
            except ValueError:
                return f"{year:04d}-{month:02d}"
        return f"{year:04d}-{month:02d}"
    return f"{year:04d}"


def _parse_json_cell(raw: Any) -> tuple[Any, bool]:
    """Parse JSON column safely. Returns (parsed_value, had_warning)."""
    s = clean_str(raw)
    if not s:
        return None, False
    try:
        return json.loads(s), False
    except Exception:
        return None, True


def _extract_string_list(parsed: Any) -> list[str]:
    """Extract list of unique non-empty strings from parsed JSON array."""
    if not isinstance(parsed, list):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in parsed:
        if isinstance(item, str):
            val = item.strip()
            if val and val not in seen:
                seen.add(val)
                out.append(val)
    return out


def _extract_studios(parsed: Any) -> list[str]:
    """Extract animation studios with main studios ordered first (INGESTION §1.4)."""
    if isinstance(parsed, dict):
        edges = parsed.get("edges") or parsed.get("nodes") or []
    elif isinstance(parsed, list):
        edges = parsed
    else:
        return []

    main_studios: list[str] = []
    other_studios: list[str] = []
    seen: set[str] = set()

    for item in edges:
        if isinstance(item, str):
            name = item.strip()
            if name and name not in seen:
                seen.add(name)
                other_studios.append(name)
            continue
        if not isinstance(item, dict):
            continue

        raw_node = item.get("node")
        node: dict[str, Any] = raw_node if isinstance(raw_node, dict) else item
        is_anim = node.get("isAnimationStudio", item.get("isAnimationStudio", True))
        if is_anim is False:
            continue

        name_raw = node.get("name")
        if not isinstance(name_raw, str) or not name_raw.strip():
            continue
        name = name_raw.strip()
        if name in seen:
            continue
        seen.add(name)

        if bool(item.get("isMain") or node.get("isMain")):
            main_studios.append(name)
        else:
            other_studios.append(name)

    return main_studios + other_studios


def _extract_tags(anilist_id: int, parsed: Any) -> list[dict[str, Any]]:
    """Extract tags with rank, category, and spoiler flags."""
    if not isinstance(parsed, list):
        return []
    out: dict[str, dict[str, Any]] = {}
    for item in parsed:
        if not isinstance(item, dict):
            continue
        tag_name = clean_str(item.get("name") or item.get("tag"))
        if not tag_name:
            continue
        category = clean_str(item.get("category"))
        rank = parse_int_from_float_str(item.get("rank"))
        is_spoiler = parse_bool_field(
            item.get("isMediaSpoiler")
            or item.get("isGeneralSpoiler")
            or item.get("isSpoiler")
            or item.get("is_spoiler")
        )
        out[tag_name] = {
            "anilist_id": anilist_id,
            "tag": tag_name,
            "category": category,
            "rank": rank,
            "is_spoiler": is_spoiler,
        }
    return list(out.values())


def _extract_relations(anilist_id: int, parsed: Any) -> list[dict[str, Any]]:
    """Extract ANIME relations only (node.type == 'ANIME')."""
    if isinstance(parsed, dict):
        edges = parsed.get("edges") or []
    elif isinstance(parsed, list):
        edges = parsed
    else:
        return []

    seen: set[tuple[int, str]] = set()
    out: list[dict[str, Any]] = []
    for item in edges:
        if not isinstance(item, dict):
            continue
        raw_node = item.get("node")
        node: dict[str, Any] = raw_node if isinstance(raw_node, dict) else item
        node_type = clean_str(node.get("type") or item.get("type"))
        if node_type and node_type.upper() != "ANIME":
            continue
        rel_id = parse_int_from_float_str(
            node.get("id") or item.get("related_anilist_id") or item.get("id")
        )
        rel_type = clean_str(item.get("relationType") or item.get("relation_type"))
        if not rel_id or rel_id <= 0 or not rel_type:
            continue
        key = (rel_id, rel_type.upper())
        if key in seen:
            continue
        seen.add(key)
        out.append(
            {
                "anilist_id": anilist_id,
                "related_anilist_id": rel_id,
                "relation_type": rel_type.upper(),
            }
        )
    return out


def _extract_recommendations(anilist_id: int, parsed: Any) -> list[dict[str, Any]]:
    """Extract anime recommendations (rec_anilist_id, rating)."""
    if isinstance(parsed, dict):
        nodes = parsed.get("nodes") or parsed.get("edges") or []
    elif isinstance(parsed, list):
        nodes = parsed
    else:
        return []

    out: dict[int, dict[str, Any]] = {}
    for item in nodes:
        if not isinstance(item, dict):
            continue
        raw_node = item.get("node")
        node: dict[str, Any] = raw_node if isinstance(raw_node, dict) else item
        raw_media_rec = node.get("mediaRecommendation")
        media_rec: dict[str, Any] = (
            raw_media_rec if isinstance(raw_media_rec, dict) else node
        )
        rec_id = parse_int_from_float_str(
            media_rec.get("id") or node.get("rec_anilist_id") or node.get("id")
        )
        if not rec_id or rec_id <= 0 or rec_id == anilist_id:
            continue
        rating = parse_int_from_float_str(node.get("rating") or item.get("rating")) or 0
        out[rec_id] = {
            "anilist_id": anilist_id,
            "rec_anilist_id": rec_id,
            "rating": rating,
        }
    return list(out.values())


def _extract_next_airing(parsed: Any) -> tuple[int | None, datetime | None]:
    """Extract (next_airing_episode, next_airing_at) from nextAiringEpisode JSON."""
    if not isinstance(parsed, dict):
        return None, None
    ep = parse_int_from_float_str(parsed.get("episode"))
    airing_at_ts = parse_int_from_float_str(parsed.get("airingAt"))
    airing_dt = (
        datetime.fromtimestamp(airing_at_ts, tz=UTC)
        if airing_at_ts is not None and airing_at_ts > 0
        else None
    )
    return ep, airing_dt


def clean_csv_row(row: dict[str, Any]) -> tuple[str, CleanedAnimeRow | None]:
    """Clean a single CSV dictionary row."""
    row_type = clean_str(row.get("type"))
    if row_type is None:
        return "rejected", None
    if row_type.upper() != "ANIME":
        return "non_anime", None

    anilist_id = parse_int_from_float_str(row.get("id"))
    if anilist_id is None or anilist_id <= 0:
        return "rejected", None

    title_english = clean_str(row.get("title_english") or row.get("title.english"))
    title_romaji = clean_str(row.get("title_romaji") or row.get("title.romaji"))
    title_native = clean_str(row.get("title_native") or row.get("title.native"))

    display_title = title_english or title_romaji or title_native
    if not display_title:
        return "rejected", None

    mal_id = parse_int_from_float_str(row.get("idMal") or row.get("mal_id"))
    if mal_id is not None and mal_id <= 0:
        mal_id = None

    warnings_count = 0

    genres_parsed, w = _parse_json_cell(row.get("genres"))
    warnings_count += int(w)
    synonyms_parsed, w = _parse_json_cell(row.get("synonyms"))
    warnings_count += int(w)
    studios_parsed, w = _parse_json_cell(row.get("studios"))
    warnings_count += int(w)
    tags_parsed, w = _parse_json_cell(row.get("tags"))
    warnings_count += int(w)
    relations_parsed, w = _parse_json_cell(row.get("relations"))
    warnings_count += int(w)
    recs_parsed, w = _parse_json_cell(row.get("recommendations"))
    warnings_count += int(w)
    airing_parsed, w = _parse_json_cell(row.get("nextAiringEpisode"))
    warnings_count += int(w)

    genres = _extract_string_list(genres_parsed)
    next_ep, next_at = _extract_next_airing(airing_parsed)

    start_date = clean_str(row.get("start_date")) or format_iso_date(
        row.get("startDate_year") or row.get("startDate.year"),
        row.get("startDate_month") or row.get("startDate.month"),
        row.get("startDate_day") or row.get("startDate.day"),
    )
    end_date = clean_str(row.get("end_date")) or format_iso_date(
        row.get("endDate_year") or row.get("endDate.year"),
        row.get("endDate_month") or row.get("endDate.month"),
        row.get("endDate_day") or row.get("endDate.day"),
    )

    season_year = parse_int_from_float_str(row.get("seasonYear") or row.get("season_year"))
    if season_year is None and start_date and len(start_date) >= 4:
        season_year = parse_int_from_float_str(start_date[:4])

    cover_image = (
        clean_str(row.get("coverImage_extraLarge") or row.get("coverImage.extraLarge"))
        or clean_str(row.get("coverImage_large") or row.get("coverImage.large"))
        or clean_str(row.get("coverImage_medium") or row.get("coverImage.medium"))
    )
    cover_color = clean_str(row.get("coverImage_color") or row.get("coverImage.color"))
    banner_image = clean_str(row.get("bannerImage"))
    anilist_url = (
        clean_str(row.get("siteUrl")) or f"https://anilist.co/anime/{anilist_id}"
    )

    cleaned = CleanedAnimeRow(
        anilist_id=anilist_id,
        mal_id=mal_id,
        anilist_url=anilist_url,
        title_english=title_english,
        title_romaji=title_romaji,
        title_native=title_native,
        display_title=display_title,
        synonyms=_extract_string_list(synonyms_parsed),
        format=clean_str(row.get("format")),
        status=clean_str(row.get("status")),
        source=clean_str(row.get("source")),
        country_of_origin=clean_str(row.get("countryOfOrigin")),
        season=clean_str(row.get("season")),
        season_year=season_year,
        start_date=start_date,
        end_date=end_date,
        episodes=parse_int_from_float_str(row.get("episodes")),
        duration_min=parse_int_from_float_str(row.get("duration")),
        genres=genres,
        studios=_extract_studios(studios_parsed),
        synopsis=clean_description(row.get("description")),
        cover_image=cover_image,
        banner_image=banner_image,
        cover_color=cover_color,
        is_adult=parse_bool_field(row.get("isAdult")) or ADULT_GENRE in genres,
        anilist_average_score=parse_int_from_float_str(row.get("averageScore")),
        anilist_popularity=parse_int_from_float_str(row.get("popularity")),
        next_airing_episode=next_ep,
        next_airing_at=next_at,
        tags=_extract_tags(anilist_id, tags_parsed),
        relations=_extract_relations(anilist_id, relations_parsed),
        recommendations=_extract_recommendations(anilist_id, recs_parsed),
        json_warnings=warnings_count,
    )
    return "ok", cleaned


def clean_graphql_media(node: dict[str, Any]) -> CleanedAnimeRow | None:
    """Convert an AniList GraphQL Media object into a CleanedAnimeRow."""
    anilist_id = parse_int_from_float_str(node.get("id"))
    if anilist_id is None or anilist_id <= 0:
        return None

    raw_title = node.get("title")
    title_obj: dict[str, Any] = raw_title if isinstance(raw_title, dict) else {}
    title_english = clean_str(title_obj.get("english"))
    title_romaji = clean_str(title_obj.get("romaji"))
    title_native = clean_str(title_obj.get("native"))
    display_title = title_english or title_romaji or title_native
    if not display_title:
        return None

    mal_id = parse_int_from_float_str(node.get("idMal"))
    if mal_id is not None and mal_id <= 0:
        mal_id = None

    raw_start = node.get("startDate")
    raw_end = node.get("endDate")
    start_obj: dict[str, Any] = raw_start if isinstance(raw_start, dict) else {}
    end_obj: dict[str, Any] = raw_end if isinstance(raw_end, dict) else {}
    start_date = format_iso_date(
        start_obj.get("year"), start_obj.get("month"), start_obj.get("day")
    )
    end_date = format_iso_date(
        end_obj.get("year"), end_obj.get("month"), end_obj.get("day")
    )

    season_year = parse_int_from_float_str(node.get("seasonYear"))
    if season_year is None and start_date and len(start_date) >= 4:
        season_year = parse_int_from_float_str(start_date[:4])

    raw_cover = node.get("coverImage")
    cover_obj: dict[str, Any] = raw_cover if isinstance(raw_cover, dict) else {}
    cover_image = (
        clean_str(cover_obj.get("extraLarge"))
        or clean_str(cover_obj.get("large"))
        or clean_str(cover_obj.get("medium"))
    )
    cover_color = clean_str(cover_obj.get("color"))
    next_ep, next_at = _extract_next_airing(node.get("nextAiringEpisode"))
    genres = _extract_string_list(node.get("genres"))

    return CleanedAnimeRow(
        anilist_id=anilist_id,
        mal_id=mal_id,
        anilist_url=clean_str(node.get("siteUrl")) or f"https://anilist.co/anime/{anilist_id}",
        title_english=title_english,
        title_romaji=title_romaji,
        title_native=title_native,
        display_title=display_title,
        synonyms=_extract_string_list(node.get("synonyms")),
        format=clean_str(node.get("format")),
        status=clean_str(node.get("status")),
        source=clean_str(node.get("source")),
        country_of_origin=clean_str(node.get("countryOfOrigin")),
        season=clean_str(node.get("season")),
        season_year=season_year,
        start_date=start_date,
        end_date=end_date,
        episodes=parse_int_from_float_str(node.get("episodes")),
        duration_min=parse_int_from_float_str(node.get("duration")),
        genres=genres,
        studios=_extract_studios(node.get("studios")),
        synopsis=clean_description(node.get("description")),
        cover_image=cover_image,
        banner_image=clean_str(node.get("bannerImage")),
        cover_color=cover_color,
        is_adult=parse_bool_field(node.get("isAdult")) or ADULT_GENRE in genres,
        anilist_average_score=parse_int_from_float_str(node.get("averageScore")),
        anilist_popularity=parse_int_from_float_str(node.get("popularity")),
        next_airing_episode=next_ep,
        next_airing_at=next_at,
        tags=_extract_tags(anilist_id, node.get("tags")),
        relations=_extract_relations(anilist_id, node.get("relations")),
        recommendations=_extract_recommendations(anilist_id, node.get("recommendations")),
        json_warnings=0,
    )


class CatalogFileError(ValueError):
    """The file can't be an anime catalogue. The message is shown to the admin."""


@contextmanager
def _open_csv(path: Path) -> Iterator[TextIO]:
    """Open a CSV, or the largest one inside a ZIP, without unpacking it to disk."""
    if not zipfile.is_zipfile(path):
        with open(path, encoding="utf-8-sig", errors="replace", newline="") as file:
            yield file
        return
    with zipfile.ZipFile(path) as archive:
        members = [i for i in archive.infolist() if i.filename.lower().endswith(".csv")]
        if not members:
            raise CatalogFileError("The ZIP file contains no CSV file.")
        with (
            archive.open(max(members, key=lambda info: info.file_size)) as raw,
            io.TextIOWrapper(raw, encoding="utf-8-sig", errors="replace", newline="") as file,
        ):
            yield file


def _create_reader(file: TextIO) -> csv.DictReader[str]:
    """Read the header; commas, semicolons and tabs are understood as separators."""
    header = file.readline(MAX_HEADER_CHARS)
    delimiter = max(",;\t", key=header.count)
    names = [name.strip() for name in next(csv.reader([header], delimiter=delimiter), [])]
    if "id" not in names or not TITLE_COLUMNS & set(names):
        raise CatalogFileError(
            "This doesn't look like an AniList anime file: the columns id and title_english, "
            "title_romaji or title_native are missing."
        )
    return csv.DictReader(file, names, delimiter=delimiter)


def iter_csv_batches(
    csv_path: Path,
    batch_size: int = 1000,
) -> Iterator[tuple[list[CleanedAnimeRow], int, int, int]]:
    """Stream a CSV or zipped CSV and yield (cleaned_batch, batch_total_anime,
    batch_rejected, batch_warnings).
    """
    batch: dict[int, CleanedAnimeRow] = {}
    batch_total = 0
    batch_rejected = 0
    batch_warnings = 0

    with _open_csv(csv_path) as f:
        reader = _create_reader(f)
        has_type = "type" in (reader.fieldnames or ())
        for raw_row in reader:
            if not has_type:
                raw_row["type"] = "ANIME"
            status, cleaned = clean_csv_row(raw_row)
            if status == "non_anime":
                continue
            batch_total += 1
            if status == "rejected" or cleaned is None:
                batch_rejected += 1
            else:
                batch[cleaned.anilist_id] = cleaned
                batch_warnings += cleaned.json_warnings

            if len(batch) >= batch_size:
                yield list(batch.values()), batch_total, batch_rejected, batch_warnings
                batch.clear()
                batch_total = 0
                batch_rejected = 0
                batch_warnings = 0

    if batch or batch_total > 0:
        yield list(batch.values()), batch_total, batch_rejected, batch_warnings
