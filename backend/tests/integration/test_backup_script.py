"""Runs the real backup.sh against Postgres (R42): status recording and pruning."""

from __future__ import annotations

import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.catalog.models import Media

BACKUP_SCRIPT = Path(__file__).resolve().parents[3] / "backup" / "backup.sh"

pytestmark = [
    pytest.mark.docker,
    pytest.mark.skipif(shutil.which("pg_dump") is None, reason="needs the PostgreSQL client"),
]


def _run_backup(url: str, backup_dir: Path, path: str | None = None) -> int:
    env = {**os.environ, "DATABASE_URL": url, "BACKUP_DIR": str(backup_dir)}
    if path is not None:
        env["PATH"] = path
    return subprocess.run(["bash", str(BACKUP_SCRIPT), "--now"], env=env, check=False).returncode


async def test_backup_records_done_and_prunes_old_dumps(
    postgres_url: str, session_factory: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    old_dump, recent_dump = tmp_path / "old.dump", tmp_path / "recent.dump"
    for dump, age_days in ((old_dump, 16), (recent_dump, 5)):
        dump.touch()
        mtime = time.time() - age_days * 86400
        os.utime(dump, (mtime, mtime))

    assert _run_backup(postgres_url, tmp_path) == 0

    async with session_factory() as session:
        row = (await session.execute(text("SELECT * FROM backup_runs"))).mappings().one()
    assert row["status"] == "done"
    assert row["finished_at"] is not None
    assert row["size_bytes"] == (tmp_path / row["file_name"]).stat().st_size
    assert recent_dump.exists()
    assert not old_dump.exists()


async def test_restore_keeps_titles_that_cannot_be_downloaded_again(
    postgres_url: str,
    session_factory: async_sessionmaker[AsyncSession],
    sample_titles: dict[str, Media],
    tmp_path: Path,
) -> None:
    """Board games and books come back with the backup, video games are fetched again (R84, R85)."""
    assert _run_backup(postgres_url, tmp_path) == 0
    dump = next(tmp_path.glob("*.dump"))
    listing = subprocess.run(
        ["pg_restore", "--list", str(dump)], capture_output=True, text=True, check=True
    ).stdout
    with_data = {line.split()[6] for line in listing.splitlines() if " TABLE DATA " in line}
    assert {"media", "books", "boardgames"} <= with_data
    assert "games" not in with_data
    assert not {"sync_connections", "sync_items"} & with_data  # sign-ins stay out of the files
    assert "TABLE public games" in listing


async def test_failing_pg_dump_records_failed(
    postgres_url: str, session_factory: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    fake_pg_dump = fake_bin / "pg_dump"
    fake_pg_dump.write_text("#!/bin/sh\necho \"can't dump\" >&2\nexit 1\n")
    fake_pg_dump.chmod(0o755)

    assert _run_backup(postgres_url, tmp_path, f"{fake_bin}:{os.environ['PATH']}") == 1

    async with session_factory() as session:
        row = (await session.execute(text("SELECT * FROM backup_runs"))).mappings().one()
    assert row["status"] == "failed"
    assert "can't dump" in row["error_message"]


async def test_nightly_loop_keeps_old_dumps_while_backups_fail(
    postgres_url: str, session_factory: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    """The last good dump must survive two weeks of failures (NF-6)."""
    old_dump = tmp_path / "last_good.dump"
    old_dump.touch()
    os.utime(old_dump, (time.time() - 16 * 86400,) * 2)
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    # The second "night" ends the loop
    (fake_bin / "sleep").write_text(
        f"#!/bin/sh\n[ -e {tmp_path}/slept ] && kill $PPID && exec /bin/sleep 5\n"
        f"touch {tmp_path}/slept\n"
    )
    (fake_bin / "pg_dump").write_text("#!/bin/sh\nexit 1\n")
    for script in fake_bin.iterdir():
        script.chmod(0o755)
    env = {
        **os.environ, "DATABASE_URL": postgres_url, "BACKUP_DIR": str(tmp_path),
        "PATH": f"{fake_bin}:{os.environ['PATH']}",
    }
    subprocess.run(["bash", str(BACKUP_SCRIPT)], env=env, check=False, timeout=30)

    async with session_factory() as session:
        assert await session.scalar(text("SELECT status FROM backup_runs")) == "failed"
    assert old_dump.exists()
