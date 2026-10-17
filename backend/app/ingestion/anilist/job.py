"""AniList dataset ingestion job handler (INGESTION §1)."""

from __future__ import annotations

import asyncio
import logging
import shutil
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.catalog.service import bulk_upsert_anime
from app.core.config import get_settings
from app.core.db import async_session_maker
from app.ingestion.anilist.cleaner import CleanedAnimeRow, iter_csv_batches
from app.ingestion.anilist.downloader import (
    KAGGLE_DATASET_HANDLE,
    TARGET_FILENAME,
    download_dataset,
)
from app.ingestion.models import (
    anime_entries_table,
    anime_recommendations_table,
    anime_relations_table,
    anime_tags_table,
)
from app.ingestion.runs import (
    complete_ingestion_run,
    fail_ingestion_run,
    start_ingestion_run,
)

logger = logging.getLogger(__name__)

BATCH_SIZE = 1000
MAX_REJECTION_RATE = 0.05
ENTRY_CHUNK_SIZE = 500
CHILD_ROW_CHUNK_SIZE = 1000


def _clean_anilist_downloads(downloads_dir: Path) -> None:
    """Remove leftover AniList download files/directories in the downloads volume."""
    target_dir = downloads_dir / "anilist"
    if target_dir.exists():
        shutil.rmtree(target_dir, ignore_errors=True)
    # Also remove kagglehub datasets cache inside downloads_dir if present
    datasets_dir = downloads_dir / "datasets" / "calebmwelsh"
    if datasets_dir.exists():
        shutil.rmtree(datasets_dir, ignore_errors=True)


def _download_kaggle_csv(downloads_dir: Path) -> Path:
    """Download the latest AniList dataset via kagglehub into downloads_dir/anilist.

    The AniList Kaggle dataset is public and requires zero credentials.
    """
    cache_dir = downloads_dir / "anilist"
    return download_dataset(
        dataset_handle=KAGGLE_DATASET_HANDLE,
        target_filename=TARGET_FILENAME,
        cache_dir=cache_dir,
    )


async def _upsert_batch(
    session: AsyncSession,
    batch: list[CleanedAnimeRow],
) -> None:
    """Write one batch of 1,000 rows in a single transaction (INGESTION §1.5)."""
    if not batch:
        return

    # 1. Resolve/create canonical media rows via catalog.service.bulk_upsert_anime
    catalog_items = [
        {
            "anilist_id": row.anilist_id,
            "title": row.display_title,
            "release_year": row.season_year,
            "mal_id": row.mal_id,
        }
        for row in batch
    ]
    media_map = await bulk_upsert_anime(session, catalog_items)
    now = datetime.now(UTC)

    # 2. Upsert anime_entries (never touching anime_airing_state)
    entry_values = [
        {
            "media_id": media_map[row.anilist_id],
            "anilist_id": row.anilist_id,
            "mal_id": row.mal_id,
            "anilist_url": row.anilist_url,
            "title_english": row.title_english,
            "title_romaji": row.title_romaji,
            "title_native": row.title_native,
            "synonyms": row.synonyms,
            "format": row.format,
            "status": row.status,
            "source": row.source,
            "country_of_origin": row.country_of_origin,
            "season": row.season,
            "season_year": row.season_year,
            "start_date": row.start_date,
            "end_date": row.end_date,
            "episodes": row.episodes,
            "duration_min": row.duration_min,
            "genres": row.genres,
            "studios": row.studios,
            "synopsis": row.synopsis,
            "cover_image": row.cover_image,
            "banner_image": row.banner_image,
            "cover_color": row.cover_color,
            "is_adult": row.is_adult,
            "anilist_average_score": row.anilist_average_score,
            "anilist_popularity": row.anilist_popularity,
            "next_airing_episode": row.next_airing_episode,
            "next_airing_at": row.next_airing_at,
            "updated_at": now,
        }
        for row in batch
    ]

    for i in range(0, len(entry_values), ENTRY_CHUNK_SIZE):
        chunk_entries = entry_values[i : i + ENTRY_CHUNK_SIZE]
        insert_stmt = pg_insert(anime_entries_table).values(chunk_entries)
        update_cols = {
            col: getattr(insert_stmt.excluded, col)
            for col in (
                "mal_id",
                "anilist_url",
                "title_english",
                "title_romaji",
                "title_native",
                "synonyms",
                "format",
                "status",
                "source",
                "country_of_origin",
                "season",
                "season_year",
                "start_date",
                "end_date",
                "episodes",
                "duration_min",
                "genres",
                "studios",
                "synopsis",
                "cover_image",
                "banner_image",
                "cover_color",
                "is_adult",
                "anilist_average_score",
                "anilist_popularity",
                "next_airing_episode",
                "next_airing_at",
                "updated_at",
            )
        }
        upsert_stmt = insert_stmt.on_conflict_do_update(
            index_elements=["anilist_id"],
            set_=update_cols,
        )
        await session.execute(upsert_stmt)

    # 3. Replace child rows (anime_tags, anime_relations, anime_recommendations) for batch IDs
    batch_ids = [row.anilist_id for row in batch]
    await session.execute(
        delete(anime_tags_table).where(anime_tags_table.c.anilist_id.in_(batch_ids))
    )
    await session.execute(
        delete(anime_relations_table).where(anime_relations_table.c.anilist_id.in_(batch_ids))
    )
    await session.execute(
        delete(anime_recommendations_table).where(
            anime_recommendations_table.c.anilist_id.in_(batch_ids)
        )
    )

    all_tags = [tag for row in batch for tag in row.tags]
    for i in range(0, len(all_tags), CHILD_ROW_CHUNK_SIZE):
        chunk_tags = all_tags[i : i + CHILD_ROW_CHUNK_SIZE]
        await session.execute(
            pg_insert(anime_tags_table).values(chunk_tags).on_conflict_do_nothing()
        )

    all_relations = [rel for row in batch for rel in row.relations]
    for i in range(0, len(all_relations), CHILD_ROW_CHUNK_SIZE):
        chunk_relations = all_relations[i : i + CHILD_ROW_CHUNK_SIZE]
        await session.execute(
            pg_insert(anime_relations_table).values(chunk_relations).on_conflict_do_nothing()
        )

    all_recs = [rec for row in batch for rec in row.recommendations]
    for i in range(0, len(all_recs), CHILD_ROW_CHUNK_SIZE):
        chunk_recs = all_recs[i : i + CHILD_ROW_CHUNK_SIZE]
        await session.execute(
            pg_insert(anime_recommendations_table).values(chunk_recs).on_conflict_do_nothing()
        )


def _next_batch_sync(
    iterator: Any,
) -> tuple[list[CleanedAnimeRow], int, int, int] | None:
    """Advance CSV iterator inside worker thread so event loop never blocks."""
    try:
        return next(iterator)  # type: ignore[no-any-return]
    except StopIteration:
        return None


async def run_anilist_ingest(
    job_id: uuid.UUID,
    payload: dict[str, Any],
    *,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
) -> dict[str, Any]:
    """Execute the full AniList Kaggle dataset ingestion job."""
    maker = session_factory or async_session_maker
    settings = get_settings()
    downloads_dir = Path(payload.get("downloads_dir") or settings.downloads_dir)
    await asyncio.to_thread(downloads_dir.mkdir, parents=True, exist_ok=True)

    # Start ingestion_runs record
    async with maker() as session:
        run = await start_ingestion_run(session, source="anilist")
        run_id = run.id
        await session.commit()

    total_rows = 0
    upserted_rows = 0
    rejected_rows = 0
    json_warnings = 0
    batches_written = 0
    batch_iter: Any | None = None

    try:
        # 1. Clean leftovers first (safe to run twice)
        await asyncio.to_thread(_clean_anilist_downloads, downloads_dir)

        # 2. Resolve CSV path (custom fixture path for tests or Kaggle download)
        csv_override = payload.get("csv_path")
        if csv_override:
            csv_path = Path(str(csv_override))
        else:
            csv_path = await asyncio.to_thread(_download_kaggle_csv, downloads_dir)

        # 3. Stream CSV in batches of 1,000 rows via asyncio.to_thread
        batch_iter = iter_csv_batches(csv_path, batch_size=BATCH_SIZE)
        while True:
            step = await asyncio.to_thread(_next_batch_sync, batch_iter)
            if step is None:
                break
            batch, b_total, b_rejected, b_warnings = step
            total_rows += b_total
            rejected_rows += b_rejected
            json_warnings += b_warnings

            if batch:
                async with maker() as session:
                    await _upsert_batch(session, batch)
                    await session.commit()
                upserted_rows += len(batch)
                batches_written += 1

        counts = {
            "total_rows": total_rows,
            "upserted": upserted_rows,
            "rejected": rejected_rows,
            "json_warnings": json_warnings,
            "batches": batches_written,
        }

        # 4. Check for empty CSV
        if total_rows == 0 or upserted_rows == 0:
            raise ValueError("AniList CSV contained 0 valid anime rows")

        # 5. Validate rejection threshold (> 5% rejected -> mark run failed)
        if total_rows > 0 and (rejected_rows / total_rows) > MAX_REJECTION_RATE:
            rate_pct = (rejected_rows / total_rows) * 100
            raise ValueError(
                f"AniList ingestion rejected {rejected_rows}/{total_rows} rows "
                f"({rate_pct:.1f}% > 5.0% threshold)"
            )

        async with maker() as session:
            await complete_ingestion_run(
                session,
                run_id,
                counts=counts,
                log_tail=(
                    f"Completed AniList ingest: {upserted_rows} upserted, "
                    f"{rejected_rows} rejected, {json_warnings} JSON warnings."
                ),
            )
            await session.commit()

        return counts

    except (Exception, asyncio.CancelledError) as exc:
        counts = {
            "total_rows": total_rows,
            "upserted": upserted_rows,
            "rejected": rejected_rows,
            "json_warnings": json_warnings,
            "batches": batches_written,
        }
        async with maker() as session:
            await fail_ingestion_run(session, run_id, counts=counts, error_log=str(exc))
            await session.commit()
        raise
    finally:
        # 6. Always close iterator and clean up downloaded dataset files in downloads_dir
        if batch_iter is not None:
            batch_iter.close()
        await asyncio.to_thread(_clean_anilist_downloads, downloads_dir)
