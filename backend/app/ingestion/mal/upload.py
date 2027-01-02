"""MAL scores and members from a CSV file (INGESTION §2)."""

from __future__ import annotations

import asyncio
import csv
import io
import logging
import re
import uuid
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, TextIO

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.uploads import delete_upload_file
from app.ingestion.mal.stats import upsert_mal_stats_batch
from app.ingestion.models import anime_entries_table
from app.ingestion.runs import (
    complete_ingestion_run,
    describe_failure,
    fail_ingestion_run,
    start_ingestion_run,
)

logger = logging.getLogger(__name__)

BATCH_SIZE = 1000
MAX_HEADER_CHARS = 100_000
MAX_INT = 2**31 - 1
#: Column names of common MAL datasets, in lower case without separators; the first match counts
COLUMN_NAMES: dict[str, tuple[str, ...]] = {
    "mal_id": ("malid", "idmal", "myanimelistid", "animeid", "id", "uid"),
    "score": ("score", "malscore", "mean"),
    "members": ("members", "malmembers", "numlistusers"),
    "mal_url": ("malurl", "animeurl", "url", "link"),
}
_ID_RE = re.compile(r"([0-9]+)(?:\.0+)?")


class MalFileError(ValueError):
    """The file holds no MAL statistics. The message is shown to the admin."""


def parse_csv_row(row: dict[str, Any]) -> dict[str, Any] | None:
    """Validate and coerce a single CSV row into a `mal_stats` dict."""
    id_match = _ID_RE.fullmatch((row.get("mal_id") or "").strip())
    mal_id = int(id_match[1]) if id_match else 0
    if not 0 < mal_id <= MAX_INT:
        return None

    score: Decimal | None = None
    try:
        value = Decimal((row.get("score") or "").strip().replace(",", "."))
        if Decimal("0") < value <= Decimal("10"):
            score = value.quantize(Decimal("0.01"))
    except InvalidOperation:
        pass  # empty, "N/A", "UNKNOWN"

    try:
        members = int(float((row.get("members") or "").strip().replace(",", "")))
    except (ValueError, OverflowError):
        members = 0

    default_url = f"https://myanimelist.net/anime/{mal_id}"
    mal_url = (row.get("mal_url") or "").strip()
    return {
        "mal_id": mal_id,
        "score": score,
        "members": min(max(0, members), MAX_INT),
        "mal_url": mal_url if mal_url.startswith(f"{default_url}/") else default_url,
    }


def _read_header(file: TextIO) -> tuple[list[str], str]:
    """Return the column names and the separator (comma, semicolon or tab)."""
    header = file.readline(MAX_HEADER_CHARS)
    delimiter = max(",;\t", key=header.count)
    return next(csv.reader([header], delimiter=delimiter), []), delimiter


def _find_columns(names: list[str]) -> dict[str, int] | None:
    """Map our columns to positions in the file, or None if it holds no MAL statistics."""
    plain = [re.sub(r"[^a-z0-9]", "", name.lower()) for name in names]
    found = {
        column: plain.index(alias)
        for column, aliases in COLUMN_NAMES.items()
        if (alias := next((a for a in aliases if a in plain), None))
    }
    return found if "mal_id" in found and ("score" in found or "members" in found) else None


@contextmanager
def _open_csv(path: Path) -> Iterator[TextIO]:
    """Open a CSV, or the largest one with MAL statistics inside a ZIP.

    Datasets often have a much larger file with the ratings of single users next to it.
    """
    options: dict[str, Any] = {"encoding": "utf-8-sig", "errors": "replace", "newline": ""}
    if not zipfile.is_zipfile(path):
        with open(path, **options) as file:
            yield file
        return
    with zipfile.ZipFile(path) as archive:
        members = [i for i in archive.infolist() if i.filename.lower().endswith(".csv")]
        if not members:
            raise MalFileError("The ZIP file contains no CSV file.")
        members.sort(key=lambda info: info.file_size, reverse=True)
        chosen = members[0]
        for info in members:
            with archive.open(info) as raw, io.TextIOWrapper(raw, **options) as file:
                if _find_columns(_read_header(file)[0]):
                    chosen = info
                    break
        with archive.open(chosen) as raw, io.TextIOWrapper(raw, **options) as file:
            yield file


def _wrong_columns(names: list[str]) -> MalFileError:
    message = (
        "This doesn't look like a MyAnimeList file: it needs a column mal_id, anime_id or id, "
        "and a column score or members."
    )
    if {"idMal", "averageScore"} <= set(names):
        message += " AniList data needs no upload: use Run AniList Sync."
    found = ", ".join(name.strip()[:40] for name in names[:30] if name.isprintable())
    return MalFileError(f"{message} Columns in the file: {found or 'none'}.")


def iter_mal_csv(
    path: Path, batch_size: int = BATCH_SIZE
) -> Iterator[tuple[list[dict[str, Any]], int]]:
    """Stream a CSV or zipped CSV and yield (rows for `mal_stats`, number of rejected rows)."""
    with _open_csv(path) as file:
        names, delimiter = _read_header(file)
        columns = _find_columns(names)
        if columns is None:
            raise _wrong_columns(names)
        batch: dict[int, dict[str, Any]] = {}
        rejected = 0
        for cells in csv.reader(file, delimiter=delimiter):
            if not cells:
                continue
            parsed = parse_csv_row(
                {name: cells[i] for name, i in columns.items() if i < len(cells)}
            )
            if parsed is None:
                rejected += 1
                continue
            batch[parsed["mal_id"]] = parsed
            if len(batch) >= batch_size:
                yield list(batch.values()), rejected
                batch.clear()
                rejected = 0
        yield list(batch.values()), rejected


async def run_mal_upload(
    job_id: uuid.UUID,
    path: Path,
    *,
    session_factory: async_sessionmaker[AsyncSession],
    started_by: uuid.UUID | None = None,
) -> dict[str, Any]:
    """Load the uploaded file in one transaction, then delete it.

    A lost lease cancels the job before the commit and keeps the file for the next attempt.
    """
    counts: dict[str, Any] = {"from_upload": True, "upserted": 0, "matched": 0, "rejected": 0}
    async with session_factory() as session:
        run = await start_ingestion_run(session, source="mal", started_by=started_by)
        run.counts = dict(counts)
        run_id = run.id
        await session.commit()

    try:
        async with session_factory() as session:
            known = set(await session.scalars(select(anime_entries_table.c.mal_id)))
            loaded: set[int] = set()
            batches = iter_mal_csv(path)
            while (item := await asyncio.to_thread(next, batches, None)) is not None:
                rows, rejected = item
                await upsert_mal_stats_batch(session, rows, keep_known=True)
                loaded.update(row["mal_id"] for row in rows)
                counts["rejected"] += rejected
            if not loaded:
                raise MalFileError("The file contains no row with a valid MAL ID.")
            counts["upserted"] = len(loaded)
            counts["matched"] = len(loaded & known)
            log = f"Loaded MAL statistics of {len(loaded)} anime from a file."
            if not counts["matched"]:
                log = (
                    "None of them is in the anime catalogue, so no score is shown yet. "
                    "If the catalogue is empty, use Run AniList Sync."
                )
            await complete_ingestion_run(session, run_id, counts, log)
            await session.commit()
    except (Exception, asyncio.CancelledError) as exc:
        async with session_factory() as session:
            failed = {**counts, "upserted": 0, "matched": 0}
            await fail_ingestion_run(session, run_id, failed, describe_failure(exc))
            await session.commit()
        if isinstance(exc, asyncio.CancelledError):
            logger.warning("MAL upload %s cancelled; keeping the file.", job_id)
        else:
            await asyncio.to_thread(delete_upload_file, path)
        raise
    await asyncio.to_thread(delete_upload_file, path)
    return counts
