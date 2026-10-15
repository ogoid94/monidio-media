"""Catalog domain exceptions."""


class CatalogError(Exception):
    """Base exception for all catalog domain operations."""


class MediaNotFoundError(CatalogError):
    """Raised when media record matching requested criteria does not exist."""


class InvalidMediaKindError(CatalogError, ValueError):
    """Raised when media kind is not one of ('movie', 'tv', 'anime')."""


class MediaConstraintViolationError(CatalogError, ValueError):
    """Raised when external IDs violate mutual exclusivity or check constraints."""


class DuplicateMediaError(CatalogError):
    """Raised when an operation would violate unique identity constraints."""


class AnimeSegregationError(CatalogError, ValueError):
    """Raised when an anime title is attempted to be stored in Movies or TV."""
