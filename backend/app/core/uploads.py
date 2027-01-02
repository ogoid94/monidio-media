"""Upload streaming, archive safety validation, and 24h reaper sweep (ARCHITECTURE §11)."""

from __future__ import annotations

import asyncio
import contextlib
import gzip
import io
import json
import logging
import ntpath
import os
import posixpath
import re
import stat
import uuid
import zipfile
import zlib
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import IO, Literal

from fastapi import UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.jobs.models import Job
from app.core.jobs.types import JobStatus, JobType

logger = logging.getLogger(__name__)

MAX_UPLOAD_BYTES = 50 * 1024 * 1024  # 50 MB
MAX_DECOMPRESSED_BYTES = 500 * 1024 * 1024  # 500 MB
MAX_ZIP_FILES = 1000
STREAM_CHUNK_BYTES = 64 * 1024  # 64 KB
ABANDONED_UPLOAD_MAX_AGE_HOURS = 24

_DOCTYPE_ENTITY_RE = re.compile(rb"<!ENTITY\b", re.IGNORECASE)

type UploadSource = Literal["trakt", "mal", "hltb", "boardgames", "anilist", "mal_stats"]

#: The whole anime catalogue is about 430 MB
MAX_UPLOAD_BYTES_BY_SOURCE: dict[str, int] = {"anilist": 1024 * 1024 * 1024}
MAX_DECOMPRESSED_BYTES_BY_SOURCE: dict[str, int] = {"anilist": 2 * 1024 * 1024 * 1024}

ALLOWED_EXTENSIONS: dict[str, tuple[str, ...]] = {
    "trakt": (".zip", ".json"),
    "mal": (".xml", ".xml.gz"),
    "hltb": (".csv",),
    "boardgames": (".csv",),
    "anilist": (".csv", ".zip"),
    "mal_stats": (".csv", ".zip"),
}


class UploadError(Exception):
    """Base error for upload validation failures."""


class UploadTooLargeError(UploadError):
    """Raised when the uploaded file exceeds its limit (maps to HTTP 413)."""


class InvalidUploadArchiveError(UploadError):
    """Raised when an upload has an invalid extension, unsafe ZIP path, or decompression bomb."""


class BoundedBinaryReader(io.RawIOBase):
    """File-like binary stream wrapper enforcing max decompressed budget and XXE check."""

    def __init__(
        self,
        raw_stream: IO[bytes] | gzip.GzipFile,
        *,
        max_bytes: int = MAX_DECOMPRESSED_BYTES,
        forbid_xml_entities: bool = False,
    ) -> None:
        self._stream = raw_stream
        self._max_bytes = max_bytes
        self._forbid_xml_entities = forbid_xml_entities
        self.total_read = 0
        self._tail = b""

    def readable(self) -> bool:
        return True

    def read(self, size: int = -1) -> bytes:
        read_size = STREAM_CHUNK_BYTES if size is None or size < 0 else size
        try:
            chunk = self._stream.read(read_size)
        except (OSError, EOFError, zlib.error) as exc:
            raise InvalidUploadArchiveError(
                f"Corrupted compressed stream: {exc}"
            ) from exc

        if not chunk:
            return b""

        self.total_read += len(chunk)
        if self.total_read > self._max_bytes:
            raise InvalidUploadArchiveError(
                f"Decompressed data exceeds maximum allowed size of "
                f"{self._max_bytes // (1024 * 1024)} MB."
            )

        if self._forbid_xml_entities:
            window = self._tail + chunk
            if _DOCTYPE_ENTITY_RE.search(window):
                raise InvalidUploadArchiveError(
                    "XML entity declarations (<!ENTITY ...>) are forbidden."
                )
            self._tail = window[-32:]

        return chunk

    def readinto(self, b: bytearray | memoryview) -> int:  # type: ignore[override]
        data = self.read(len(b))
        n = len(data)
        b[:n] = data
        return n

    def close(self) -> None:
        with contextlib.suppress(Exception):
            self._stream.close()
        super().close()


def validate_upload_filename(source: UploadSource, filename: str) -> str:
    """Validate original filename extension against allowed types for source."""
    clean_name = (filename or "").strip()
    if not clean_name:
        raise InvalidUploadArchiveError("Uploaded file is missing a filename.")

    lower_name = clean_name.lower()
    allowed = ALLOWED_EXTENSIONS.get(source, ())
    if not any(lower_name.endswith(ext) for ext in allowed):
        allowed_str = ", ".join(allowed)
        raise InvalidUploadArchiveError(
            f"Unsupported file type. Allowed: {allowed_str}."
        )
    return Path(clean_name).name


def is_safe_zip_member_name(name: str) -> bool:
    """Reject absolute paths, '..' segments, backslashes, or Windows drive letters."""
    if not name or "\x00" in name:
        return False
    if name.startswith(("/", "\\")):
        return False
    drive, _ = ntpath.splitdrive(name)
    if drive:
        return False
    if "\\" in name:
        return False
    parts = [p for p in name.split("/") if p]
    if not parts:
        return False
    if any(p in (".", "..") for p in parts):
        return False
    norm = posixpath.normpath(name)
    return not (norm.startswith("../") or norm == ".." or norm.startswith("/"))


def is_zip_info_symlink(info: zipfile.ZipInfo) -> bool:
    """Return True if the ZipInfo entry has Unix symlink permissions."""
    mode = (info.external_attr >> 16) & 0o170000
    return mode == stat.S_IFLNK


def read_bounded_stream(
    stream: gzip.GzipFile | zipfile.ZipExtFile | object,
    *,
    max_bytes: int | None = None,
    initial_total: int = 0,
) -> tuple[bytes, int]:
    """Read a stream in chunks, raising InvalidUploadArchiveError if total exceeds max_bytes."""
    limit_bytes = max_bytes if max_bytes is not None else MAX_DECOMPRESSED_BYTES
    chunks: list[bytes] = []
    total = initial_total
    read_fn = getattr(stream, "read", None)
    if not callable(read_fn):
        raise TypeError("Stream does not support read()")

    while True:
        try:
            chunk = read_fn(STREAM_CHUNK_BYTES)
        except (OSError, EOFError, zlib.error, zipfile.BadZipFile) as exc:
            raise InvalidUploadArchiveError(f"Corrupted archive stream: {exc}") from exc
        if not chunk:
            break
        if not isinstance(chunk, bytes):
            chunk = bytes(chunk)
        total += len(chunk)
        if total > limit_bytes:
            raise InvalidUploadArchiveError(
                f"Decompressed data exceeds maximum allowed size of "
                f"{limit_bytes // (1024 * 1024)} MB."
            )
        chunks.append(chunk)
    return b"".join(chunks), total


def validate_archive_on_disk(
    path: Path,
    *,
    source: UploadSource,
    original_filename: str,
    max_decompressed_bytes: int | None = None,
    max_zip_files: int | None = None,
) -> None:
    """Inspect upload for ZIP path traversal, symlinks, file count, or decompression bombs."""
    limit_decomp = (
        max_decompressed_bytes
        if max_decompressed_bytes is not None
        else MAX_DECOMPRESSED_BYTES
    )
    limit_files = max_zip_files if max_zip_files is not None else MAX_ZIP_FILES
    lower_name = original_filename.lower()

    if source in ("trakt", "anilist", "mal_stats") and lower_name.endswith(".zip"):
        if not zipfile.is_zipfile(path):
            raise InvalidUploadArchiveError("Uploaded .zip file is not a valid ZIP archive.")
        try:
            with zipfile.ZipFile(path, "r") as zf:
                infos = zf.infolist()
                file_entries = [i for i in infos if not i.is_dir()]
                if len(file_entries) > limit_files:
                    raise InvalidUploadArchiveError(
                        f"ZIP archive contains {len(file_entries)} files "
                        f"(maximum allowed is {limit_files})."
                    )
                declared_total = 0
                actual_total = 0
                for info in infos:
                    if is_zip_info_symlink(info):
                        raise InvalidUploadArchiveError(
                            f"ZIP archive contains forbidden symlink entry: {info.filename!r}."
                        )
                    if not is_safe_zip_member_name(info.filename):
                        raise InvalidUploadArchiveError(
                            f"ZIP archive contains unsafe path entry: {info.filename!r}."
                        )
                    if info.is_dir():
                        continue
                    declared_total += max(0, info.file_size)
                    if declared_total > limit_decomp:
                        raise InvalidUploadArchiveError(
                            f"ZIP archive declared uncompressed size exceeds "
                            f"{limit_decomp // (1024 * 1024)} MB."
                        )
                    with zf.open(info, "r") as member_stream:
                        while True:
                            chunk = member_stream.read(STREAM_CHUNK_BYTES)
                            if not chunk:
                                break
                            actual_total += len(chunk)
                            if actual_total > limit_decomp:
                                raise InvalidUploadArchiveError(
                                    f"ZIP archive decompressed size exceeds "
                                    f"{limit_decomp // (1024 * 1024)} MB."
                                )
        except InvalidUploadArchiveError:
            raise
        except (zipfile.BadZipFile, zlib.error, EOFError, OSError, RuntimeError) as exc:
            # RuntimeError: encrypted, or compressed in a way that Python can't read
            raise InvalidUploadArchiveError(f"Unreadable ZIP archive: {exc}") from exc
        return

    if source == "mal" and lower_name.endswith(".xml.gz"):
        actual_total = 0
        try:
            with gzip.open(path, "rb") as gz_stream:
                while True:
                    chunk = gz_stream.read(STREAM_CHUNK_BYTES)
                    if not chunk:
                        break
                    actual_total += len(chunk)
                    if actual_total > limit_decomp:
                        raise InvalidUploadArchiveError(
                            f"Gzip decompressed size exceeds "
                            f"{limit_decomp // (1024 * 1024)} MB."
                        )
        except InvalidUploadArchiveError:
            raise
        except (OSError, EOFError, zlib.error) as exc:
            raise InvalidUploadArchiveError(f"Invalid .xml.gz archive: {exc}") from exc


def iter_zip_json_members(
    path: Path,
    *,
    max_decompressed_bytes: int | None = None,
    max_zip_files: int | None = None,
) -> Iterator[tuple[str, bytes]]:
    """Yield (member_filename, raw_bytes) for JSON entries in a validated ZIP archive."""
    limit_decomp = (
        max_decompressed_bytes
        if max_decompressed_bytes is not None
        else MAX_DECOMPRESSED_BYTES
    )
    limit_files = max_zip_files if max_zip_files is not None else MAX_ZIP_FILES
    try:
        with zipfile.ZipFile(path, "r") as zf:
            infos = zf.infolist()
            file_entries = [i for i in infos if not i.is_dir()]
            if len(file_entries) > limit_files:
                raise InvalidUploadArchiveError(
                    f"ZIP archive exceeds {limit_files} files limit."
                )
            running_total = 0
            for info in infos:
                if is_zip_info_symlink(info) or not is_safe_zip_member_name(info.filename):
                    raise InvalidUploadArchiveError(
                        f"Unsafe ZIP entry: {info.filename!r}."
                    )
                if info.is_dir() or not info.filename.lower().endswith(".json"):
                    continue
                with zf.open(info, "r") as stream:
                    content, running_total = read_bounded_stream(
                        stream,
                        max_bytes=limit_decomp,
                        initial_total=running_total,
                    )
                    yield info.filename, content
    except InvalidUploadArchiveError:
        raise
    except (zipfile.BadZipFile, zlib.error, EOFError, OSError) as exc:
        raise InvalidUploadArchiveError(f"Corrupted ZIP archive: {exc}") from exc


async def save_streamed_upload(
    upload: UploadFile,
    *,
    user_id: uuid.UUID,
    source: UploadSource,
    uploads_dir: Path | None = None,
    max_upload_bytes: int | None = None,
    max_decompressed_bytes: int | None = None,
    max_zip_files: int | None = None,
) -> tuple[Path, str]:
    """Stream an UploadFile to `uploads/<user_id>/<uuid>`, enforcing size and archive rules.

    Returns (stored_path, clean_original_filename).
    Deletes the temporary file immediately if any limit or safety check fails.
    """
    limit_upload = (
        max_upload_bytes
        if max_upload_bytes is not None
        else MAX_UPLOAD_BYTES_BY_SOURCE.get(source, MAX_UPLOAD_BYTES)
    )
    limit_decomp = (
        max_decompressed_bytes
        if max_decompressed_bytes is not None
        else MAX_DECOMPRESSED_BYTES_BY_SOURCE.get(source, MAX_DECOMPRESSED_BYTES)
    )
    limit_files = max_zip_files if max_zip_files is not None else MAX_ZIP_FILES
    original_filename = validate_upload_filename(source, upload.filename or "")
    settings = get_settings()
    base_dir = Path(uploads_dir if uploads_dir is not None else settings.uploads_dir)
    user_dir = base_dir / str(user_id)
    await asyncio.to_thread(user_dir.mkdir, parents=True, exist_ok=True)

    stored_path = user_dir / str(uuid.uuid4())
    bytes_written = 0

    try:
        with stored_path.open("wb") as out_file:
            while True:
                chunk = await upload.read(STREAM_CHUNK_BYTES)
                if not chunk:
                    break
                bytes_written += len(chunk)
                if bytes_written > limit_upload:
                    raise UploadTooLargeError(
                        f"Upload exceeds maximum size of "
                        f"{limit_upload // (1024 * 1024)} MB."
                    )
                await asyncio.to_thread(out_file.write, chunk)

        if bytes_written == 0:
            raise InvalidUploadArchiveError("Uploaded file is empty.")

        # Offload synchronous archive decompression & validation to worker thread (Finding 5)
        await asyncio.to_thread(
            validate_archive_on_disk,
            stored_path,
            source=source,
            original_filename=original_filename,
            max_decompressed_bytes=limit_decomp,
            max_zip_files=limit_files,
        )
        return stored_path, original_filename
    except Exception:
        await asyncio.to_thread(delete_upload_file, stored_path)
        raise


def is_upload_path(path: Path | str) -> bool:
    """Whether a file is inside the uploads folder, links and '..' resolved."""
    return Path(path).resolve().is_relative_to(get_settings().uploads_dir.resolve())


def delete_upload_file(path: Path | str | None) -> None:
    """Safely delete an uploaded file if it exists on disk."""
    if not path:
        return
    target = Path(path)
    with contextlib.suppress(OSError):
        if target.is_file() or target.is_symlink():
            target.unlink(missing_ok=True)


def _sweep_disk_abandoned(
    base_dir: Path,
    active_path_strs: set[str],
    cutoff_ts: float,
) -> int:
    """Synchronous disk crawler deleting abandoned files older than cutoff."""
    if not base_dir.exists():
        return 0

    active_paths: set[Path] = set()
    for p in active_path_strs:
        with contextlib.suppress(OSError, ValueError):
            active_paths.add(Path(p).resolve())

    deleted_count = 0
    for root, _dirs, files in os.walk(base_dir):
        root_path = Path(root)
        for fname in files:
            fpath = root_path / fname
            try:
                resolved = fpath.resolve()
                if resolved in active_paths:
                    continue
                mtime = fpath.stat().st_mtime
                if mtime < cutoff_ts:
                    fpath.unlink(missing_ok=True)
                    deleted_count += 1
            except OSError:
                continue
    return deleted_count


async def sweep_abandoned_uploads(
    session: AsyncSession,
    *,
    uploads_dir: Path | None = None,
    max_age_hours: float = ABANDONED_UPLOAD_MAX_AGE_HOURS,
    now: datetime | None = None,
) -> int:
    """Delete files in `uploads/` older than 24h not referenced by queued/running jobs."""
    settings = get_settings()
    base_dir = Path(uploads_dir if uploads_dir is not None else settings.uploads_dir)

    current_time = now or datetime.now(UTC)
    cutoff_ts = (current_time - timedelta(hours=max_age_hours)).timestamp()

    stmt = select(Job.payload).where(
        Job.type.in_(
            [
                JobType.IMPORT_FILE.value,
                JobType.BOARDGAME_IMPORT.value,
                JobType.ANILIST_INGEST.value,
                JobType.MAL_SYNC.value,
            ]
        ),
        Job.status.in_([JobStatus.QUEUED.value, JobStatus.RUNNING.value]),
    )
    rows = (await session.execute(stmt)).scalars().all()
    active_path_strs: set[str] = set()
    for payload in rows:
        if isinstance(payload, str):
            with contextlib.suppress(Exception):
                payload = json.loads(payload)
        if isinstance(payload, dict) and payload.get("stored_path"):
            active_path_strs.add(str(payload["stored_path"]))

    return await asyncio.to_thread(_sweep_disk_abandoned, base_dir, active_path_strs, cutoff_ts)
