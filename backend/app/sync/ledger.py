"""What the sync has seen or sent, so nothing is added twice (`sync_items`)."""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.sync.models import SyncConnection, SyncItem
from app.sync.remote import RemoteTitle

_COLUMNS = ("title", "media_id", "remote_version", "in_library", "plays", "watched", "problem")


class ConnectionChangedError(Exception):
    """The user disconnected or switched the account or profile while the sync was running."""


async def lock_connection(session: AsyncSession, connection: SyncConnection) -> uuid.UUID:
    """Wait for the user's other changes and imports, then return the user's ID.

    Released at the end of the transaction. Always in this order: imports only take the first.
    """
    for name in ("import", "tracking"):
        await session.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:name), hashtext(:user_id))"),
            {"name": name, "user_id": str(connection.user_id)},
        )
    is_same = await session.scalar(
        select(SyncConnection.id)
        .where(
            SyncConnection.id == connection.id,
            SyncConnection.profile_id.is_not_distinct_from(connection.profile_id),
        )
        .with_for_update(read=True)
    )
    if is_same is None:
        raise ConnectionChangedError
    return connection.user_id


def _to_json(watched: Mapping[str, datetime | None]) -> dict[str, str | None]:
    return {key: date.isoformat() if date else None for key, date in watched.items()}


class Ledger:
    """The rows of one connection, kept in memory for the duration of a sync."""

    def __init__(
        self,
        maker: async_sessionmaker[AsyncSession],
        connection: SyncConnection,
        items: Iterable[SyncItem],
    ) -> None:
        self._maker = maker
        self.connection = connection
        self._items = {(item.kind, item.external_id): item for item in items}

    @classmethod
    async def load(
        cls, maker: async_sessionmaker[AsyncSession], connection: SyncConnection
    ) -> Ledger:
        async with maker() as session:
            items = await session.scalars(
                select(SyncItem).where(SyncItem.connection_id == connection.id)
            )
            return cls(maker, connection, items.all())

    def get(self, title: RemoteTitle) -> SyncItem | None:
        return self._items.get((title.kind, title.external_id))

    def find(self, kind: str, external_id: str) -> SyncItem | None:
        return self._items.get((kind, external_id))

    def find_id(self, external_id: str) -> SyncItem | None:
        """For Stremio, whose IDs are unique across movies and shows."""
        return self.find("tv", external_id) or self.find("movie", external_id)

    def by_media_id(self) -> dict[uuid.UUID, SyncItem]:
        return {item.media_id: item for item in self._items.values() if item.media_id}

    def _merge(
        self,
        title: RemoteTitle,
        *,
        media_id: uuid.UUID | None,
        watched: Mapping[str, datetime | None],
        in_library: bool,
        problem: str | None,
    ) -> SyncItem:
        old = self.get(title)
        return SyncItem(
            connection_id=self.connection.id,
            kind=title.kind,
            external_id=title.external_id,
            title=title.title,
            media_id=media_id or (old.media_id if old else None),
            remote_version=title.version,
            in_library=in_library or bool(old and old.in_library),
            plays=title.plays,
            watched={**(old.watched if old else {}), **_to_json(watched)},
            problem=problem,
        )

    async def _write(self, session: AsyncSession, items: Sequence[SyncItem]) -> None:
        if not items:
            return
        stmt = pg_insert(SyncItem)
        rows = [
            {
                "connection_id": item.connection_id,
                "kind": item.kind,
                "external_id": item.external_id,
                **{column: getattr(item, column) for column in _COLUMNS},
            }
            for item in items
        ]
        await session.execute(
            stmt.on_conflict_do_update(
                index_elements=["connection_id", "kind", "external_id"],
                set_={column: stmt.excluded[column] for column in _COLUMNS},
            ),
            rows,
        )
        for item in items:
            self._items[(item.kind, item.external_id)] = item

    async def note_unchanged(self, titles: Sequence[RemoteTitle]) -> None:
        """Remember titles without news: a new version, or something the app ignores."""
        if not titles:
            return
        async with self._maker() as session:
            await lock_connection(session, self.connection)
            await self._write(
                session,
                [
                    self._merge(
                        title,
                        media_id=None,
                        watched={},
                        in_library=title.in_library,
                        problem=title.problem,
                    )
                    for title in titles
                ],
            )
            await session.commit()

    async def save_pulled(
        self,
        session: AsyncSession,
        title: RemoteTitle,
        *,
        media_id: uuid.UUID | None,
        handled: Mapping[str, datetime | None],
        is_library_handled: bool,
        problem: str | None,
    ) -> None:
        """Record what was added to the app. What had no match stays open for later."""
        await self._write(
            session,
            [
                self._merge(
                    title,
                    media_id=media_id,
                    watched=handled,
                    in_library=title.in_library and is_library_handled,
                    problem=problem,
                )
            ],
        )

    async def save_sent(
        self, sent: Sequence[RemoteTitle], media_ids: Sequence[uuid.UUID | None]
    ) -> None:
        """Record what was added to the account, so it doesn't come back as news."""
        async with self._maker() as session:
            await lock_connection(session, self.connection)
            await self._write(
                session,
                [
                    self._merge(
                        title,
                        media_id=media_id,
                        watched=title.watched,
                        in_library=title.in_library,
                        problem=old.problem if (old := self.get(title)) else None,
                    )
                    for title, media_id in zip(sent, media_ids, strict=True)
                ],
            )
            await session.commit()
