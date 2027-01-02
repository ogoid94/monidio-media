"""AniList ingestion job: one-time Kaggle CSV baseline seed + incremental GraphQL sync."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import shutil
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import case, delete, func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.catalog.service import AnimeUpsertItem, bulk_upsert_anime
from app.core.config import get_settings
from app.core.db import async_session_maker
from app.core.uploads import delete_upload_file
from app.ingestion.anilist.cleaner import (
    CleanedAnimeRow,
    clean_graphql_media,
    iter_csv_batches,
)
from app.ingestion.anilist.client import (
    SEASONS,
    AniListGraphQLClient,
    current_season_and_year,
    iter_seasons_between,
    season_to_index,
    step_season,
)
from app.ingestion.anilist.downloader import (
    KAGGLE_DATASET_HANDLE,
    TARGET_FILENAME,
    download_dataset,
)
from app.ingestion.models import (
    IngestionRun,
    anime_entries_table,
    anime_recommendations_table,
    anime_relations_table,
    anime_tags_table,
    library_entries_table,
)
from app.ingestion.runs import (
    complete_ingestion_run,
    describe_failure,
    fail_ingestion_run,
    start_ingestion_run,
    update_ingestion_counts,
)

logger = logging.getLogger(__name__)

BATCH_SIZE = 1000
MAX_REJECT_RATIO = 0.05
DEFAULT_WATERMARK: tuple[int, str] = (2025, "FALL")
MAX_PAST_RUNS = 100
#: Key in `ingestion_runs.counts` of a run that fills an empty catalogue: "started", then "done"
FIRST_LOAD = "first_load"


def _download_kaggle_csv(downloads_dir: Path) -> Path:
    """Download Kaggle AniList dataset CSV into downloads_dir / 'anilist'."""
    return download_dataset(
        dataset_handle=KAGGLE_DATASET_HANDLE,
        target_filename=TARGET_FILENAME,
        cache_dir=downloads_dir / "anilist",
    )


def _cleanup_anilist_downloads(downloads_dir: Path) -> None:
    """Remove leftover Kaggle dataset files in downloads volume."""
    if not downloads_dir.exists():
        return
    anilist_subdir = downloads_dir / "anilist"
    if anilist_subdir.exists():
        with contextlib.suppress(OSError):
            shutil.rmtree(anilist_subdir, ignore_errors=True)
    for child in downloads_dir.iterdir():
        if child.name.startswith("datasets") or "anilist" in child.name.lower():
            with contextlib.suppress(OSError):
                if child.is_dir():
                    shutil.rmtree(child, ignore_errors=True)
                else:
                    child.unlink(missing_ok=True)


def _keep_known_values(columns: dict[str, Any]) -> dict[str, Any]:
    """Let empty cells of an uploaded file keep what is stored."""
    stored = anime_entries_table.c
    kept: dict[str, Any] = {}
    for name, new in columns.items():
        if name in ("synonyms", "genres", "studios"):
            kept[name] = case((func.cardinality(new) > 0, new), else_=stored[name])
        elif name == "is_adult":
            kept[name] = or_(new, stored[name])
        else:
            kept[name] = func.coalesce(new, stored[name])
    return kept


async def _upsert_anime_batch(
    session: AsyncSession,
    batch: list[CleanedAnimeRow],
    *,
    keep_known: bool = False,
) -> int:
    """Upsert a batch of CleanedAnimeRow items into media, anime_entries, and child tables.

    With `keep_known`, empty values never replace stored ones.
    """
    if not batch:
        return 0

    now = datetime.now(UTC)
    upsert_items = [
        AnimeUpsertItem(
            anilist_id=row.anilist_id,
            title=row.display_title,
            release_year=row.season_year,
            mal_id=row.mal_id,
        )
        for row in batch
    ]
    media_id_map = await bulk_upsert_anime(session, upsert_items)

    entry_values = [
        {
            "media_id": media_id_map[row.anilist_id],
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
        if row.anilist_id in media_id_map
    ]


    for i in range(0, len(entry_values), 1000):
        chunk_entries = entry_values[i : i + 1000]
        insert_stmt = pg_insert(anime_entries_table).values(chunk_entries)
        update_cols = {
            col.name: getattr(insert_stmt.excluded, col.name)
            for col in anime_entries_table.columns
            if col.name not in ("media_id", "anilist_id")
        }
        if keep_known:
            update_cols = _keep_known_values(update_cols)
        upsert_stmt = insert_stmt.on_conflict_do_update(
            index_elements=[anime_entries_table.c.anilist_id],
            set_=update_cols,
        )
        await session.execute(upsert_stmt)

    for table, name in (
        (anime_tags_table, "tags"),
        (anime_relations_table, "relations"),
        (anime_recommendations_table, "recommendations"),
    ):
        replaced = [row.anilist_id for row in batch if getattr(row, name) or not keep_known]
        await session.execute(delete(table).where(table.c.anilist_id.in_(replaced)))

    all_tags = [tag for row in batch for tag in row.tags]
    for i in range(0, len(all_tags), 2000):
        chunk_tags = all_tags[i : i + 2000]
        await session.execute(
            pg_insert(anime_tags_table).values(chunk_tags).on_conflict_do_nothing()
        )

    all_relations = [rel for row in batch for rel in row.relations]
    for i in range(0, len(all_relations), 2000):
        chunk_relations = all_relations[i : i + 2000]
        await session.execute(
            pg_insert(anime_relations_table).values(chunk_relations).on_conflict_do_nothing()
        )

    all_recs = [rec for row in batch for rec in row.recommendations]
    for i in range(0, len(all_recs), 2000):
        chunk_recs = all_recs[i : i + 2000]
        await session.execute(
            pg_insert(anime_recommendations_table).values(chunk_recs).on_conflict_do_nothing()
        )

    return len(entry_values)


async def _has_existing_anime(session: AsyncSession) -> bool:
    """Return True if anime_entries already contains at least one row."""
    stmt = select(anime_entries_table.c.anilist_id).limit(1)
    return (await session.execute(stmt)).first() is not None


async def _load_past_runs(session: AsyncSession) -> list[IngestionRun]:
    """Return the latest anilist runs, newest first."""
    stmt = (
        select(IngestionRun)
        .where(IngestionRun.source == "anilist")
        .order_by(IngestionRun.started_at.desc())
        .limit(MAX_PAST_RUNS)
    )
    return list((await session.execute(stmt)).scalars().all())


def _is_first_load_unfinished(runs: list[IngestionRun]) -> bool:
    """Tell if the last run that filled an empty catalogue stopped halfway."""
    states = (run.counts.get(FIRST_LOAD) for run in runs if isinstance(run.counts, dict))
    return next((state for state in states if state), None) == "started"


def _last_watermark(runs: list[IngestionRun]) -> tuple[int, str]:
    """Return the season the last completed sync got to."""
    for run in runs:
        counts = run.counts
        if not isinstance(counts, dict):
            continue
        if run.status != "done":
            if counts.get(FIRST_LOAD) == "done":
                break  # filled again since then, but not synced yet
            continue
        w_year = counts.get("watermark_year")
        w_season = counts.get("watermark_season")
        if (
            isinstance(w_year, int)
            and isinstance(w_season, str)
            and w_season.upper() in SEASONS
        ):
            return w_year, w_season.upper()
    return DEFAULT_WATERMARK


async def _get_stale_airing_ids(
    session: AsyncSession,
    already_seen_ids: set[int],
) -> list[int]:
    """Return anilist_ids of RELEASING or followed NOT_YET_RELEASED anime not in seen set."""
    followed_subq = select(library_entries_table.c.media_id).where(
        library_entries_table.c.is_followed.is_(True)
    )
    stmt = select(anime_entries_table.c.anilist_id).where(
        or_(
            anime_entries_table.c.status == "RELEASING",
            (anime_entries_table.c.status == "NOT_YET_RELEASED")
            & anime_entries_table.c.media_id.in_(followed_subq),
        )
    )
    rows = (await session.execute(stmt)).scalars().all()
    return [int(aid) for aid in rows if aid and int(aid) not in already_seen_ids]


async def _run_kaggle_seed(
    maker: async_sessionmaker[AsyncSession],
    *,
    csv_path: Path | None,
    downloads_dir: Path,
    batch_size: int,
    run_id: uuid.UUID,
    keep_known: bool,
    run_counts: dict[str, Any],
) -> dict[str, int]:
    """Stream and load the Kaggle dataset, or a file like it, into anime_entries."""
    owns_download = csv_path is None
    await asyncio.to_thread(_cleanup_anilist_downloads, downloads_dir)
    if owns_download:
        target_csv = await asyncio.to_thread(
            _download_kaggle_csv,
            downloads_dir,
        )
    else:
        assert csv_path is not None
        target_csv = csv_path

    total_anime = 0
    rejected_rows = 0
    upserted_rows = 0
    json_warnings = 0

    try:
        iterator = await asyncio.to_thread(iter_csv_batches, target_csv, batch_size)
        while True:
            next_item = await asyncio.to_thread(next, iterator, None)
            if next_item is None:
                break
            cleaned_batch, b_total, b_rejected, b_warnings = next_item
            total_anime += b_total
            rejected_rows += b_rejected
            json_warnings += b_warnings

            if cleaned_batch:
                async with maker() as batch_session:
                    upserted_rows += await _upsert_anime_batch(
                        batch_session, cleaned_batch, keep_known=keep_known
                    )
                    await update_ingestion_counts(
                        batch_session,
                        run_id,
                        {**run_counts, "from_upload": keep_known, "upserted": upserted_rows},
                    )
                    await batch_session.commit()

        if total_anime == 0 or upserted_rows == 0:
            raise ValueError("AniList CSV contained 0 valid anime rows")

        if total_anime > 0 and (rejected_rows / total_anime) > MAX_REJECT_RATIO:
            ratio_pct = (rejected_rows / total_anime) * 100
            raise ValueError(
                f"Rejected row ratio {ratio_pct:.2f}% ({rejected_rows}/{total_anime}) "
                f"exceeds 5% threshold"
            )
    finally:
        await asyncio.to_thread(_cleanup_anilist_downloads, downloads_dir)

    return {
        "total_anime": total_anime,
        "upserted": upserted_rows,
        "rejected": rejected_rows,
        "json_warnings": json_warnings,
    }


async def _run_graphql_incremental(
    maker: async_sessionmaker[AsyncSession],
    *,
    graphql_client: AniListGraphQLClient,
    watermark: tuple[int, str],
    now: datetime | None = None,
    batch_size: int = BATCH_SIZE,
) -> dict[str, Any]:
    """Fetch seasonal window, non-seasonal formats, and active RELEASING shows via GraphQL."""
    cur_year, cur_season = current_season_and_year(now)
    prev_season = step_season(cur_year, cur_season, -1)
    next_season = step_season(cur_year, cur_season, 1)
    watermark_prev = step_season(watermark[0], watermark[1], -1)

    start_season = (
        watermark_prev
        if season_to_index(*watermark_prev) < season_to_index(*prev_season)
        else prev_season
    )
    seasons_to_sync = iter_seasons_between(start_season, next_season)

    cleaned_by_id: dict[int, CleanedAnimeRow] = {}
    seasons_synced_labels: list[str] = []

    # 1. Fetch each (year, season) in the sliding/backfill window
    for s_year, s_name in seasons_to_sync:
        nodes = await graphql_client.fetch_season(s_year, s_name)
        seasons_synced_labels.append(f"{s_name}_{s_year}")
        for node in nodes:
            cleaned = clean_graphql_media(node)
            if cleaned is not None:
                cleaned_by_id[cleaned.anilist_id] = cleaned

    # 2. Fetch non-seasonal releases (Movies, ONAs, OVAs, Specials) for touched years
    touched_years = sorted({y for y, _ in seasons_to_sync})
    for yr in touched_years:
        extra_nodes = await graphql_client.fetch_non_seasonal_for_year(yr)
        for node in extra_nodes:
            cleaned = clean_graphql_media(node)
            if cleaned is not None:
                cleaned_by_id[cleaned.anilist_id] = cleaned

    # 3. Refresh any long-running RELEASING or followed NOT_YET_RELEASED anime from older seasons
    async with maker() as session:
        stale_ids = await _get_stale_airing_ids(session, set(cleaned_by_id.keys()))

    if stale_ids:
        airing_nodes = await graphql_client.fetch_by_ids(stale_ids)
        for node in airing_nodes:
            cleaned = clean_graphql_media(node)
            if cleaned is not None:
                cleaned_by_id[cleaned.anilist_id] = cleaned

    all_cleaned = list(cleaned_by_id.values())
    graphql_upserted = 0
    for i in range(0, len(all_cleaned), batch_size):
        chunk = all_cleaned[i : i + batch_size]
        async with maker() as batch_session:
            written = await _upsert_anime_batch(batch_session, chunk)
            await batch_session.commit()
            graphql_upserted += written

    return {
        "graphql_upserted": graphql_upserted,
        "seasons_synced": seasons_synced_labels,
        "airing_checked": len(stale_ids),
        "watermark_year": cur_year,
        "watermark_season": cur_season,
    }


async def run_anilist_ingest(
    job_id: uuid.UUID | None = None,
    payload: dict[str, Any] | None = None,
    *,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    csv_path: Path | None = None,
    downloads_dir: Path | None = None,
    graphql_client: AniListGraphQLClient | None = None,
    started_by: uuid.UUID | None = None,
    batch_size: int = BATCH_SIZE,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Execute AniList catalog ingestion.

    - If `anime_entries` is empty or was only partly filled (or `csv_path` is explicitly
      provided), runs the one-time Kaggle CSV seed first.
    - When `csv_path` is not explicitly overriding the run, syncs missing/recent seasons
      from the last watermark through `next_season` via AniList's public GraphQL API.
    - A file uploaded by an admin (`stored_path`) takes the place of the Kaggle download. What
      it holds stays loaded when AniList can't be reached afterwards.
    """
    maker = session_factory or async_session_maker
    settings = get_settings()

    uploaded: Path | None = None
    if payload:
        if payload.get("stored_path"):
            uploaded = Path(str(payload["stored_path"]))
        if not csv_path and payload.get("csv_path"):
            csv_path = Path(str(payload["csv_path"]))
        if not downloads_dir and payload.get("downloads_dir"):
            downloads_dir = Path(str(payload["downloads_dir"]))
        if not started_by and payload.get("started_by"):
            started_by = uuid.UUID(str(payload["started_by"]))

    dl_dir = downloads_dir if downloads_dir is not None else settings.downloads_dir

    async with maker() as session:
        run = await start_ingestion_run(session, source="anilist", started_by=started_by)
        run_id = run.id
        past_runs = await _load_past_runs(session)
        is_first_load = not await _has_existing_anime(session) or _is_first_load_unfinished(
            past_runs
        )
        watermark = _last_watermark(past_runs)
        await session.commit()

    counts: dict[str, Any] = {
        "seeded_from_kaggle": False,
        "from_upload": uploaded is not None,
        "total_anime": 0,
        "upserted": 0,
        "rejected": 0,
        "json_warnings": 0,
        "graphql_upserted": 0,
        "seasons_synced": [],
    }

    try:
        need_kaggle_seed = is_first_load or csv_path is not None or uploaded is not None
        if need_kaggle_seed:
            # Saved with the first batch, so a killed job is noticed too
            first_load = {FIRST_LOAD: "started"} if is_first_load else {}
            counts.update(first_load)
            seed_counts = await _run_kaggle_seed(
                maker,
                csv_path=uploaded or csv_path,
                downloads_dir=dl_dir,
                batch_size=batch_size,
                run_id=run_id,
                keep_known=uploaded is not None,
                run_counts=first_load,
            )
            counts.update(seed_counts)
            if is_first_load:
                counts[FIRST_LOAD] = "done"
                async with maker() as session:
                    await update_ingestion_counts(session, run_id, counts)
                    await session.commit()
            counts["seeded_from_kaggle"] = uploaded is None
            watermark = DEFAULT_WATERMARK

        # Run GraphQL incremental sync unless this is an isolated CSV fixture unit test
        problem: str | None = None
        if csv_path is None or graphql_client is not None:
            client = graphql_client or AniListGraphQLClient()
            try:
                gql_counts = await _run_graphql_incremental(
                    maker,
                    graphql_client=client,
                    watermark=watermark,
                    now=now,
                    batch_size=batch_size,
                )
            except Exception as exc:
                if uploaded is None:
                    raise
                logger.warning("AniList sync after the upload failed: %s", exc)
                problem = "AniList could not be reached for the newest titles; the next sync will."
                gql_counts = {
                    "graphql_upserted": 0,
                    "watermark_year": watermark[0],
                    "watermark_season": watermark[1],
                }
            counts.update(gql_counts)
            counts["upserted"] = int(counts.get("upserted", 0)) + int(
                gql_counts["graphql_upserted"]
            )

        async with maker() as session:
            await complete_ingestion_run(
                session,
                run_id,
                counts=counts,
                log_tail=problem
                or (
                    f"Completed AniList sync (kaggle_seed={counts['seeded_from_kaggle']}, "
                    f"upserted={counts['upserted']}, seasons={counts['seasons_synced']})"
                ),
            )
            await session.commit()
        if uploaded:
            await asyncio.to_thread(delete_upload_file, uploaded)
        return counts

    except (Exception, asyncio.CancelledError) as exc:
        logger.error("AniList ingest failed: %s", describe_failure(exc))
        async with maker() as session:
            await fail_ingestion_run(
                session,
                run_id,
                counts=counts,
                error_log=describe_failure(exc),
            )
            await session.commit()
        if uploaded and not isinstance(exc, asyncio.CancelledError):  # the next attempt needs it
            await asyncio.to_thread(delete_upload_file, uploaded)
        raise
