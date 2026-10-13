"""Unit tests verifying SQLAlchemy domain models, metadata, and foreign key cascades."""

import uuid

import pytest

from app.catalog.models import Media
from app.core.backup.models import BackupRun
from app.core.db import Base
from app.core.jobs.models import Job
from app.tracking.models import LibraryEntry, WatchEvent
from app.users.models import List, User, UserSettings


def test_metadata_contains_all_eight_tables() -> None:
    """Verify that Base.metadata has registered all 8 M0 application tables."""
    expected_tables = {
        "users",
        "user_settings",
        "jobs",
        "backup_runs",
        "media",
        "lists",
        "library_entries",
        "watch_events",
    }
    registered_tables = set(Base.metadata.tables.keys())
    assert expected_tables.issubset(registered_tables)


def test_user_foreign_keys_have_ondelete_cascade() -> None:
    """Verify foreign keys referencing users.id on user data tables have ondelete='CASCADE'."""
    user_data_tables = ["user_settings", "lists", "library_entries", "watch_events"]

    for table_name in user_data_tables:
        table = Base.metadata.tables[table_name]
        user_fks = [
            fk
            for fk in table.foreign_keys
            if fk.column.table.name == "users" and fk.column.name == "id"
        ]
        assert len(user_fks) >= 1, f"No FK to users.id found in {table_name}"
        for fk in user_fks:
            assert (
                fk.ondelete == "CASCADE"
            ), f"FK in {table_name} does not specify ondelete='CASCADE' (got {fk.ondelete})"


def test_media_foreign_keys_have_ondelete_cascade() -> None:
    """Verify foreign keys from tracking tables to media.id specify ondelete='CASCADE'."""
    for table_name in ["library_entries", "watch_events"]:
        table = Base.metadata.tables[table_name]
        media_fks = [
            fk
            for fk in table.foreign_keys
            if fk.column.table.name == "media" and fk.column.name == "id"
        ]
        assert len(media_fks) >= 1, f"No FK to media.id found in {table_name}"
        for fk in media_fks:
            assert fk.ondelete == "CASCADE"


def test_job_created_by_fk_has_ondelete_set_null() -> None:
    """Verify foreign key from jobs.created_by to users.id specifies ondelete='SET NULL'."""
    jobs_table = Base.metadata.tables["jobs"]
    user_fks = [
        fk
        for fk in jobs_table.foreign_keys
        if fk.column.table.name == "users" and fk.column.name == "id"
    ]
    assert len(user_fks) == 1
    assert user_fks[0].ondelete == "SET NULL"


def test_media_constraints_configured() -> None:
    """Verify media table check constraints and unique constraints."""
    media_table = Base.metadata.tables["media"]
    constraint_names = {c.name for c in media_table.constraints}
    assert "ck_media_kind_values" in constraint_names
    assert "ck_media_anime_anilist" in constraint_names
    assert "ck_media_screen_tmdb" in constraint_names
    assert "uq_media_kind_tmdb_id" in constraint_names
    assert "uq_media_anilist_id" in constraint_names


def test_lists_and_jobs_partial_indexes() -> None:
    """Verify partial unique indexes are declared on lists and jobs tables."""
    lists_table = Base.metadata.tables["lists"]
    list_index_names = {idx.name for idx in lists_table.indexes}
    assert "uq_lists_user_favourites" in list_index_names

    fav_idx = next(idx for idx in lists_table.indexes if idx.name == "uq_lists_user_favourites")
    assert fav_idx.unique is True
    assert fav_idx.dialect_options["postgresql"]["where"] is not None

    jobs_table = Base.metadata.tables["jobs"]
    job_index_names = {idx.name for idx in jobs_table.indexes}
    assert "uq_jobs_active_type" in job_index_names

    job_idx = next(idx for idx in jobs_table.indexes if idx.name == "uq_jobs_active_type")
    assert job_idx.unique is True
    assert job_idx.dialect_options["postgresql"]["where"] is not None


def test_watch_events_nulls_not_distinct_constraint() -> None:
    """Verify watch_events has the UNIQUE NULLS NOT DISTINCT constraint."""
    watch_table = Base.metadata.tables["watch_events"]
    uq = next(c for c in watch_table.constraints if c.name == "uq_watch_events_dedupe")
    assert uq.dialect_options["postgresql"]["nulls_not_distinct"] is True


def test_model_instantiation() -> None:
    """Verify models instantiate properly with default attributes."""
    u_id = uuid.uuid4()
    user = User(id=u_id, email="alice@example.com")
    assert user.id == u_id
    assert user.email == "alice@example.com"
    assert user.is_disabled is False
    assert user.data_version == 1

    settings = UserSettings(user_id=u_id)
    assert settings.user_id == u_id
    assert settings.timezone == "Europe/Zurich"
    assert settings.theme == "system"
    assert settings.default_page == "/anime"
    assert settings.show_adult is False
    assert settings.preferences == {}

    media = Media(kind="anime", anilist_id=123)
    assert media.kind == "anime"
    assert media.anilist_id == 123
    assert media.data_version == 1

    job = Job(type="import_anime")
    assert job.type == "import_anime"
    assert job.status == "queued"
    assert job.attempts == 0
    assert job.payload == {}

    backup = BackupRun()
    assert backup.status == "running"

    lst = List(user_id=u_id, name="Custom List")
    assert lst.kind == "custom"

    m_id = uuid.uuid4()
    entry = LibraryEntry(user_id=u_id, media_id=m_id, status="watching")
    assert entry.is_followed is False

    event = WatchEvent(user_id=u_id, media_id=m_id)
    assert event.play_index == 1
    assert event.source == "app"


def test_model_instantiation_override_defaults() -> None:
    """Verify explicit arguments override defaults."""
    u_id = uuid.uuid4()
    settings = UserSettings(
        user_id=u_id,
        timezone="America/New_York",
        theme="dark",
        default_page="/movies",
        show_adult=True,
        preferences={"compact": True},
    )
    assert settings.timezone == "America/New_York"
    assert settings.theme == "dark"
    assert settings.default_page == "/movies"
    assert settings.show_adult is True
    assert settings.preferences == {"compact": True}

    job = Job(type="import_anime", status="running", attempts=2, payload={"source": "mal"})
    assert job.status == "running"
    assert job.attempts == 2
    assert job.payload == {"source": "mal"}


def test_model_instantiation_invalid_arg() -> None:
    """Verify passing unrecognized attributes raises TypeError."""
    with pytest.raises(TypeError, match="invalid keyword argument"):
        User(non_existent_field="bad_value")
