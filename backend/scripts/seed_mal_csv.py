"""One-off CLI script to seed `mal_stats` from a local CSV file.

Expected CSV columns:
    mal_id,score,members,mal_url
    1,8.75,2081941,https://myanimelist.net/anime/1/Cowboy_Bebop

Usage (local):
    cd backend && uv run python scripts/seed_mal_csv.py /path/to/mal_stats.csv

Usage (Docker Compose):
    docker compose cp mal_stats.csv worker:/app/downloads/mal_stats.csv
    docker compose exec worker uv run python scripts/seed_mal_csv.py /app/downloads/mal_stats.csv
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import logging
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

# Ensure project root is in sys.path when invoked directly
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.core.db import async_session_maker, engine  # noqa: E402
from app.ingestion.mal.job import upsert_mal_stats_batch  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("seed_mal_csv")

BATCH_SIZE = 1000


def parse_csv_row(row: dict[str, str]) -> dict[str, Any] | None:
    """Validate and coerce a single CSV row into a `mal_stats` dict."""
    raw_id = (row.get("mal_id") or "").strip()
    if not raw_id.isdigit():
        return None
    mal_id = int(raw_id)
    if mal_id <= 0:
        return None

    raw_score = (row.get("score") or "").strip()
    score: Decimal | None = None
    if raw_score and raw_score.upper() not in ("N/A", "NULL", "NONE"):
        try:
            val = Decimal(raw_score)
            if Decimal("0") < val <= Decimal("10"):
                score = val.quantize(Decimal("0.01"))
        except InvalidOperation:
            score = None

    raw_members = (row.get("members") or "").strip().replace(",", "")
    try:
        members = max(0, int(float(raw_members))) if raw_members else 0
    except ValueError:
        members = 0

    mal_url = (row.get("mal_url") or "").strip() or f"https://myanimelist.net/anime/{mal_id}"

    return {
        "mal_id": mal_id,
        "score": score,
        "members": members,
        "mal_url": mal_url,
    }


async def seed_mal_csv(csv_path: Path, batch_size: int = BATCH_SIZE) -> tuple[int, int]:
    """Stream CSV and upsert into `mal_stats` in batches. Returns (upserted, skipped)."""
    if not csv_path.is_file():
        raise FileNotFoundError(f"CSV file not found: {csv_path}")

    upserted_total = 0
    skipped_total = 0
    batch: dict[int, dict[str, Any]] = {}

    try:
        with csv_path.open("r", encoding="utf-8", errors="replace", newline="") as fh:
            reader = csv.DictReader(fh)
            for raw_row in reader:
                parsed = parse_csv_row(raw_row)
                if parsed is None:
                    skipped_total += 1
                    continue

                batch[parsed["mal_id"]] = parsed
                if len(batch) >= batch_size:
                    async with async_session_maker() as session:
                        upserted_total += await upsert_mal_stats_batch(
                            session, list(batch.values())
                        )
                        await session.commit()
                    batch.clear()

        if batch:
            async with async_session_maker() as session:
                upserted_total += await upsert_mal_stats_batch(session, list(batch.values()))
                await session.commit()
            batch.clear()
    finally:
        await engine.dispose()

    return upserted_total, skipped_total


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed mal_stats table from a CSV file.")
    parser.add_argument("csv_path", type=Path, help="Path to mal_stats CSV file")
    parser.add_argument("--batch-size", type=int, default=BATCH_SIZE, help="Rows per DB batch")
    args = parser.parse_args()

    upserted, skipped = asyncio.run(seed_mal_csv(args.csv_path, batch_size=args.batch_size))
    logger.info("Finished seeding mal_stats: %d upserted, %d skipped.", upserted, skipped)


if __name__ == "__main__":
    main()
