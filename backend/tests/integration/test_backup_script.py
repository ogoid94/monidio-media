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
