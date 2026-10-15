"""Domain exceptions for tracking operations."""


class TrackingError(Exception):
    """Base exception for all tracking domain errors."""


class InvalidPositionError(TrackingError, ValueError):
    """Raised when (season_number, episode_number) violates DATA_MODEL §6 rules."""


class TrackingNotFoundError(TrackingError):
    """Raised when a requested library entry, watch event, rating, list, or media row is missing."""


class ImmutableListError(TrackingError, ValueError):
    """Raised when attempting to rename or delete the built-in Favourites list."""
