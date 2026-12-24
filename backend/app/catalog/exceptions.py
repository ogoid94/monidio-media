"""Catalog domain exceptions."""

from app.core.errors import ValidationError


class CatalogError(Exception):
    """Base exception for all catalog domain operations."""


class InvalidMediaKindError(CatalogError, ValueError):
    """Raised when media kind is not supported by the called function."""


class MediaConstraintViolationError(CatalogError, ValueError):
    """Raised when external IDs violate mutual exclusivity or check constraints."""


class AnimeSegregationError(CatalogError, ValueError):
    """Raised when an anime title is attempted to be stored in Movies or TV."""


class InvalidExternalIdError(CatalogError, ValidationError):
    """Raised for a malformed ID of a book, board game or video game (HTTP 422)."""
