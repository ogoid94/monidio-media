"""Domain exceptions for user management."""


class UserDisabledError(Exception):
    """Raised when an operation is attempted on a disabled user account."""


class UserNotFoundError(Exception):
    """Raised when a requested user or their settings cannot be found."""
