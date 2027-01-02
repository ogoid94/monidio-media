"""Background worker container process.

Orchestrates:
1. Startup migration revision assertions (assert_db_at_head, FT-7, AC-2).
2. APScheduler enqueue-only scheduled jobs (AC-10).
3. Concurrent lane worker execution loops with bounded concurrency (AC-9):
   - 'bulk' lane: concurrency 1 (BULK_LANE_CONCURRENCY).
   - 'other' lane: concurrency 2 (OTHER_LANE_CONCURRENCY).
4. Regular 30s heartbeat loop with lease verification (FT-2).
5. CPU-bound thread offloading via asyncio.to_thread (FT-3).
6. 60s background reaper loop recovering or failing stale jobs (FT-4, B-5).
"""

from __future__ import annotations

import asyncio
import contextlib
import inspect
import logging
import signal
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.boardgames.service import run_boardgame_import
from app.books.service import close_openlibrary_client, run_book_refresh
from app.core.app_settings import get_weekly_refresh
from app.core.config import get_settings
from app.core.datetime_utils import resolve_user_tz
from app.core.db import assert_db_at_head, async_session_maker, engine
from app.core.jobs import (
    BULK_LANE_CONCURRENCY,
    OTHER_LANE_CONCURRENCY,
    Job,
    JobAlreadyActiveError,
    JobStatus,
    JobType,
    Lane,
    LeaseLostError,
    claim_next_job,
    enqueue_job,
    finish_job,
    reap_stale_jobs,
    update_heartbeat,
)
from app.core.uploads import is_upload_path, sweep_abandoned_uploads
from app.games.service import close_igdb_client, run_game_refresh
from app.imports.service import run_import_file_job
from app.ingestion.anibridge.job import run_anibridge_sync
from app.ingestion.anilist.job import run_anilist_ingest
from app.ingestion.imdb.job import run_imdb_refresh
from app.ingestion.mal.job import run_mal_sync
from app.screen.client import TmdbApiClient
from app.screen.service import run_tmdb_refresh_library
from app.sync.service import enqueue_due_sync, run_remote_sync

logger = logging.getLogger(__name__)

# Type aliases for worker components
SessionFactory = async_sessionmaker[AsyncSession]
JobHandler = Callable[[uuid.UUID, dict[str, Any]], Any]

# Operational intervals
HEARTBEAT_INTERVAL_SECONDS = 30.0
REAPER_INTERVAL_SECONDS = 60.0
POLL_IDLE_SECONDS = 1.0

# Handler registry for job execution
JOB_HANDLERS: dict[str, JobHandler] = {}


def register_handler(
    job_type: str | JobType,
    handler: JobHandler,
) -> None:
    """Register an execution handler for a specific background job type."""
    key = job_type.value if isinstance(job_type, JobType) else str(job_type)
    JOB_HANDLERS[key] = handler


register_handler(JobType.ANILIST_INGEST, run_anilist_ingest)
register_handler(JobType.MAL_SYNC, run_mal_sync)
register_handler(JobType.IMDB_REFRESH, run_imdb_refresh)
register_handler(JobType.ANIBRIDGE_SYNC, run_anibridge_sync)
register_handler(JobType.TMDB_REFRESH_LIBRARY, run_tmdb_refresh_library)
register_handler(JobType.IMPORT_FILE, run_import_file_job)
register_handler(JobType.BOARDGAME_IMPORT, run_boardgame_import)
register_handler(JobType.BOOK_REFRESH, run_book_refresh)
register_handler(JobType.GAME_REFRESH, run_game_refresh)
register_handler(JobType.REMOTE_SYNC, run_remote_sync)


#: How often to look for connected accounts that are due (each one every 30 minutes)
SYNC_CHECK_MINUTES = 5
SCHEDULER_TIMEZONE = ZoneInfo("Europe/Zurich")
#: How late a busy worker may start a daily or weekly job. By default APScheduler skips it after 1 s
MISFIRE_GRACE_SECONDS = 600

SCHEDULED_JOBS_SPEC: dict[JobType, tuple[int, int]] = {
    JobType.TMDB_REFRESH_LIBRARY: (4, 0),  # Daily 04:00 Europe/Zurich
    JobType.ANILIST_INGEST: (4, 30),       # Daily 04:30 Europe/Zurich
    JobType.ANIBRIDGE_SYNC: (4, 45),       # Daily 04:45 Europe/Zurich
    JobType.BOOK_REFRESH: (5, 0),          # Daily 05:00 Europe/Zurich
    JobType.GAME_REFRESH: (5, 15),         # Daily 05:15 Europe/Zurich
}

#: Weekly refresh, if it is switched on in Settings (R132). The bulk lane runs one job at a time,
#: in this order.
WEEKLY_REFRESH_JOBS: tuple[JobType, ...] = (
    JobType.ANILIST_INGEST,
    JobType.ANIBRIDGE_SYNC,
    JobType.MAL_SYNC,
    JobType.IMDB_REFRESH,
)


#: How often to look whether it is Sunday 03:00 in the time zone of the admin. All time zones are a
#: multiple of 15 minutes away from UTC.
WEEKLY_REFRESH_CHECK_MINUTES = 15


def is_weekly_refresh_due(now: datetime, timezone: ZoneInfo) -> bool:
    """Whether Sunday 03:00 in this time zone fell in the quarter of an hour that holds now.

    If the clocks skip that hour, it is the moment right after; if they repeat it, the first one.
    """
    utc = now.astimezone(UTC)
    start = utc.replace(
        minute=utc.minute - utc.minute % WEEKLY_REFRESH_CHECK_MINUTES, second=0, microsecond=0
    )
    local = start.astimezone(timezone)
    due = datetime(local.year, local.month, local.day, 3, tzinfo=timezone).astimezone(UTC)
    window = timedelta(minutes=WEEKLY_REFRESH_CHECK_MINUTES)
    return local.isoweekday() == 7 and start <= due < start + window


def build_scheduled_triggers() -> dict[JobType, CronTrigger]:
    """Build DST-aware Europe/Zurich CronTriggers for all scheduled daily jobs."""
    return {
        job_type: CronTrigger(hour=hour, minute=minute, timezone=SCHEDULER_TIMEZONE)
        for job_type, (hour, minute) in SCHEDULED_JOBS_SPEC.items()
    }


# APScheduler instance configured for Swiss timezone (Europe/Zurich)
scheduler = AsyncIOScheduler(timezone=SCHEDULER_TIMEZONE)


async def enqueue_scheduled_job(
    session_factory: SessionFactory | None = None,
    job_type: JobType = JobType.TMDB_REFRESH_LIBRARY,
    *,
    now: datetime | None = None,
    slot_dedupe_seconds: int = 7200,
) -> Job | None:
    """Enqueue a scheduled job at most once per scheduled window.

    - Guards against duplicate execution if the worker restarts around 04:00 after a fast run
      already finished (`status='done'`) within the same window.
    - The window of two hours also covers the weekly refresh: what it did on Sunday at 03:00 is
      not repeated by the daily runs at 04:30 and 04:45.
    - Uses `enqueue_job` (`INSERT ... ON CONFLICT DO NOTHING`) to atomically deduplicate
      against any `queued` or `running` job.
    """
    maker = session_factory or async_session_maker
    current_time = now or datetime.now(UTC)
    if current_time.tzinfo is None:
        current_time = current_time.replace(tzinfo=UTC)
    cutoff = current_time - timedelta(seconds=slot_dedupe_seconds)

    async with maker() as session:
        recent_done_stmt = (
            select(Job.id)
            .where(
                Job.type == job_type.value,
                Job.status == JobStatus.DONE.value,
                Job.finished_at >= cutoff,
            )
            .limit(1)
        )
        if (await session.execute(recent_done_stmt)).scalar_one_or_none() is not None:
            logger.info(
                "Scheduled job %s already completed in current window; skipping.",
                job_type.value,
            )
            return None

        try:
            job = await enqueue_job(session, job_type, run_after=current_time)
            await session.commit()
            logger.info("Scheduled job %s enqueued (id=%s).", job_type.value, job.id)
            return job
        except JobAlreadyActiveError:
            await session.rollback()
            logger.info("Scheduled job %s is already active; skipping.", job_type.value)
            return None


async def enqueue_weekly_refresh(
    session_factory: SessionFactory | None = None,
    *,
    now: datetime | None = None,
) -> list[Job]:
    """Enqueue the refresh of all anime data, if it is switched on and Sunday 03:00 for the admin
    who did that (R132)."""
    maker = session_factory or async_session_maker
    async with maker() as session:
        enabled, timezone = await get_weekly_refresh(session)
    start = now or datetime.now(UTC)
    if not enabled or not is_weekly_refresh_due(start, resolve_user_tz(timezone)[0]):
        return []
    jobs: list[Job] = []
    for position, job_type in enumerate(WEEKLY_REFRESH_JOBS):
        # Jobs are claimed by run_after, so one second apart keeps them in order
        job = await enqueue_scheduled_job(
            maker, job_type, now=start + timedelta(seconds=position)
        )
        if job is not None:
            jobs.append(job)
    return jobs


def setup_scheduler(
    session_factory: SessionFactory | None = None,
) -> AsyncIOScheduler:
    """Configure APScheduler triggers for scheduled jobs (ARCHITECTURE §5, AC-10).

    Schedules:
    - tmdb_refresh_library: Daily 04:00 Europe/Zurich
    - anilist_ingest: Daily 04:30 Europe/Zurich
    - anibridge_sync: Daily 04:45 Europe/Zurich
    - book_refresh: Daily 05:00 Europe/Zurich
    - game_refresh: Daily 05:15 Europe/Zurich
    - weekly refresh: every 15 minutes, if it is switched on and Sunday 03:00 for its admin
    - remote_sync: every 5 minutes, if a connected account is due
    """
    if scheduler.running:
        scheduler.remove_all_jobs()

    triggers = build_scheduled_triggers()

    for job_type, trigger in triggers.items():
        scheduler.add_job(
            enqueue_scheduled_job,
            trigger=trigger,
            args=[session_factory, job_type],
            id=f"job_{job_type.value}",
            name=f"Daily {job_type.value} enqueue",
            misfire_grace_time=MISFIRE_GRACE_SECONDS,
            replace_existing=True,
        )
    scheduler.add_job(
        enqueue_weekly_refresh,
        trigger=CronTrigger(minute=f"*/{WEEKLY_REFRESH_CHECK_MINUTES}", timezone=UTC),
        args=[session_factory],
        id="job_weekly_refresh",
        name="Enqueue the weekly refresh",
        misfire_grace_time=MISFIRE_GRACE_SECONDS,
        replace_existing=True,
    )
    scheduler.add_job(
        enqueue_due_sync,
        trigger=IntervalTrigger(minutes=SYNC_CHECK_MINUTES, timezone=SCHEDULER_TIMEZONE),
        args=[session_factory],
        id="job_remote_sync",
        name="Enqueue the sync of connected accounts",
        replace_existing=True,
    )

    return scheduler




def start_scheduler(
    session_factory: SessionFactory | None = None,
) -> AsyncIOScheduler:
    """Start the APScheduler instance with configured scheduled jobs."""
    setup_scheduler(session_factory)
    if not scheduler.running:
        scheduler.start()
    return scheduler


async def run_heartbeat_loop(
    job_id: uuid.UUID,
    lease_token: uuid.UUID,
    stop_event: asyncio.Event,
    abort_event: asyncio.Event,
    session_factory: SessionFactory,
    interval: float = HEARTBEAT_INTERVAL_SECONDS,
) -> None:
    """Periodically update heartbeat_at in the database for the active job.

    If LeaseLostError occurs (reassigned/stale lease, FT-2), abort_event is set.
    """
    while not stop_event.is_set() and not abort_event.is_set():
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop_event.wait(), timeout=interval)
            break

        if stop_event.is_set() or abort_event.is_set():
            break

        try:
            async with session_factory() as session:
                await update_heartbeat(session, job_id, lease_token)
                await session.commit()
                logger.debug("Heartbeat updated for job %s", job_id)
        except LeaseLostError:
            logger.warning(
                "Lease lost during heartbeat for job %s (token %s). Aborting job.",
                job_id,
                lease_token,
            )
            abort_event.set()
            break
        except Exception as exc:
            logger.error("Heartbeat error for job %s: %s", job_id, exc)


async def execute_job(
    job_id: uuid.UUID,
    job_type: str,
    payload: dict[str, Any],
    abort_event: asyncio.Event,
    started_by: uuid.UUID | None = None,
) -> None:
    """Execute the registered handler for the job, offloading CPU work when needed (FT-3)."""
    if abort_event.is_set():
        raise asyncio.CancelledError("Execution aborted before start due to lost lease")

    if job_type not in JOB_HANDLERS:
        raise RuntimeError(f"No handler registered for job type '{job_type}'")

    stored_path = payload.get("stored_path")
    if stored_path and not await asyncio.to_thread(is_upload_path, str(stored_path)):
        raise RuntimeError("The file of this job is not an upload")  # handlers delete it

    handler = JOB_HANDLERS[job_type]
    kwargs: dict[str, Any] = {}
    with contextlib.suppress(ValueError, TypeError):
        sig = inspect.signature(handler)
        if "started_by" in sig.parameters and started_by is not None:
            kwargs["started_by"] = started_by

    if asyncio.iscoroutinefunction(handler):
        coro = handler(job_id, payload, **kwargs)
        if asyncio.iscoroutine(coro):
            await coro
    else:
        # Offload synchronous/CPU-bound handler to thread pool so event loop can heartbeat (FT-3)
        await asyncio.to_thread(handler, job_id, payload, **kwargs)


async def run_job_lifecycle(
    job_id: uuid.UUID,
    job_type: str,
    payload: dict[str, Any],
    lease_token: uuid.UUID,
    session_factory: SessionFactory,
    heartbeat_interval: float = HEARTBEAT_INTERVAL_SECONDS,
    started_by: uuid.UUID | None = None,
) -> None:
    """Run job execution alongside concurrent heartbeat monitoring."""
    stop_heartbeat = asyncio.Event()
    abort_event = asyncio.Event()

    heartbeat_task = asyncio.create_task(
        run_heartbeat_loop(
            job_id=job_id,
            lease_token=lease_token,
            stop_event=stop_heartbeat,
            abort_event=abort_event,
            session_factory=session_factory,
            interval=heartbeat_interval,
        )
    )

    exec_task = asyncio.create_task(
        execute_job(job_id, job_type, payload, abort_event, started_by=started_by)
    )
    abort_watcher_task = asyncio.create_task(abort_event.wait())

    try:
        await asyncio.wait(
            {exec_task, abort_watcher_task},
            return_when=asyncio.FIRST_COMPLETED,
        )

        if abort_event.is_set():
            logger.warning(
                "Lease lost for job %s (token %s). Aborting in-flight execution and rolling back.",
                job_id,
                lease_token,
            )
            exec_task.cancel()
            await asyncio.gather(exec_task, return_exceptions=True)
            if not abort_watcher_task.done():
                abort_watcher_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await abort_watcher_task
            return

        if not abort_watcher_task.done():
            abort_watcher_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await abort_watcher_task

        await exec_task
        stop_heartbeat.set()

        async with session_factory() as session:
            await finish_job(
                session,
                job_id,
                lease_token,
                status=JobStatus.DONE,
            )
            await session.commit()
            logger.info("Job %s completed successfully (status=done)", job_id)

            if job_type in (
                JobType.ANILIST_INGEST.value,
                JobType.TMDB_REFRESH_LIBRARY.value,
                JobType.ANIBRIDGE_SYNC.value,
            ):
                try:
                    from app.tracking.service import reconcile_followed_completed_entries

                    await reconcile_followed_completed_entries(session)
                    await session.commit()
                except Exception as exc:
                    logger.warning(
                        "Failed to reconcile followed completed entries after %s: %s",
                        job_type,
                        exc,
                    )

    except LeaseLostError:
        logger.warning(
            "Job %s attempted to finish with lost lease token %s (FT-2). Rolling back.",
            job_id,
            lease_token,
        )
    except asyncio.CancelledError:
        logger.info("Job %s lifecycle cancelled externally.", job_id)
        if not exec_task.done():
            exec_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await exec_task
        raise
    except Exception as exc:
        logger.exception("Job %s failed with error: %s", job_id, exc)
        stop_heartbeat.set()
        if not abort_event.is_set():
            try:
                async with session_factory() as session:
                    await finish_job(
                        session,
                        job_id,
                        lease_token,
                        status=JobStatus.FAILED,
                        error=str(exc),
                    )
                    await session.commit()
            except LeaseLostError:
                logger.warning("Job %s failed but lease was lost; cannot record failure.", job_id)
    finally:
        stop_heartbeat.set()
        if not abort_watcher_task.done():
            abort_watcher_task.cancel()
        if not exec_task.done():
            exec_task.cancel()
        await asyncio.gather(heartbeat_task, abort_watcher_task, exec_task, return_exceptions=True)


async def run_lane_worker(
    lane: Lane,
    concurrency_limit: int,
    stop_event: asyncio.Event,
    session_factory: SessionFactory,
    poll_idle_seconds: float = POLL_IDLE_SECONDS,
) -> None:
    """Worker loop managing concurrent task execution for a specific lane."""
    semaphore = asyncio.Semaphore(concurrency_limit)
    running_tasks: set[asyncio.Task[None]] = set()

    logger.info("Started %s lane worker with concurrency limit %d", lane.value, concurrency_limit)

    while not stop_event.is_set():
        if semaphore.locked():
            acquire_task = asyncio.create_task(semaphore.acquire())
            stop_task = asyncio.create_task(stop_event.wait())
            _, pending = await asyncio.wait(
                {acquire_task, stop_task},
                return_when=asyncio.FIRST_COMPLETED,
            )
            for t in pending:
                t.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await t
            if stop_event.is_set():
                if acquire_task.done() and not acquire_task.cancelled():
                    semaphore.release()
                break
        else:
            await semaphore.acquire()
            if stop_event.is_set():
                semaphore.release()
                break

        permit_transferred = False
        try:
            async with session_factory() as session:
                job = await claim_next_job(session, lane)
                if job is not None:
                    await session.commit()
                    job_id = job.id
                    job_type = job.type
                    job_payload = dict(job.payload or {})
                    started_by = job.created_by
                    if started_by is not None and "started_by" not in job_payload:
                        job_payload["started_by"] = str(started_by)
                    lease_token = job.lease_token
                    assert lease_token is not None

                    task = asyncio.create_task(
                        run_job_lifecycle(
                            job_id=job_id,
                            job_type=job_type,
                            payload=job_payload,
                            lease_token=lease_token,
                            session_factory=session_factory,
                            started_by=started_by,
                        )
                    )
                    running_tasks.add(task)
                    task.add_done_callback(lambda _: semaphore.release())
                    task.add_done_callback(running_tasks.discard)
                    permit_transferred = True

        except Exception as exc:
            logger.error("Error in %s lane worker claim loop: %s", lane.value, exc)
        finally:
            if not permit_transferred:
                semaphore.release()

        if not permit_transferred and not stop_event.is_set():
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop_event.wait(), timeout=poll_idle_seconds)

    if running_tasks:
        logger.info(
            "Waiting for %d running tasks in %s lane to complete...",
            len(running_tasks),
            lane.value,
        )
        await asyncio.gather(*running_tasks, return_exceptions=True)


async def run_reaper_loop(
    stop_event: asyncio.Event,
    session_factory: SessionFactory,
    interval: float = REAPER_INTERVAL_SECONDS,
    stale_threshold_seconds: int = 600,
) -> None:
    """Periodic reaper task requeueing stale jobs or marking them failed after 3 attempts (FT-4)."""
    logger.info(
        "Started background reaper loop (interval=%.1fs, threshold=%ds)",
        interval,
        stale_threshold_seconds,
    )
    while not stop_event.is_set():
        try:
            async with session_factory() as session:
                requeued, failed = await reap_stale_jobs(
                    session,
                    stale_threshold_seconds=stale_threshold_seconds,
                )
                swept = await sweep_abandoned_uploads(session)
                await session.commit()
                if requeued > 0 or failed > 0 or swept > 0:
                    logger.info(
                        "Reaper pass complete: requeued=%d, failed=%d, swept_uploads=%d",
                        requeued,
                        failed,
                        swept,
                    )
        except Exception as exc:
            logger.error("Error in reaper loop: %s", exc)

        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop_event.wait(), timeout=interval)


async def startup_check(target_engine: AsyncEngine | None = None) -> None:
    """Verify database revision is at head on worker startup (FT-7, AC-2).

    Exits non-zero (SystemExit 1) if database is unmigrated or behind head.
    """
    check_engine = target_engine or engine
    await assert_db_at_head(check_engine)


async def run_worker(
    target_engine: AsyncEngine | None = None,
    session_factory: SessionFactory | None = None,
) -> None:
    """Worker process main entry point."""
    logger.info("Initializing Media Tracker worker process...")
    settings = get_settings()

    # 1. Startup migration check (FT-7, AC-2)
    if settings.env != "test":
        await startup_check(target_engine)

    active_session_maker = session_factory or async_session_maker

    # 2. Start APScheduler (AC-10)
    start_scheduler(active_session_maker)

    # 3. Setup shutdown coordination
    stop_event = asyncio.Event()

    def _handle_signal() -> None:
        logger.info("Shutdown signal received; stopping worker tasks...")
        stop_event.set()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(NotImplementedError):
            loop.add_signal_handler(sig, _handle_signal)

    # 4. Launch concurrent lane workers and reaper
    bulk_task = asyncio.create_task(
        run_lane_worker(
            Lane.BULK,
            BULK_LANE_CONCURRENCY,
            stop_event,
            active_session_maker,
        )
    )
    other_task = asyncio.create_task(
        run_lane_worker(
            Lane.OTHER,
            OTHER_LANE_CONCURRENCY,
            stop_event,
            active_session_maker,
        )
    )
    reaper_task = asyncio.create_task(
        run_reaper_loop(
            stop_event,
            active_session_maker,
        )
    )

    try:
        await asyncio.gather(bulk_task, other_task, reaper_task)
    finally:
        if scheduler.running:
            scheduler.shutdown()
        with contextlib.suppress(Exception):
            await TmdbApiClient.close_shared_client()
        await close_openlibrary_client()
        await close_igdb_client()
        logger.info("Worker process exited cleanly.")


def main() -> None:
    """Entry point for CLI or docker container execution."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    # At INFO httpx logs every address, and those of TMDB contain the API key
    logging.getLogger("httpx").setLevel(logging.WARNING)
    asyncio.run(run_worker())


if __name__ == "__main__":
    main()
