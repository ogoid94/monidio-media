"""Media catalog package exposing models, schemas, exceptions, and service functions."""

from app.catalog.exceptions import (
    CatalogError,
    DuplicateMediaError,
    InvalidMediaKindError,
    MediaConstraintViolationError,
    MediaNotFoundError,
)
from app.catalog.models import Media
from app.catalog.schemas import (
    AnimeUpsertItem,
    MediaCreate,
    MediaKind,
    MediaLookupQuery,
    MediaResponse,
    MediaUpdate,
)
from app.catalog.service import (
    bulk_upsert_anime,
    delete_media,
    get_media_by_external_id,
    get_media_by_id,
    get_media_by_ids,
    get_or_create,
    update_media,
)

__all__ = [
    "AnimeUpsertItem",
    "CatalogError",
    "DuplicateMediaError",
    "InvalidMediaKindError",
    "Media",
    "MediaConstraintViolationError",
    "MediaCreate",
    "MediaKind",
    "MediaLookupQuery",
    "MediaNotFoundError",
    "MediaResponse",
    "MediaUpdate",
    "bulk_upsert_anime",
    "delete_media",
    "get_media_by_external_id",
    "get_media_by_id",
    "get_media_by_ids",
    "get_or_create",
    "update_media",
]
