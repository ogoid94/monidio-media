"""Catalog domain exceptions."""


class CatalogError(Exception):
    """Base exception for all catalog domain operations."""


class InvalidMediaKindError(CatalogError, ValueError):
    """Raised when media kind is not one of ('movie', 'tv', 'anime')."""


class MediaConstraintViolationError(CatalogError, ValueError):
    """Raised when external IDs violate mutual exclusivity or check constraints."""


class AnimeSegregationError(CatalogError, ValueError):
    """Raised when an anime title is attempted to be stored in Movies or TV."""
