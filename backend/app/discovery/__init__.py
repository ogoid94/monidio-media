"""Discovery package."""

from app.discovery.router import router as discovery_router
from app.discovery.service import resolve_imdb_posters

__all__ = [
    "discovery_router",
    "resolve_imdb_posters",
]
