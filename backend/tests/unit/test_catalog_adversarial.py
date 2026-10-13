"""Adversarial empirical challenge test suite for Milestone M0.3 (Media Catalog Core).

Empirically challenges:
1. Invalid Media Kinds & Provider Combinations (F-CAT-01, F-CAT-02):
   - Schema validation strictness vs get_or_create input normalization
   - Rejection of invalid kinds ('podcast', 'book', '', whitespace)
   - Provider ID mutual exclusivity: anime forbids tmdb_id; movie/tv forbids anilist_id
   - Lookup and creation failure on missing required provider IDs
2. Resolution Precedence & Non-Destructive Enrichment Invariants (F-CAT-02):
   - Primary natural key precedence over secondary external IDs
   - Existing values are NEVER overwritten by None or differing values
   - Conditional data_version bump only when fields are genuinely enriched
3. Ambiguous Secondary Keys (F-CAT-02, DATA_MODEL.md §4):
   - Resolving by shared mal_id raises MediaConstraintViolationError
   - Unambiguous primary anilist_id resolves cleanly despite shared mal_id
4. Savepoint Race Condition Recovery (F-CAT-02):
   - Concurrent insertion collision triggers IntegrityError
   - Nested savepoint rollback preserves outer session validity
   - Winning entity correctly returned for both anime and movie
5. Bulk Anime Upsert Stress & Deduplication (F-CAT-03):
   - Polymorphic payload normalization, deduplication, chunking
   - Idempotency and conditional data_version bumping
6. Model Constraints & Schema Metadata Parity (F-CAT-01):
   - Verification of CheckConstraints, UniqueConstraints, and partial indexes
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError

from app.catalog.exceptions import (
    InvalidMediaKindError,
    MediaConstraintViolationError,
)
from app.catalog.models import Media
from app.catalog.schemas import (
    AnimeUpsertItem,
    MediaCreate,
)
from app.catalog.service import (
    bulk_upsert_anime,
    get_or_create,
)

# ===========================================================================
# Adversarial Test Double Session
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
        "invalid_kind",
        [
            "podcast",
            "book",
            "",
            "   ",
            "\t\n",
            "comic",
            "manga",
            "light_novel",
            "game",
            "documentary",
            "series",
        ],
    )
    def test_schema_rejects_invalid_kinds(self, invalid_kind: str) -> None:
        """MediaCreate schema strictly rejects unsupported kind values."""
        with pytest.raises(ValidationError):
            MediaCreate(kind=invalid_kind, tmdb_id=1)  # type: ignore[arg-type]

    @pytest.mark.parametrize("cased_kind", ["Anime", "ANIME", "MOVIE", "Movie", "TV", "Tv"])
    def test_schema_rejects_uppercase_and_titlecase_kinds(self, cased_kind: str) -> None:
        """MediaCreate schema requires exact lowercase Literal['movie', 'tv', 'anime']."""
        aid = 1 if "anime" in cased_kind.lower() else None
        tid = 1 if "anime" not in cased_kind.lower() else None
        with pytest.raises(ValidationError):
            MediaCreate(kind=cased_kind, anilist_id=aid, tmdb_id=tid)  # type: ignore[arg-type]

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

        # Also verify schema layer rejection
        with pytest.raises(ValidationError, match="forbids tmdb_id"):
            MediaCreate(kind="anime", anilist_id=1234, tmdb_id=5678)

    @pytest.mark.parametrize("screen_kind", ["movie", "tv"])
    @pytest.mark.asyncio
    async def test_mutual_exclusivity_screen_with_anilist_id_rejected(
        self, adv_session: AdversarialCatalogSession, screen_kind: str
    ) -> None:
        """Movie/TV cannot have anilist_id (violates ck_media_screen_tmdb)."""
        with pytest.raises(MediaConstraintViolationError, match="cannot have anilist_id"):
            await get_or_create(adv_session, kind=screen_kind, tmdb_id=5678, anilist_id=1234)

        with pytest.raises(ValidationError, match="forbids anilist_id"):
            MediaCreate(kind=screen_kind, tmdb_id=5678, anilist_id=1234)  # type: ignore[arg-type]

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
        assert orig.data_version == 1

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
        assert enriched.data_version == 2  # Bumped because mal_id was enriched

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
        assert enriched_none.data_version == 2  # Unchanged!

    @pytest.mark.asyncio
    async def test_data_version_immutability_on_noop_lookups(
        self, adv_session: AdversarialCatalogSession
    ) -> None:
        """data_version is NOT bumped when no attributes change."""
        media = await get_or_create(
            adv_session,
            kind="movie",
            tmdb_id=7777,
            title="Unchanged Movie",
            release_year=2020,
            imdb_id="tt7777777",
        )
        assert media.data_version == 1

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
            assert curr.data_version == 1

    @pytest.mark.asyncio
    async def test_movie_imdb_enrichment_bumps_version_once(
        self, adv_session: AdversarialCatalogSession
    ) -> None:
        """Enriching imdb_id on existing movie increments data_version exactly once."""
        m = await get_or_create(adv_session, kind="movie", tmdb_id=1212)
        assert m.imdb_id is None
        assert m.data_version == 1

        # Enrich imdb_id
        m = await get_or_create(adv_session, kind="movie", tmdb_id=1212, imdb_id="tt1212121")
        assert m.imdb_id == "tt1212121"
        assert m.data_version == 2

        # Repeat same call - no change
        m = await get_or_create(adv_session, kind="movie", tmdb_id=1212, imdb_id="tt1212121")
        assert m.data_version == 2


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
            data_version=1,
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
            data_version=1,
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
    async def test_bulk_upsert_data_version_bumping_invariants(
        self, adv_session: AdversarialCatalogSession
    ) -> None:
        """data_version bumps when attributes change and remains untouched on no-op."""
        # Initial insert
        items = [AnimeUpsertItem(anilist_id=601, title="Initial", release_year=2010, mal_id=6001)]
        mapping1 = await bulk_upsert_anime(adv_session, items)
        m = adv_session.anime_by_anilist[601]
        assert m.data_version == 1

        # No-op re-upsert
        mapping2 = await bulk_upsert_anime(adv_session, items)
        assert mapping2[601] == mapping1[601]
        assert m.data_version == 1

        # Update title
        updated_items = [
            AnimeUpsertItem(anilist_id=601, title="Updated Title", release_year=2010, mal_id=6001)
        ]
        mapping3 = await bulk_upsert_anime(adv_session, updated_items)
        assert mapping3[601] == mapping1[601]
        assert m.title == "Updated Title"
        assert m.data_version == 2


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
