"""Comprehensive unit tests for Media Catalog Core (Milestone M0.3).

Covers:
- Pydantic v2 schemas and validation constraints
- Domain exceptions hierarchy
- catalog.service.get_or_create (resolution, enrichment, constraints, savepoint race recovery)
- catalog.service.bulk_upsert_anime (polymorphism, deduplication, batching, idempotency)
- Auxiliary CRUD functions (get_media_by_id, get_media_by_ids, update_media, delete_media)
- Database model metadata constraint checks
- Architectural AST boundary compliance
"""

from __future__ import annotations

import ast
import uuid
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.exc import IntegrityError

from app.catalog.exceptions import (
    CatalogError,
    InvalidMediaKindError,
    MediaConstraintViolationError,
    MediaNotFoundError,
)
from app.catalog.models import Media
from app.catalog.schemas import (
    AnimeUpsertItem,
)
from app.catalog.service import (
    bulk_upsert_anime,
    get_media_by_external_id,
    get_media_by_id,
    get_media_by_ids,
    get_or_create,
)

# ===========================================================================
# In-Memory Test Double Session
# ===========================================================================


class InMemoryResult:
    """Mock synchronous result object returned by AsyncSession.execute."""

    def __init__(self, value: Any = None) -> None:
        self._value = value

    def scalar_one_or_none(self) -> Any:
        return self._value

    def scalar_one(self) -> Any:
        if self._value is None:
            raise ValueError("No rows found")
        return self._value

    def scalars(self) -> InMemoryResult:
        return self

    def all(self) -> list[Any]:
        if isinstance(self._value, list):
            return self._value
        return [self._value] if self._value is not None else []

    def fetchall(self) -> list[Any]:
        if isinstance(self._value, list):
            return self._value
        return [self._value] if self._value is not None else []


class InMemoryCatalogSession:
    """In-memory session double for catalog unit tests without a database container."""

    def __init__(self) -> None:
        self.media: dict[uuid.UUID, Media] = {}
        self.anime_by_anilist: dict[int, Media] = {}
        self.screen_by_tmdb: dict[tuple[str, int], Media] = {}
        self._pending_add: list[Any] = []
        self.simulate_race_condition: bool = False
        self.preexisting_race_media: Media | None = None
        self.committed: bool = False
        self.rolled_back: bool = False

    def add(self, obj: Any) -> None:
        self._pending_add.append(obj)

    def begin_nested(self) -> Any:
        session = self

        class _Savepoint:
            async def __aenter__(self_sp: Any) -> Any:
                return self_sp

            async def __aexit__(
                self_sp: Any, exc_type: Any, exc_val: Any, exc_tb: Any
            ) -> bool:
                if exc_type is not None:
                    # Savepoint rollback discards pending added objects
                    session._pending_add.clear()
                return False

        return _Savepoint()

    async def flush(self) -> None:
        if self.simulate_race_condition:
            self.simulate_race_condition = False
            if self.preexisting_race_media is not None:
                winner = self.preexisting_race_media
                if winner.id is None:
                    winner.id = uuid.uuid4()
                self.media[winner.id] = winner
                if winner.kind == "anime" and winner.anilist_id is not None:
                    self.anime_by_anilist[winner.anilist_id] = winner
                elif winner.kind in ("movie", "tv") and winner.tmdb_id is not None:
                    self.screen_by_tmdb[(winner.kind, winner.tmdb_id)] = winner
            self._pending_add.clear()
            raise IntegrityError(
                "duplicate key value violates unique constraint uq_media_anilist_id",
                {},
                None,
            )

        items = list(self._pending_add)
        self._pending_add.clear()
        for obj in items:
            if isinstance(obj, Media):
                if obj.id is None:
                    obj.id = uuid.uuid4()
                # Unique constraint checks
                if obj.kind == "anime" and obj.anilist_id is not None:
                    if (
                        obj.anilist_id in self.anime_by_anilist
                        and self.anime_by_anilist[obj.anilist_id] is not obj
                    ):
                        raise IntegrityError(
                            "duplicate key value violates unique constraint uq_media_anilist_id",
                            {},
                            None,
                        )
                    self.anime_by_anilist[obj.anilist_id] = obj
                elif obj.kind in ("movie", "tv") and obj.tmdb_id is not None:
                    key = (obj.kind, obj.tmdb_id)
                    if key in self.screen_by_tmdb and self.screen_by_tmdb[key] is not obj:
                        raise IntegrityError(
                            "duplicate key value violates unique constraint uq_media_kind_tmdb_id",
                            {},
                            None,
                        )
                    self.screen_by_tmdb[key] = obj
                self.media[obj.id] = obj

    async def commit(self) -> None:
        await self.flush()
        self.committed = True

    async def rollback(self) -> None:
        self._pending_add.clear()
        self.rolled_back = True

    async def delete(self, obj: Any) -> None:
        if isinstance(obj, Media):
            if obj.id in self.media:
                del self.media[obj.id]
            if obj.kind == "anime" and obj.anilist_id in self.anime_by_anilist:
                del self.anime_by_anilist[obj.anilist_id]
            elif obj.kind in ("movie", "tv") and (obj.kind, obj.tmdb_id) in self.screen_by_tmdb:
                del self.screen_by_tmdb[(obj.kind, obj.tmdb_id)]

    async def execute(self, stmt: Any) -> InMemoryResult:
        compiled = stmt.compile()
        params = compiled.params

        # 1. Query by anilist_id
        anilist_key = next((k for k in params if "anilist_id" in k), None)
        if anilist_key:
            val = params[anilist_key]
            if isinstance(val, (list, tuple, set)):
                found = [m for m in self.media.values() if m.anilist_id in val]
                return InMemoryResult(found)
            m = self.anime_by_anilist.get(val)
            return InMemoryResult(m)

        # 2. Query by tmdb_id
        tmdb_key = next((k for k in params if "tmdb_id" in k), None)
        kind_key = next((k for k in params if "kind" in k), None)
        if tmdb_key:
            val = params[tmdb_key]
            kind_val = params.get(kind_key) if kind_key else None
            if kind_val:
                m = self.screen_by_tmdb.get((kind_val, val))
                return InMemoryResult(m)
            for m in self.media.values():
                if m.tmdb_id == val:
                    return InMemoryResult(m)
            return InMemoryResult(None)

        # 3. Query by imdb_id
        imdb_key = next((k for k in params if "imdb_id" in k), None)
        if imdb_key:
            val = params[imdb_key]
            found = [m for m in self.media.values() if m.imdb_id == val]
            return InMemoryResult(found)

        # 4. Query by mal_id
        mal_key = next((k for k in params if "mal_id" in k), None)
        if mal_key:
            val = params[mal_key]
            found = [m for m in self.media.values() if m.mal_id == val]
            return InMemoryResult(found)

        # 5. Query by id or id in
        id_key = next((k for k in params if "id" in k), None)
        if id_key:
            val = params[id_key]
            if isinstance(val, (list, tuple, set)):
                found = [m for m in self.media.values() if m.id in val]
                return InMemoryResult(found)
            m = self.media.get(val)
            return InMemoryResult(m)

        return InMemoryResult([])


@pytest.fixture
def catalog_session() -> InMemoryCatalogSession:
    """Fixture providing an isolated in-memory session for catalog tests."""
    return InMemoryCatalogSession()


# ===========================================================================
# 1. Pydantic Schema Validation Tests
# ===========================================================================


def test_anime_upsert_item_normalization() -> None:
    item = AnimeUpsertItem(
        anilist_id=1, title="Cowboy Bebop", release_year=1998, mal_id=1
    )
    assert item.anilist_id == 1
    assert item.title == "Cowboy Bebop"
    assert item.release_year == 1998
    assert item.mal_id == 1

    # Ignores extra fields
    item_extra = AnimeUpsertItem.model_validate(
        {"anilist_id": 2, "unknown_field": "ignore_me"}
    )
    assert item_extra.anilist_id == 2


def test_exceptions_hierarchy() -> None:
    assert issubclass(MediaNotFoundError, CatalogError)
    assert issubclass(InvalidMediaKindError, (CatalogError, ValueError))
    assert issubclass(MediaConstraintViolationError, (CatalogError, ValueError))


# ===========================================================================
# 3. get_or_create Service Function Tests
# ===========================================================================


@pytest.mark.asyncio
async def test_get_or_create_new_anime(
    catalog_session: InMemoryCatalogSession,
) -> None:
    media = await get_or_create(
        catalog_session,
        kind="anime",
        anilist_id=1,
        title="Cowboy Bebop",
        release_year=1998,
        mal_id=1,
    )
    assert media.id is not None
    assert media.kind == "anime"
    assert media.anilist_id == 1
    assert media.title == "Cowboy Bebop"
    assert media.release_year == 1998
    assert media.mal_id == 1
    assert catalog_session.committed is False  # Flushes, does not commit


@pytest.mark.asyncio
async def test_get_or_create_new_movie(
    catalog_session: InMemoryCatalogSession,
) -> None:
    media = await get_or_create(
        catalog_session,
        kind="movie",
        tmdb_id=550,
        title="Fight Club",
        release_year=1999,
        imdb_id="tt0137523",
    )
    assert media.id is not None
    assert media.kind == "movie"
    assert media.tmdb_id == 550
    assert media.anilist_id is None
    assert media.title == "Fight Club"
    assert media.imdb_id == "tt0137523"


@pytest.mark.asyncio
async def test_get_or_create_new_tv(
    catalog_session: InMemoryCatalogSession,
) -> None:
    media = await get_or_create(
        catalog_session,
        kind="tv",
        tmdb_id=1399,
        title="Game of Thrones",
        release_year=2011,
    )
    assert media.id is not None
    assert media.kind == "tv"
    assert media.tmdb_id == 1399
    assert media.anilist_id is None


@pytest.mark.asyncio
async def test_get_or_create_existing_anime_idempotent(
    catalog_session: InMemoryCatalogSession,
) -> None:
    media1 = await get_or_create(
        catalog_session, kind="anime", anilist_id=10, title="Monster"
    )
    media2 = await get_or_create(catalog_session, kind="anime", anilist_id=10)
    assert media1.id == media2.id
    assert len(catalog_session.media) == 1


@pytest.mark.asyncio
async def test_get_or_create_existing_movie_idempotent(
    catalog_session: InMemoryCatalogSession,
) -> None:
    media1 = await get_or_create(
        catalog_session, kind="movie", tmdb_id=11, title="Star Wars"
    )
    media2 = await get_or_create(catalog_session, kind="movie", tmdb_id=11)
    assert media1.id == media2.id
    assert len(catalog_session.media) == 1


@pytest.mark.asyncio
async def test_get_or_create_enrichment_title_and_year(
    catalog_session: InMemoryCatalogSession,
) -> None:
    # Initially created with only external ID
    media1 = await get_or_create(catalog_session, kind="anime", anilist_id=20)
    assert media1.title is None
    assert media1.release_year is None

    # Second call enriches missing metadata
    media2 = await get_or_create(
        catalog_session,
        kind="anime",
        anilist_id=20,
        title="Naruto",
        release_year=2002,
    )
    assert media2.id == media1.id
    assert media2.title == "Naruto"
    assert media2.release_year == 2002


@pytest.mark.asyncio
async def test_get_or_create_enrichment_imdb_and_mal(
    catalog_session: InMemoryCatalogSession,
) -> None:
    media = await get_or_create(catalog_session, kind="movie", tmdb_id=100)
    assert media.imdb_id is None

    enriched = await get_or_create(
        catalog_session, kind="movie", tmdb_id=100, imdb_id="tt0000100"
    )
    assert enriched.imdb_id == "tt0000100"


@pytest.mark.asyncio
async def test_get_or_create_enrichment_non_destructive(
    catalog_session: InMemoryCatalogSession,
) -> None:
    media = await get_or_create(
        catalog_session, kind="anime", anilist_id=30, title="Initial Title"
    )
    assert media.title == "Initial Title"

    # Subsequent call with None does not overwrite title
    same_media = await get_or_create(
        catalog_session, kind="anime", anilist_id=30, title=None
    )
    assert same_media.title == "Initial Title"


@pytest.mark.asyncio
async def test_get_or_create_resolution_by_secondary_mal_id(
    catalog_session: InMemoryCatalogSession,
) -> None:
    # Pre-seed anime with anilist_id and mal_id
    pre = await get_or_create(
        catalog_session, kind="anime", anilist_id=50, mal_id=500, title="Anime Pre"
    )

    # Query with mal_id only
    found = await get_or_create(catalog_session, kind="anime", mal_id=500)
    assert found.id == pre.id
    assert found.anilist_id == 50


@pytest.mark.asyncio
async def test_get_or_create_resolution_by_secondary_imdb_id(
    catalog_session: InMemoryCatalogSession,
) -> None:
    # Pre-seed movie with tmdb_id and imdb_id
    pre = await get_or_create(
        catalog_session,
        kind="movie",
        tmdb_id=60,
        imdb_id="tt0000060",
        title="Movie Pre",
    )

    # Query with imdb_id only
    found = await get_or_create(catalog_session, kind="movie", imdb_id="tt0000060")
    assert found.id == pre.id
    assert found.tmdb_id == 60


@pytest.mark.asyncio
async def test_get_or_create_ambiguous_mal_id_error(
    catalog_session: InMemoryCatalogSession,
) -> None:
    # Pre-seed two anime with the same mal_id (non-unique per DATA_MODEL.md §4)
    m1 = Media(id=uuid.uuid4(), kind="anime", anilist_id=71, mal_id=700, title="Part 1")
    m2 = Media(id=uuid.uuid4(), kind="anime", anilist_id=72, mal_id=700, title="Part 2")
    catalog_session.media[m1.id] = m1
    catalog_session.media[m2.id] = m2

    with pytest.raises(MediaConstraintViolationError, match="Ambiguous anime match"):
        await get_or_create(catalog_session, kind="anime", mal_id=700)


@pytest.mark.asyncio
async def test_get_or_create_invalid_kind_raises_error(
    catalog_session: InMemoryCatalogSession,
) -> None:
    with pytest.raises(InvalidMediaKindError, match="Invalid media kind"):
        await get_or_create(catalog_session, kind="comic", tmdb_id=1)


@pytest.mark.asyncio
async def test_get_or_create_anime_with_tmdb_id_raises_error(
    catalog_session: InMemoryCatalogSession,
) -> None:
    with pytest.raises(MediaConstraintViolationError, match="Anime media cannot have tmdb_id"):
        await get_or_create(catalog_session, kind="anime", anilist_id=1, tmdb_id=1)


@pytest.mark.asyncio
async def test_get_or_create_screen_with_anilist_id_raises_error(
    catalog_session: InMemoryCatalogSession,
) -> None:
    with pytest.raises(
        MediaConstraintViolationError, match="movie media cannot have anilist_id"
    ):
        await get_or_create(catalog_session, kind="movie", tmdb_id=1, anilist_id=1)


@pytest.mark.asyncio
async def test_get_or_create_anime_missing_ids_raises_error(
    catalog_session: InMemoryCatalogSession,
) -> None:
    with pytest.raises(
        MediaConstraintViolationError, match="requires at least anilist_id or mal_id"
    ):
        await get_or_create(catalog_session, kind="anime")


@pytest.mark.asyncio
async def test_get_or_create_movie_missing_ids_raises_error(
    catalog_session: InMemoryCatalogSession,
) -> None:
    with pytest.raises(
        MediaConstraintViolationError, match="requires at least tmdb_id or imdb_id"
    ):
        await get_or_create(catalog_session, kind="movie")


@pytest.mark.asyncio
async def test_get_or_create_creation_without_anilist_id_fails(
    catalog_session: InMemoryCatalogSession,
) -> None:
    # Non-existent mal_id cannot create row because anilist_id is required
    with pytest.raises(
        MediaConstraintViolationError,
        match="Cannot create new anime media without anilist_id",
    ):
        await get_or_create(catalog_session, kind="anime", mal_id=99999)


@pytest.mark.asyncio
async def test_get_or_create_creation_without_tmdb_id_fails(
    catalog_session: InMemoryCatalogSession,
) -> None:
    # Non-existent imdb_id cannot create row because tmdb_id is required
    with pytest.raises(
        MediaConstraintViolationError,
        match="Cannot create new movie media without tmdb_id",
    ):
        await get_or_create(catalog_session, kind="movie", imdb_id="tt9999999")


@pytest.mark.asyncio
async def test_get_or_create_race_condition_savepoint_recovery(
    catalog_session: InMemoryCatalogSession,
) -> None:
    # Simulate a concurrent insert race condition:
    # Another worker successfully commits anilist_id=88 just before our flush()
    winner_media = Media(
        id=uuid.uuid4(),
        kind="anime",
        anilist_id=88,
        title="Concurrent Winner",
    )
    catalog_session.simulate_race_condition = True
    catalog_session.preexisting_race_media = winner_media

    # get_or_create should catch IntegrityError in the savepoint, re-query, and return winner
    resolved = await get_or_create(
        catalog_session, kind="anime", anilist_id=88, title="Losing Insert"
    )
    assert resolved.id == winner_media.id
    assert resolved.title == "Concurrent Winner"


# ===========================================================================
# 4. bulk_upsert_anime Service Function Tests
# ===========================================================================


@pytest.mark.asyncio
async def test_bulk_upsert_anime_empty(catalog_session: InMemoryCatalogSession) -> None:
    result = await bulk_upsert_anime(catalog_session, [])
    assert result == {}


@pytest.mark.asyncio
async def test_bulk_upsert_anime_polymorphic_input(
    catalog_session: InMemoryCatalogSession,
) -> None:
    items = [
        101,  # Raw integer
        AnimeUpsertItem(anilist_id=102, title="From Pydantic", release_year=2021),
        {"anilist_id": 103, "title": "From Dict", "mal_id": 303},  # Dict
    ]
    mapping = await bulk_upsert_anime(catalog_session, items)
    assert len(mapping) == 3
    assert 101 in mapping
    assert 102 in mapping
    assert 103 in mapping
    assert all(isinstance(v, uuid.UUID) for v in mapping.values())


@pytest.mark.asyncio
async def test_bulk_upsert_anime_unsupported_type(
    catalog_session: InMemoryCatalogSession,
) -> None:
    with pytest.raises(TypeError, match="Unsupported item type"):
        await bulk_upsert_anime(catalog_session, ["invalid_str"])  # type: ignore[list-item]


@pytest.mark.asyncio
async def test_bulk_upsert_anime_in_memory_deduplication(
    catalog_session: InMemoryCatalogSession,
) -> None:
    # Input has duplicate anilist_id=200
    items = [
        {"anilist_id": 200, "title": "First Version"},
        {"anilist_id": 200, "release_year": 2024, "mal_id": 999},
        {"anilist_id": 201, "title": "Other Show"},
    ]
    mapping = await bulk_upsert_anime(catalog_session, items)
    assert len(mapping) == 2
    assert 200 in mapping
    assert 201 in mapping

    # Check merged attributes
    m200 = catalog_session.anime_by_anilist[200]
    assert m200.title == "First Version"
    assert m200.release_year == 2024
    assert m200.mal_id == 999


@pytest.mark.asyncio
async def test_bulk_upsert_anime_all_new_rows(
    catalog_session: InMemoryCatalogSession,
) -> None:
    items = [AnimeUpsertItem(anilist_id=i, title=f"Anime {i}") for i in range(1, 21)]
    mapping = await bulk_upsert_anime(catalog_session, items)
    assert len(mapping) == 20
    assert len(catalog_session.media) == 20
    for i in range(1, 21):
        assert catalog_session.anime_by_anilist[i].title == f"Anime {i}"


@pytest.mark.asyncio
async def test_bulk_upsert_anime_partial_existing(
    catalog_session: InMemoryCatalogSession,
) -> None:
    # Seed 5 items
    initial_items = [
        AnimeUpsertItem(anilist_id=i, title=f"Anime {i}") for i in range(1, 6)
    ]
    await bulk_upsert_anime(catalog_session, initial_items)

    # Next batch has 3 existing and 3 new
    next_batch = [AnimeUpsertItem(anilist_id=i, title=f"Anime {i}") for i in range(4, 9)]
    mapping = await bulk_upsert_anime(catalog_session, next_batch)

    assert len(mapping) == 5
    assert len(catalog_session.media) == 8  # 5 + 3 new


@pytest.mark.asyncio
async def test_bulk_upsert_anime_updates_title_on_change(
    catalog_session: InMemoryCatalogSession,
) -> None:
    # Initial insert
    await bulk_upsert_anime(
        catalog_session, [AnimeUpsertItem(anilist_id=301, title="Old Title")]
    )
    m = catalog_session.anime_by_anilist[301]
    assert m.title == "Old Title"

    # Update title
    await bulk_upsert_anime(
        catalog_session, [AnimeUpsertItem(anilist_id=301, title="New Title")]
    )
    assert m.title == "New Title"


@pytest.mark.asyncio
async def test_bulk_upsert_anime_idempotent_on_noop(
    catalog_session: InMemoryCatalogSession,
) -> None:
    first = await bulk_upsert_anime(
        catalog_session, [AnimeUpsertItem(anilist_id=302, title="Same Title")]
    )
    m = catalog_session.anime_by_anilist[302]

    # Re-upsert with same title and None other fields
    second = await bulk_upsert_anime(
        catalog_session, [AnimeUpsertItem(anilist_id=302, title="Same Title")]
    )
    assert second[302] == first[302]
    assert m.title == "Same Title"


@pytest.mark.asyncio
async def test_bulk_upsert_anime_chunking(
    catalog_session: InMemoryCatalogSession,
) -> None:
    # Test batch chunking with chunk_size=5
    items = [AnimeUpsertItem(anilist_id=i, title=f"Show {i}") for i in range(1, 16)]
    mapping = await bulk_upsert_anime(catalog_session, items, chunk_size=5)
    assert len(mapping) == 15
    assert len(catalog_session.media) == 15


# ===========================================================================
# 5. Auxiliary CRUD Service Functions Tests
# ===========================================================================


@pytest.mark.asyncio
async def test_get_media_by_id_found_and_not_found(
    catalog_session: InMemoryCatalogSession,
) -> None:
    created = await get_or_create(
        catalog_session, kind="anime", anilist_id=401, title="Solo Leveling"
    )
    found = await get_media_by_id(catalog_session, created.id)
    assert found is not None
    assert found.id == created.id

    missing = await get_media_by_id(catalog_session, uuid.uuid4())
    assert missing is None


@pytest.mark.asyncio
async def test_get_media_by_ids_batch(
    catalog_session: InMemoryCatalogSession,
) -> None:
    m1 = await get_or_create(catalog_session, kind="anime", anilist_id=402)
    m2 = await get_or_create(catalog_session, kind="anime", anilist_id=403)

    results = await get_media_by_ids(catalog_session, [m1.id, m2.id, uuid.uuid4()])
    assert len(results) == 2
    ids = {r.id for r in results}
    assert m1.id in ids
    assert m2.id in ids

    assert await get_media_by_ids(catalog_session, []) == []


@pytest.mark.asyncio
async def test_get_media_by_external_id(
    catalog_session: InMemoryCatalogSession,
) -> None:
    anime = await get_or_create(
        catalog_session, kind="anime", anilist_id=404, mal_id=4404
    )
    movie = await get_or_create(
        catalog_session, kind="movie", tmdb_id=505, imdb_id="tt0000505"
    )

    assert (
        await get_media_by_external_id(catalog_session, kind="anime", anilist_id=404)
    ) == anime
    assert (
        await get_media_by_external_id(catalog_session, kind="anime", mal_id=4404)
    ) == anime
    assert (
        await get_media_by_external_id(catalog_session, kind="movie", tmdb_id=505)
    ) == movie
    assert (
        await get_media_by_external_id(catalog_session, kind="movie", imdb_id="tt0000505")
    ) == movie
    assert (
        await get_media_by_external_id(catalog_session, kind="anime", anilist_id=999999)
    ) is None


# ===========================================================================
# 6. Database Model Metadata Constraint Checks
# ===========================================================================


def test_media_db_check_constraints_present() -> None:
    constraint_names = {c.name for c in Media.__table__.constraints}
    assert "ck_media_kind_values" in constraint_names
    assert "ck_media_anime_anilist" in constraint_names
    assert "ck_media_screen_tmdb" in constraint_names


def test_media_db_unique_constraints_present() -> None:
    constraint_names = {c.name for c in Media.__table__.constraints}
    assert "uq_media_kind_tmdb_id" in constraint_names
    assert "uq_media_anilist_id" in constraint_names


# ===========================================================================
# 7. Architectural Boundary and Facade Re-export Compliance
# ===========================================================================


def test_catalog_import_boundaries_ast() -> None:
    """Verify via AST that catalog modules only import standard lib, sqlalchemy, and app.core."""
    catalog_dir = Path(__file__).resolve().parent.parent.parent / "app" / "catalog"
    forbidden_prefixes = (
        "app.users",
        "app.ingestion",
        "app.screen",
        "app.anime",
        "app.tracking",
        "app.imports",
        "app.calendar",
        "app.stats",
        "app.admin",
        "app.main",
        "app.worker",
    )

    for py_file in catalog_dir.glob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith(forbidden_prefixes), (
                        f"Forbidden import '{alias.name}' in {py_file}"
                    )
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith(forbidden_prefixes), (
                    f"Forbidden import from '{node.module}' in {py_file}"
                )


def test_catalog_service_facade_reexports() -> None:
    """Verify that catalog.service re-exports all required models and schemas for consumers."""
    import app.catalog.service as svc

    assert hasattr(svc, "Media")
    assert hasattr(svc, "AnimeUpsertItem")
    assert hasattr(svc, "MediaKind")
    assert hasattr(svc, "CatalogError")
    assert hasattr(svc, "get_or_create")
    assert hasattr(svc, "bulk_upsert_anime")


# ===========================================================================
# 8. Adversarial Stress & Invariance Tests
# ===========================================================================

class AdversarialCatalogSession:
    """Enhanced session double supporting multi-model collisions and savepoint validation."""

    def __init__(self) -> None:
        self.media: dict[uuid.UUID, Media] = {}
        self.anime_by_anilist: dict[int, Media] = {}
        self.screen_by_tmdb: dict[tuple[str, int], Media] = {}
        self._pending_add: list[Any] = []
        self.simulate_race_condition: bool = False
        self.preexisting_race_media: Media | None = None
        self.committed: bool = False
        self.rolled_back: bool = False
        self.savepoint_entered = False
        self.savepoint_rolled_back = False

    def add(self, obj: Any) -> None:
        self._pending_add.append(obj)

    def begin_nested(self) -> Any:
        session = self
        session.savepoint_entered = True

        class _Savepoint:
            async def __aenter__(self_sp: Any) -> Any:
                return self_sp

            async def __aexit__(
                self_sp: Any, exc_type: Any, exc_val: Any, exc_tb: Any
            ) -> bool:
                if exc_type is not None:
                    session.savepoint_rolled_back = True
                    session._pending_add.clear()
                return False

        return _Savepoint()

    async def flush(self) -> None:
        if self.simulate_race_condition:
            self.simulate_race_condition = False
            if self.preexisting_race_media is not None:
                winner = self.preexisting_race_media
                if winner.id is None:
                    winner.id = uuid.uuid4()
                self.media[winner.id] = winner
                if winner.kind == "anime" and winner.anilist_id is not None:
                    self.anime_by_anilist[winner.anilist_id] = winner
                    constraint = "uq_media_anilist_id"
                elif winner.kind in ("movie", "tv") and winner.tmdb_id is not None:
                    self.screen_by_tmdb[(winner.kind, winner.tmdb_id)] = winner
                    constraint = "uq_media_kind_tmdb_id"
                else:
                    constraint = "uq_media_general"
            else:
                constraint = "uq_media_general"

            self._pending_add.clear()
            raise IntegrityError(
                f"duplicate key value violates unique constraint {constraint}",
                {},
                None,
            )

        items = list(self._pending_add)
        self._pending_add.clear()
        for obj in items:
            if isinstance(obj, Media):
                if obj.id is None:
                    obj.id = uuid.uuid4()
                if obj.kind == "anime" and obj.anilist_id is not None:
                    if (
                        obj.anilist_id in self.anime_by_anilist
                        and self.anime_by_anilist[obj.anilist_id] is not obj
                    ):
                        raise IntegrityError(
                            "duplicate key value violates unique constraint uq_media_anilist_id",
                            {},
                            None,
                        )
                    self.anime_by_anilist[obj.anilist_id] = obj
                elif obj.kind in ("movie", "tv") and obj.tmdb_id is not None:
                    key = (obj.kind, obj.tmdb_id)
                    if key in self.screen_by_tmdb and self.screen_by_tmdb[key] is not obj:
                        raise IntegrityError(
                            "duplicate key value violates unique constraint uq_media_kind_tmdb_id",
                            {},
                            None,
                        )
                    self.screen_by_tmdb[key] = obj
                self.media[obj.id] = obj

    async def commit(self) -> None:
        await self.flush()
        self.committed = True

    async def rollback(self) -> None:
        self._pending_add.clear()
        self.rolled_back = True

    async def execute(self, stmt: Any) -> InMemoryResult:
        compiled = stmt.compile()
        params = compiled.params

        anilist_key = next((k for k in params if "anilist_id" in k), None)
        if anilist_key:
            val = params[anilist_key]
            if isinstance(val, (list, tuple, set)):
                found = [m for m in self.media.values() if m.anilist_id in val]
                return InMemoryResult(found)
            m = self.anime_by_anilist.get(val)
            return InMemoryResult(m)

        tmdb_key = next((k for k in params if "tmdb_id" in k), None)
        kind_key = next((k for k in params if "kind" in k), None)
        if tmdb_key:
            val = params[tmdb_key]
            kind_val = params.get(kind_key) if kind_key else None
            if kind_val:
                m = self.screen_by_tmdb.get((kind_val, val))
                return InMemoryResult(m)
            for m in self.media.values():
                if m.tmdb_id == val:
                    return InMemoryResult(m)
            return InMemoryResult(None)

        imdb_key = next((k for k in params if "imdb_id" in k), None)
        if imdb_key:
            val = params[imdb_key]
            found = [m for m in self.media.values() if m.imdb_id == val]
            return InMemoryResult(found)

        mal_key = next((k for k in params if "mal_id" in k), None)
        if mal_key:
            val = params[mal_key]
            found = [m for m in self.media.values() if m.mal_id == val]
            return InMemoryResult(found)

        id_key = next((k for k in params if "id" in k), None)
        if id_key:
            val = params[id_key]
            if isinstance(val, (list, tuple, set)):
                found = [m for m in self.media.values() if m.id in val]
                return InMemoryResult(found)
            m = self.media.get(val)
            return InMemoryResult(m)

        return InMemoryResult([])


@pytest.fixture
def adv_session() -> AdversarialCatalogSession:
    """Fixture providing an adversarial catalog session double."""
    return AdversarialCatalogSession()


# ===========================================================================
# Challenge 1: Invalid Media Kinds & Provider Combinations
# ===========================================================================


class TestChallenge1InvalidKindsAndCombinations:
    """Adversarial stress-testing of kind validation and provider exclusivity."""

    @pytest.mark.parametrize(
        "unrecognized_kind",
        ["podcast", "book", "", "   ", "manga", "novel", "cartoon"],
    )
    @pytest.mark.asyncio
    async def test_get_or_create_rejects_unrecognized_kinds(
        self, adv_session: AdversarialCatalogSession, unrecognized_kind: str
    ) -> None:
        """get_or_create raises InvalidMediaKindError on unknown kinds."""
        with pytest.raises(InvalidMediaKindError, match="Invalid media kind"):
            await get_or_create(adv_session, kind=unrecognized_kind, tmdb_id=100)

    @pytest.mark.parametrize("cased_kind", ["Anime", "ANIME", "  anime  ", "MOVIE", "Movie", "TV"])
    @pytest.mark.asyncio
    async def test_get_or_create_normalizes_cased_kinds(
        self, adv_session: AdversarialCatalogSession, cased_kind: str
    ) -> None:
        """get_or_create normalizes casing and whitespace for robust ingestion."""
        norm = cased_kind.strip().lower()
        if norm == "anime":
            media = await get_or_create(adv_session, kind=cased_kind, anilist_id=9901)
        else:
            media = await get_or_create(adv_session, kind=cased_kind, tmdb_id=9902)

        assert media.kind == norm
        assert media.kind in ("movie", "tv", "anime")

    @pytest.mark.asyncio
    async def test_mutual_exclusivity_anime_with_tmdb_id_rejected(
        self, adv_session: AdversarialCatalogSession
    ) -> None:
        """Anime cannot have tmdb_id (violates ck_media_anime_anilist)."""
        with pytest.raises(MediaConstraintViolationError, match="cannot have tmdb_id"):
            await get_or_create(adv_session, kind="anime", anilist_id=1234, tmdb_id=5678)

    @pytest.mark.parametrize("screen_kind", ["movie", "tv"])
    @pytest.mark.asyncio
    async def test_mutual_exclusivity_screen_with_anilist_id_rejected(
        self, adv_session: AdversarialCatalogSession, screen_kind: str
    ) -> None:
        """Movie/TV cannot have anilist_id (violates ck_media_screen_tmdb)."""
        with pytest.raises(MediaConstraintViolationError, match="cannot have anilist_id"):
            await get_or_create(adv_session, kind=screen_kind, tmdb_id=5678, anilist_id=1234)

    @pytest.mark.asyncio
    async def test_anime_without_anilist_or_mal_rejected(
        self, adv_session: AdversarialCatalogSession
    ) -> None:
        """Anime without anilist_id or mal_id cannot be looked up."""
        with pytest.raises(
            MediaConstraintViolationError, match="requires at least anilist_id or mal_id"
        ):
            await get_or_create(adv_session, kind="anime")

    @pytest.mark.parametrize("screen_kind", ["movie", "tv"])
    @pytest.mark.asyncio
    async def test_screen_without_tmdb_or_imdb_rejected(
        self, adv_session: AdversarialCatalogSession, screen_kind: str
    ) -> None:
        """Movie/TV without tmdb_id or imdb_id cannot be looked up."""
        with pytest.raises(
            MediaConstraintViolationError, match="requires at least tmdb_id or imdb_id"
        ):
            await get_or_create(adv_session, kind=screen_kind)

    @pytest.mark.asyncio
    async def test_anime_creation_without_anilist_id_fails(
        self, adv_session: AdversarialCatalogSession
    ) -> None:
        """Cannot provision new anime row with mal_id only if anilist_id is absent."""
        with pytest.raises(
            MediaConstraintViolationError, match="Cannot create new anime media without anilist_id"
        ):
            await get_or_create(adv_session, kind="anime", mal_id=404404)

    @pytest.mark.parametrize("screen_kind", ["movie", "tv"])
    @pytest.mark.asyncio
    async def test_screen_creation_without_tmdb_id_fails(
        self, adv_session: AdversarialCatalogSession, screen_kind: str
    ) -> None:
        """Cannot provision new movie/tv row with imdb_id only if tmdb_id is absent."""
        err_pattern = f"Cannot create new {screen_kind} media without tmdb_id"
        with pytest.raises(MediaConstraintViolationError, match=err_pattern):
            await get_or_create(adv_session, kind=screen_kind, imdb_id="tt4044040")


# ===========================================================================
# Challenge 2: Resolution Precedence & Non-Destructive Enrichment Invariants
# ===========================================================================


class TestChallenge2ResolutionPrecedenceAndEnrichment:
    """Stress-testing primary natural key precedence and non-destructive enrichment."""

    @pytest.mark.asyncio
    async def test_anime_primary_natural_key_takes_precedence_over_secondary_key(
        self, adv_session: AdversarialCatalogSession
    ) -> None:
        """When anilist_id and mal_id both provided, anilist_id must resolve primary entity."""
        # Row A: anilist_id=10, mal_id=100
        anime_a = await get_or_create(
            adv_session, kind="anime", anilist_id=10, mal_id=100, title="Series A"
        )
        # Row B: anilist_id=20, mal_id=200
        await get_or_create(
            adv_session, kind="anime", anilist_id=20, mal_id=200, title="Series B"
        )

        # Call with anilist_id=10, but conflicting mal_id=200
        resolved = await get_or_create(
            adv_session, kind="anime", anilist_id=10, mal_id=200
        )
        # Must resolve to Row A, not Row B
        assert resolved.id == anime_a.id
        assert resolved.anilist_id == 10
        assert resolved.title == "Series A"

    @pytest.mark.asyncio
    async def test_screen_primary_natural_key_takes_precedence_over_secondary_key(
        self, adv_session: AdversarialCatalogSession
    ) -> None:
        """When tmdb_id and imdb_id both provided, tmdb_id must resolve primary entity."""
        movie_a = await get_or_create(
            adv_session, kind="movie", tmdb_id=500, imdb_id="tt0000500", title="Film A"
        )
        await get_or_create(
            adv_session, kind="movie", tmdb_id=600, imdb_id="tt0000600", title="Film B"
        )

        # Call with tmdb_id=500, but imdb_id of movie B
        resolved = await get_or_create(
            adv_session, kind="movie", tmdb_id=500, imdb_id="tt0000600"
        )
        assert resolved.id == movie_a.id
        assert resolved.tmdb_id == 500
        assert resolved.title == "Film A"

    @pytest.mark.asyncio
    async def test_non_destructive_enrichment_never_overwrites_existing_attributes(
        self, adv_session: AdversarialCatalogSession
    ) -> None:
        """Existing attributes (title, release_year) are NEVER overwritten by new values or None."""
        orig = await get_or_create(
            adv_session,
            kind="anime",
            anilist_id=3001,
            title="Canonical Anime Title",
            release_year=2015,
            mal_id=None,
        )

        # Attempt to overwrite with differing title and year, while providing missing mal_id
        enriched = await get_or_create(
            adv_session,
            kind="anime",
            anilist_id=3001,
            title="Malicious Overwrite Title",
            release_year=1900,
            mal_id=8888,
        )

        assert enriched.id == orig.id
        assert enriched.title == "Canonical Anime Title"  # Preserved!
        assert enriched.release_year == 2015  # Preserved!
        assert enriched.mal_id == 8888  # Enriched!

        # Attempt to pass None values - must not overwrite existing
        enriched_none = await get_or_create(
            adv_session,
            kind="anime",
            anilist_id=3001,
            title=None,
            release_year=None,
            mal_id=None,
        )
        assert enriched_none.title == "Canonical Anime Title"
        assert enriched_none.release_year == 2015
        assert enriched_none.mal_id == 8888

    @pytest.mark.asyncio
    async def test_identity_immutability_on_noop_lookups(
        self, adv_session: AdversarialCatalogSession
    ) -> None:
        """Repeated lookups return the exact same Media identity without duplicating rows."""
        media = await get_or_create(
            adv_session,
            kind="movie",
            tmdb_id=7777,
            title="Unchanged Movie",
            release_year=2020,
            imdb_id="tt7777777",
        )

        # Perform 5 consecutive no-op lookups
        for _ in range(5):
            curr = await get_or_create(
                adv_session,
                kind="movie",
                tmdb_id=7777,
                title="Unchanged Movie",
                release_year=2020,
                imdb_id="tt7777777",
            )
            assert curr.id == media.id

    @pytest.mark.asyncio
    async def test_movie_imdb_enrichment_preserves_identity(
        self, adv_session: AdversarialCatalogSession
    ) -> None:
        """Enriching imdb_id on existing movie populates imdb_id idempotently."""
        m = await get_or_create(adv_session, kind="movie", tmdb_id=1212)
        assert m.imdb_id is None
        orig_id = m.id

        # Enrich imdb_id
        m = await get_or_create(adv_session, kind="movie", tmdb_id=1212, imdb_id="tt1212121")
        assert m.id == orig_id
        assert m.imdb_id == "tt1212121"

        # Repeat same call - no change
        m = await get_or_create(adv_session, kind="movie", tmdb_id=1212, imdb_id="tt1212121")
        assert m.id == orig_id
        assert m.imdb_id == "tt1212121"


# ===========================================================================
# Challenge 3: Ambiguous Secondary Keys (mal_id Collision)
# ===========================================================================


class TestChallenge3AmbiguousSecondaryKeys:
    """Stress-testing ambiguous mal_id handling per DATA_MODEL.md §4."""

    @pytest.mark.asyncio
    async def test_ambiguous_mal_id_alone_raises_constraint_violation(
        self, adv_session: AdversarialCatalogSession
    ) -> None:
        """When multiple anime share one mal_id, resolving by mal_id alone raises error."""
        # Pre-seed 3 anime records with identical mal_id=4567
        m1 = Media(id=uuid.uuid4(), kind="anime", anilist_id=101, mal_id=4567, title="Split Part 1")
        m2 = Media(id=uuid.uuid4(), kind="anime", anilist_id=102, mal_id=4567, title="Split Part 2")
        m3 = Media(id=uuid.uuid4(), kind="anime", anilist_id=103, mal_id=4567, title="Split Part 3")

        adv_session.media[m1.id] = m1
        adv_session.media[m2.id] = m2
        adv_session.media[m3.id] = m3
        adv_session.anime_by_anilist[101] = m1
        adv_session.anime_by_anilist[102] = m2
        adv_session.anime_by_anilist[103] = m3

        with pytest.raises(MediaConstraintViolationError, match="Ambiguous anime match"):
            await get_or_create(adv_session, kind="anime", mal_id=4567)

    @pytest.mark.asyncio
    async def test_unambiguous_anilist_id_resolves_despite_shared_mal_id(
        self, adv_session: AdversarialCatalogSession
    ) -> None:
        """Supplying primary anilist_id avoids ambiguity even if mal_id is shared."""
        m1 = Media(id=uuid.uuid4(), kind="anime", anilist_id=201, mal_id=9876, title="Entry A")
        m2 = Media(id=uuid.uuid4(), kind="anime", anilist_id=202, mal_id=9876, title="Entry B")
        adv_session.media[m1.id] = m1
        adv_session.media[m2.id] = m2
        adv_session.anime_by_anilist[201] = m1
        adv_session.anime_by_anilist[202] = m2

        # Specify both anilist_id=202 and shared mal_id=9876
        resolved = await get_or_create(adv_session, kind="anime", anilist_id=202, mal_id=9876)
        assert resolved.id == m2.id
        assert resolved.anilist_id == 202
        assert resolved.title == "Entry B"


# ===========================================================================
# Challenge 4: Savepoint Race Condition Recovery
# ===========================================================================


class TestChallenge4SavepointRaceRecovery:
    """Stress-testing savepoint rollback and winning row recovery under concurrency."""

    @pytest.mark.asyncio
    async def test_anime_race_collision_recovers_winner_and_preserves_session(
        self, adv_session: AdversarialCatalogSession
    ) -> None:
        """Simulate concurrent insert of anime: savepoint rolls back, winner returned."""
        winner = Media(
            id=uuid.uuid4(),
            kind="anime",
            anilist_id=5555,
            title="Winning Concurrent Process",
        )
        adv_session.simulate_race_condition = True
        adv_session.preexisting_race_media = winner

        resolved = await get_or_create(
            adv_session, kind="anime", anilist_id=5555, title="Losing Insert Attempt"
        )

        assert resolved.id == winner.id
        assert resolved.title == "Winning Concurrent Process"
        assert adv_session.savepoint_entered is True
        assert adv_session.savepoint_rolled_back is True

        # Verify outer session can continue cleanly
        next_media = await get_or_create(adv_session, kind="anime", anilist_id=7777, title="Next")
        assert next_media.anilist_id == 7777

    @pytest.mark.asyncio
    async def test_movie_race_collision_recovers_winner_and_preserves_session(
        self, adv_session: AdversarialCatalogSession
    ) -> None:
        """Simulate concurrent insert of movie: savepoint rolls back, winner returned."""
        winner = Media(
            id=uuid.uuid4(),
            kind="movie",
            tmdb_id=8888,
            title="Winning Movie Concurrent",
        )
        adv_session.simulate_race_condition = True
        adv_session.preexisting_race_media = winner

        resolved = await get_or_create(
            adv_session, kind="movie", tmdb_id=8888, title="Losing Movie Insert"
        )

        assert resolved.id == winner.id
        assert resolved.title == "Winning Movie Concurrent"
        assert adv_session.savepoint_entered is True
        assert adv_session.savepoint_rolled_back is True

        # Verify outer session can execute subsequent queries/inserts cleanly
        subsequent = await get_or_create(adv_session, kind="movie", tmdb_id=9999, title="Followup")
        assert subsequent.tmdb_id == 9999


# ===========================================================================
# Challenge 5: Bulk Anime Upsert Stress & Deduplication
# ===========================================================================


class TestChallenge5BulkUpsertAnimeStress:
    """Stress-testing bulk_upsert_anime under polymorphism, deduplication, and volume."""

    @pytest.mark.asyncio
    async def test_bulk_upsert_deduplication_merges_sparse_fields(
        self, adv_session: AdversarialCatalogSession
    ) -> None:
        """Multiple items with identical anilist_id in same payload merge attributes."""
        items = [
            {"anilist_id": 500, "title": "Sparse Title"},
            {"anilist_id": 500, "release_year": 2022},
            {"anilist_id": 500, "mal_id": 55500},
            {"anilist_id": 501, "title": "Other Entry"},
        ]

        mapping = await bulk_upsert_anime(adv_session, items)
        assert len(mapping) == 2
        assert 500 in mapping
        assert 501 in mapping

        row = adv_session.anime_by_anilist[500]
        assert row.title == "Sparse Title"
        assert row.release_year == 2022
        assert row.mal_id == 55500

    @pytest.mark.asyncio
    async def test_bulk_upsert_large_volume_chunking_stress(
        self, adv_session: AdversarialCatalogSession
    ) -> None:
        """Upserting 2,500 items chunks properly and provisions 2,500 unique rows."""
        items = [
            AnimeUpsertItem(anilist_id=i, title=f"Stress Anime {i}", release_year=2000 + (i % 25))
            for i in range(1, 2501)
        ]

        mapping = await bulk_upsert_anime(adv_session, items, chunk_size=1000)
        assert len(mapping) == 2500
        assert len(adv_session.media) == 2500
        assert all(isinstance(uid, uuid.UUID) for uid in mapping.values())

    @pytest.mark.asyncio
    async def test_bulk_upsert_idempotency_and_update_invariants(
        self, adv_session: AdversarialCatalogSession
    ) -> None:
        """bulk_upsert_anime preserves media_id across no-op and title updates."""
        # Initial insert
        items = [AnimeUpsertItem(anilist_id=601, title="Initial", release_year=2010, mal_id=6001)]
        mapping1 = await bulk_upsert_anime(adv_session, items)
        m = adv_session.anime_by_anilist[601]
        assert m.title == "Initial"

        # No-op re-upsert
        mapping2 = await bulk_upsert_anime(adv_session, items)
        assert mapping2[601] == mapping1[601]
        assert m.title == "Initial"

        # Update title
        updated_items = [
            AnimeUpsertItem(anilist_id=601, title="Updated Title", release_year=2010, mal_id=6001)
        ]
        mapping3 = await bulk_upsert_anime(adv_session, updated_items)
        assert mapping3[601] == mapping1[601]
        assert m.title == "Updated Title"


# ===========================================================================
# Challenge 6: Model Metadata and Database Constraints Parity
# ===========================================================================


class TestChallenge6DatabaseConstraintsAndMetadataParity:
    """Verifies declarative SQLAlchemy model constraints conform exactly to DATA_MODEL.md §2."""

    def test_media_table_check_constraints(self) -> None:
        """Verify check constraints match database specification."""
        constraints = {c.name: c for c in Media.__table__.constraints}

        # ck_media_kind_values
        assert "ck_media_kind_values" in constraints
        ck_kind = constraints["ck_media_kind_values"]
        assert "kind IN ('movie', 'tv', 'anime')" in str(ck_kind.sqltext)

        # ck_media_anime_anilist
        assert "ck_media_anime_anilist" in constraints
        ck_anime = constraints["ck_media_anime_anilist"]
        assert "(kind = 'anime') = (anilist_id IS NOT NULL)" in str(ck_anime.sqltext)

        # ck_media_screen_tmdb
        assert "ck_media_screen_tmdb" in constraints
        ck_screen = constraints["ck_media_screen_tmdb"]
        assert "(kind <> 'anime') = (tmdb_id IS NOT NULL)" in str(ck_screen.sqltext)

    def test_media_table_unique_constraints(self) -> None:
        """Verify unique constraints uq_media_kind_tmdb_id and uq_media_anilist_id."""
        constraints = {c.name: c for c in Media.__table__.constraints}

        assert "uq_media_kind_tmdb_id" in constraints
        uq_screen = constraints["uq_media_kind_tmdb_id"]
        col_names = [col.name for col in uq_screen.columns]  # type: ignore[attr-defined]
        assert "kind" in col_names
        assert "tmdb_id" in col_names

        assert "uq_media_anilist_id" in constraints
        uq_anime = constraints["uq_media_anilist_id"]
        anime_cols = [col.name for col in uq_anime.columns]  # type: ignore[attr-defined]
        assert "anilist_id" in anime_cols

    def test_media_table_partial_indexes(self) -> None:
        """Verify partial indexes on secondary external keys imdb_id and mal_id."""
        indexes = {idx.name: idx for idx in Media.__table__.indexes}

        assert "ix_media_imdb_id" in indexes
        ix_imdb = indexes["ix_media_imdb_id"]
        assert "imdb_id IS NOT NULL" in str(ix_imdb.dialect_options["postgresql"]["where"])

        assert "ix_media_mal_id" in indexes
        ix_mal = indexes["ix_media_mal_id"]
        assert "mal_id IS NOT NULL" in str(ix_mal.dialect_options["postgresql"]["where"])
