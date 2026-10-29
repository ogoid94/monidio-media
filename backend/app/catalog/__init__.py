"""Media catalog package exposing models, schemas, exceptions, and service functions."""

from app.catalog.anibridge import (
    AniBridgeDatasetMeta,
    AniBridgeMapping,
    get_anibridge_anilist_id_for_tmdb,
    get_anibridge_mapped_show_ids,
)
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
    "AniBridgeDatasetMeta",
    "AniBridgeMapping",
    "AnimeUpsertItem",
    "CatalogError",
    "InvalidMediaKindError",
    "Media",
    "MediaConstraintViolationError",
    "MediaKind",
    "MediaNotFoundError",
    "bulk_upsert_anime",
    "get_anibridge_anilist_id_for_tmdb",
    "get_anibridge_mapped_show_ids",
    "get_media_by_external_id",
    "get_media_by_id",
    "get_media_by_ids",
    "get_or_create",
]
