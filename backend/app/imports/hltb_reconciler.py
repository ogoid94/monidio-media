"""Reconciliation logic for HowLongToBeat exports (I-11)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.games.service import (
    GameData,
    IgdbClient,
    NoGameMatchError,
    find_game_by_title,
    find_platform,
    is_game_unreleased,
    store_game,
)
from app.imports.hltb import STATUS_COLUMNS, HltbGame, ParsedHltbExport
from app.imports.reconcile_common import (
    acquire_user_import_lock,
    append_report_decision,
    get_last_import_at,
    reconcile_library_entry,
    reconcile_rating,
    reconcile_watch_event,
    should_apply_field_change,
    update_last_import_at,
)
from app.imports.schemas import ImportCounts, ImportDecisionEntry, ImportReport
from app.tracking.models import LibraryEntry

_STATUS_ORDER = tuple(STATUS_COLUMNS.values())


async def _match_games(
    parsed: ParsedHltbExport,
    counts: ImportCounts,
    report: ImportReport,
    client: IgdbClient | None,
) -> dict[int, tuple[GameData, list[HltbGame]]]:
    """Find the games on IGDB and group rows of the same game on several platforms."""
    matches: dict[int, tuple[GameData, list[HltbGame]]] = {}
    for row in parsed.games:
        reason, is_ambiguous = "Only on Replay or a custom list, which the app doesn't have", False
        if row.status is not None:
            try:
                game, note = await find_game_by_title(row.title, row.platform, client=client)
                if note and note not in report.warnings:
                    report.warnings.append(note)
                matches.setdefault(game.igdb_id, (game, []))[1].append(row)
                continue
            except NoGameMatchError as exc:
                reason, is_ambiguous = str(exc), exc.is_ambiguous
        entry = ImportDecisionEntry(title=row.title, field=row.platform, reason=reason)
        if is_ambiguous:
            counts.ambiguous += 1
            report.ambiguous.append(entry)
        else:
            counts.unmatched += 1
            report.unmatched.append(entry)
    return matches


def _save_progress(
    entry: LibraryEntry,
    game: GameData,
    row: HltbGame,
    *,
    changed_at: datetime | None,
    entry_updated_at: datetime | None,
    last_import_at: datetime | None,
    counts: ImportCounts,
    report: ImportReport,
) -> None:
    """Save hours played and platform (S-6) with the same conflict rule as other fields."""
    platform = find_platform(game, row.platform) or row.platform
    for name, value in (("hours_played", row.hours), ("platform", platform)):
        current = getattr(entry, name)
        should_apply, reason = should_apply_field_change(
            existing_val=current,
            new_val=value,
            imported_ts=changed_at if current is not None else None,
            existing_updated_at=entry_updated_at if current is not None else None,
            last_import_at=last_import_at,
        )
        if should_apply:
            setattr(entry, name, value)
            if entry_updated_at is None:
                continue  # part of the new entry, which is already counted
            counts.updated += 1
            append_report_decision(
                report.updated,
                ImportDecisionEntry(title=game.title, field=name, reason=reason),
            )


async def reconcile_hltb_export(
    session: AsyncSession,
    user_id: uuid.UUID,
    parsed: ParsedHltbExport,
    *,
    igdb_client: IgdbClient | None = None,
) -> tuple[ImportCounts, ImportReport]:
    """Save the games of an export inside a per-user advisory-locked transaction."""
    counts = ImportCounts()
    report = ImportReport(warnings=list(parsed.warnings))
    # Takes a while for long lists, so before the lock
    matches = await _match_games(parsed, counts, report, igdb_client)

    await acquire_user_import_lock(session, user_id)
    now = datetime.now(UTC)
    last_import_at = await get_last_import_at(session, user_id, "hltb")
    entries = {
        entry.media_id: entry
        for entry in await session.scalars(
            select(LibraryEntry).where(LibraryEntry.user_id == user_id)
        )
    }

    for game, rows in matches.values():
        # The same game on several platforms is one title here: the most active row counts
        main = min(rows, key=lambda row: _STATUS_ORDER.index(row.status or ""))
        media = await store_game(session, game)
        previous = entries.get(media.id)
        entry_updated_at = previous.updated_at if previous else None
        changed_at = main.updated_at or main.completed_on
        if last_import_at and entry_updated_at and entry_updated_at <= last_import_at:
            # Nothing changed in the app since the last upload, so the file counts. Comparing times
            # would miss a change made between the last export and its upload.
            changed_at = None
        await reconcile_library_entry(
            session,
            user_id=user_id,
            media_id=media.id,
            title=game.title,
            status=main.status,
            status_ts=changed_at,
            notes=main.notes,
            notes_ts=changed_at,
            default_status_if_created=main.status or "plan_to_watch",
            last_import_at=last_import_at,
            counts=counts,
            report=report,
            now=now,
            entries_cache=entries,
        )
        if await is_game_unreleased(session, media.id):
            continue  # can only be Want to Play (S-13)

        _save_progress(
            entries[media.id],
            game,
            main,
            changed_at=changed_at,
            entry_updated_at=entry_updated_at,
            last_import_at=last_import_at,
            counts=counts,
            report=report,
        )
        if main.rating is not None:
            await reconcile_rating(
                session,
                user_id=user_id,
                media_id=media.id,
                title=game.title,
                season_number=None,
                episode_number=None,
                rating_val=main.rating,
                rated_at=changed_at,
                source="hltb",
                last_import_at=last_import_at,
                counts=counts,
                report=report,
                now=now,
            )
        finished = sorted(
            (row.completed_on for row in rows if row.is_completed),
            key=lambda date: (date is None, date or now),
        )
        for number, completed_on in enumerate(finished, start=1):
            await reconcile_watch_event(
                session,
                user_id=user_id,
                media_id=media.id,
                title=game.title,
                season_number=None,
                episode_number=None,
                watched_at=completed_on,
                play_index=number,
                source="hltb",
                counts=counts,
                report=report,
                now=now,
            )

    await update_last_import_at(session, user_id, "hltb", now)
    return counts, report
