"""Media catalog package exposing models, schemas, exceptions, and service functions."""

from app.catalog.exceptions import (
    CatalogError,
    InvalidMediaKindError,
    MediaConstraintViolationError,
    MediaNotFoundError,
)
from app.catalog.models import Media
from app.catalog.schemas import (
    AnimeUpsertItem,
    MediaKind,
)
from app.catalog.service import (
    bulk_upsert_anime,
    get_media_by_external_id,
    get_media_by_id,
    get_media_by_ids,
    get_or_create,
)

__all__ = [
    "AnimeUpsertItem",
    "CatalogError",
    "InvalidMediaKindError",
    "Media",
    "MediaConstraintViolationError",
    "MediaKind",
    "MediaNotFoundError",
    "bulk_upsert_anime",
    "get_media_by_external_id",
    "get_media_by_id",
    "get_media_by_ids",
    "get_or_create",
]
