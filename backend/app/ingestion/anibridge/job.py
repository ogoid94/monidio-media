"""Worker job to download, validate, and atomically refresh AniBridge mappings."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.db import async_session_maker
from app.ingestion.anibridge.parser import ParsedAniBridgeDataset, parse_anibridge_file
from app.ingestion.models import anibridge_dataset_meta_table, anibridge_mappings_table
from app.ingestion.runs import (
    complete_ingestion_run,
    describe_failure,
    fail_ingestion_run,
    start_ingestion_run,
)

logger = logging.getLogger(__name__)

BATCH_SIZE = 2000


def _cleanup_download_file(path: Path) -> None:
    with contextlib.suppress(OSError):
        if path.is_file():
            path.unlink(missing_ok=True)


async def _download_mappings_json(
    url: str,
    dest_path: Path,
    *,
    http_client: httpx.AsyncClient | None = None,
) -> str:
    """Stream-download mappings.json to `dest_path` and return release identifier / ETag."""
    await asyncio.to_thread(dest_path.parent.mkdir, parents=True, exist_ok=True)
    await asyncio.to_thread(_cleanup_download_file, dest_path)

    owns_client = http_client is None
    client = http_client or httpx.AsyncClient(timeout=60.0, follow_redirects=True)
    try:
        async with client.stream(
            "GET",
            url,
            headers={"Accept": "application/json"},
        ) as resp:
            resp.raise_for_status()
            etag = (
                resp.headers.get("etag")
                or resp.headers.get("x-amz-meta-version")
                or str(resp.url)
            ).strip('"')
            with dest_path.open("wb") as out_fh:
                async for chunk in resp.aiter_bytes(chunk_size=65536):
                    if chunk:
                        await asyncio.to_thread(out_fh.write, chunk)
            return etag or "latest"
    finally:
        if owns_client:
            await client.aclose()


async def _replace_mappings_atomically(
    session: AsyncSession,
    parsed: ParsedAniBridgeDataset,
    *,
    source_url: str,
) -> int:
    """Replace all rows in `anibridge_mappings` and update `anibridge_dataset_meta` in 1 tx."""
    now = datetime.now(UTC)

    await session.execute(delete(anibridge_mappings_table))

    total_inserted = 0
    for i in range(0, len(parsed.edges), BATCH_SIZE):
        batch = parsed.edges[i : i + BATCH_SIZE]
        rows = [
            {
                "id": uuid.uuid4(),
                "source_provider": edge.source_provider,
                "source_id": edge.source_id,
                "source_scope": edge.source_scope,
                "source_descriptor": edge.source_descriptor,
                "target_provider": edge.target_provider,
                "target_id": edge.target_id,
                "target_scope": edge.target_scope,
                "target_descriptor": edge.target_descriptor,
                "source_range_raw": edge.source_range_raw,
                "target_range_raw": edge.target_range_raw,
                "source_start": edge.source_start,
                "source_end": edge.source_end,
                "target_segments": [seg.to_dict() for seg in edge.target_segments],
                "ratio": edge.ratio,
            }
            for edge in batch
        ]
        await session.execute(anibridge_mappings_table.insert(), rows)
        total_inserted += len(rows)

    bind = session.get_bind()
    dialect = getattr(bind.dialect, "name", "") if bind is not None else ""
    if dialect == "postgresql":
        meta_stmt = pg_insert(anibridge_dataset_meta_table).values(
            id=1,
            schema_version=parsed.schema_version,
            dataset_version=parsed.dataset_version,
            source_url=source_url,
            entry_count=total_inserted,
            updated_at=now,
        )
        meta_stmt = meta_stmt.on_conflict_do_update(
            index_elements=[anibridge_dataset_meta_table.c.id],
            set_={
                "schema_version": meta_stmt.excluded.schema_version,
                "dataset_version": meta_stmt.excluded.dataset_version,
                "source_url": meta_stmt.excluded.source_url,
                "entry_count": meta_stmt.excluded.entry_count,
                "updated_at": meta_stmt.excluded.updated_at,
            },
        )
        await session.execute(meta_stmt)
    else:
        await session.execute(delete(anibridge_dataset_meta_table))
        await session.execute(
            anibridge_dataset_meta_table.insert().values(
                id=1,
                schema_version=parsed.schema_version,
                dataset_version=parsed.dataset_version,
                source_url=source_url,
                entry_count=total_inserted,
                updated_at=now,
            )
        )

    return total_inserted


async def run_anibridge_sync(
    job_id: uuid.UUID | None = None,
    payload: dict[str, Any] | None = None,
    *,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    started_by: uuid.UUID | None = None,
    source_path: Path | None = None,
    http_client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """Download, parse, validate, and atomically import the AniBridge mappings dataset.

    If download, JSON parsing, or validation fails, the previous dataset in
    `anibridge_mappings` and `anibridge_dataset_meta` remains intact.
    """
    maker = session_factory or async_session_maker
    settings = get_settings()
    source_url = settings.anibridge_mappings_url
    temp_file = Path(settings.downloads_dir) / "anibridge_mappings.json"

    if payload:
        if not started_by and payload.get("started_by"):
            started_by = uuid.UUID(str(payload["started_by"]))
        if not source_path and payload.get("source_path"):
            source_path = Path(str(payload["source_path"]))

    async with maker() as session:
        run = await start_ingestion_run(
            session, source="anibridge", started_by=started_by
        )
        run_id = run.id
        await session.commit()

    counts: dict[str, Any] = {}
    try:
        if source_path is not None:
            target_file = source_path
            release_tag = "local-fixture"
        else:
            release_tag = await _download_mappings_json(
                source_url,
                temp_file,
                http_client=http_client,
            )
            target_file = temp_file

        parsed = await asyncio.to_thread(
            parse_anibridge_file,
            target_file,
            release_fallback_version=release_tag,
        )

        if not parsed.edges:
            raise ValueError(
                "AniBridge dataset contained zero valid AniList mappings; "
                "aborting import to preserve existing dataset."
            )

        async with maker() as session:
            inserted_count = await _replace_mappings_atomically(
                session,
                parsed,
                source_url=source_url,
            )
            counts = {
                "schema_version": parsed.schema_version,
                "dataset_version": parsed.dataset_version,
                "edges_imported": inserted_count,
                "malformed_skipped": parsed.malformed_count,
                "ignored_providers": parsed.ignored_provider_count,
            }
            await complete_ingestion_run(
                session,
                run_id,
                counts=counts,
                log_tail=(
                    f"Imported {inserted_count} AniBridge mappings "
                    f"(version={parsed.dataset_version}, malformed={parsed.malformed_count})"
                ),
            )
            await session.commit()

        return counts

    except (Exception, asyncio.CancelledError) as exc:
        logger.exception("AniBridge dataset sync failed: %s", describe_failure(exc))
        async with maker() as session:
            await fail_ingestion_run(
                session,
                run_id,
                counts=counts,
                error_log=(
                    "AniBridge sync failed (previous dataset preserved): "
                    f"{describe_failure(exc)}"
                ),
            )
            await session.commit()
        raise
    finally:
        if source_path is None:
            await asyncio.to_thread(_cleanup_download_file, temp_file)
