"""User tracking data export helpers (JSON and CSV)."""

from __future__ import annotations

import csv
import io
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.tracking.library import fetch_media_metadata_map, hydrate_library_entries
from app.tracking.models import LibraryEntry, ListItem, Rating, WatchEvent
from app.users.models import List


async def export_user_data(
    session: AsyncSession,
    user_id: uuid.UUID,
) -> dict[str, Any]:
    """Export all user library entries, ratings, watch events, and lists as JSON-ready dict."""
    entries = list(
        (
            await session.execute(
                select(LibraryEntry)
                .where(LibraryEntry.user_id == user_id)
                .order_by(LibraryEntry.updated_at.desc())
            )
        )
        .scalars()
        .all()
    )
    hydrated_library = await hydrate_library_entries(session, user_id, entries)

    ratings = list(
        (
            await session.execute(
                select(Rating)
                .where(Rating.user_id == user_id)
                .order_by(Rating.updated_at.desc())
            )
        )
        .scalars()
        .all()
    )
    watch_events = list(
        (
            await session.execute(
                select(WatchEvent)
                .where(WatchEvent.user_id == user_id)
                .order_by(WatchEvent.watched_at.desc().nullslast(), WatchEvent.created_at.desc())
            )
        )
        .scalars()
        .all()
    )
    lists = list(
        (
            await session.execute(
                select(List)
                .where(List.user_id == user_id)
                .order_by(List.created_at.asc())
            )
        )
        .scalars()
        .all()
    )

    list_ids = [lst.id for lst in lists]
    list_items_by_list: dict[uuid.UUID, list[ListItem]] = {lid: [] for lid in list_ids}
    if list_ids:
        raw_list_items = list(
            (
                await session.execute(
                    select(ListItem)
                    .where(ListItem.list_id.in_(list_ids))
                    .order_by(ListItem.position.asc())
                )
            )
            .scalars()
            .all()
        )
        for item in raw_list_items:
            list_items_by_list.setdefault(item.list_id, []).append(item)

    all_media_ids = list(
        {
            *(r.media_id for r in ratings),
            *(w.media_id for w in watch_events),
            *(it.media_id for items in list_items_by_list.values() for it in items),
        }
    )
    meta_map = await fetch_media_metadata_map(session, all_media_ids)

    return {
        "exported_at": datetime.now(UTC).isoformat(),
        "library": [entry.model_dump(mode="json") for entry in hydrated_library],
        "ratings": [
            {
                "id": str(r.id),
                "media_id": str(r.media_id),
                "kind": meta_map.get(r.media_id, {}).get("kind"),
                "title": meta_map.get(r.media_id, {}).get("title"),
                "season_number": r.season_number,
                "episode_number": r.episode_number,
                "rating": int(r.rating),
                "updated_at": r.updated_at.isoformat(),
            }
            for r in ratings
        ],
        "watch_events": [
            {
                "id": str(w.id),
                "media_id": str(w.media_id),
                "kind": meta_map.get(w.media_id, {}).get("kind"),
                "title": meta_map.get(w.media_id, {}).get("title"),
                "season_number": w.season_number,
                "episode_number": w.episode_number,
                "watched_at": w.watched_at.isoformat() if w.watched_at else None,
                "play_index": w.play_index,
                "source": w.source,
                "created_at": w.created_at.isoformat(),
            }
            for w in watch_events
        ],
        "lists": [
            {
                "id": str(lst.id),
                "name": lst.name,
                "description": lst.description,
                "kind": lst.kind,
                "created_at": lst.created_at.isoformat(),
                "items": [
                    {
                        "media_id": str(it.media_id),
                        "kind": meta_map.get(it.media_id, {}).get("kind"),
                        "title": meta_map.get(it.media_id, {}).get("title"),
                        "position": it.position,
                        "added_at": it.added_at.isoformat(),
                    }
                    for it in list_items_by_list.get(lst.id, [])
                ],
            }
            for lst in lists
        ],
    }


_FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")


def _csv_text(value: str | None) -> str:
    """Keep spreadsheets from running a text as a formula: a leading ' makes it plain text."""
    return f"'{value}" if value and value.startswith(_FORMULA_STARTS) else value or ""


async def export_user_library_csv(
    session: AsyncSession,
    user_id: uuid.UUID,
) -> str:
    """Export all user library entries as a UTF-8 CSV string."""
    entries = list(
        (
            await session.execute(
                select(LibraryEntry)
                .where(LibraryEntry.user_id == user_id)
                .order_by(LibraryEntry.updated_at.desc())
            )
        )
        .scalars()
        .all()
    )
    hydrated = await hydrate_library_entries(session, user_id, entries)

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "kind",
            "title",
            "release_year",
            "tmdb_id",
            "anilist_id",
            "status",
            "title_rating",
            "episodes_watched",
            "total_episodes",
            "is_followed",
            "notes",
            "updated_at",
            "external_id",
            "play_count",
            "hours_played",
            "platform",
            "ownership",
        ]
    )
    for row in hydrated:
        writer.writerow(
            [
                row.kind,
                _csv_text(row.title),
                row.release_year if row.release_year is not None else "",
                row.tmdb_id if row.tmdb_id is not None else "",
                row.anilist_id if row.anilist_id is not None else "",
                row.status,
                row.title_rating if row.title_rating is not None else "",
                row.episodes_watched,
                row.total_episodes if row.total_episodes is not None else "",
                row.is_followed,
                _csv_text(row.notes),
                row.updated_at.isoformat(),
                _csv_text(row.external_id),
                row.play_count,
                row.hours_played if row.hours_played is not None else "",
                _csv_text(row.platform),
                row.ownership,
            ]
        )
    return buf.getvalue()
