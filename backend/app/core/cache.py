"""In-process bounded TTLCaches with hit/miss tracking and central registry."""

import threading
import time
from collections.abc import Callable, Iterator
from typing import Any

from cachetools import TTLCache
from pydantic import BaseModel

_SENTINEL = object()


class CacheMetrics(BaseModel):
    """Pydantic model representing operational cache metrics."""

    name: str
    size: int
    maxsize: int
    ttl: float
    hits: int
    misses: int
    hit_rate: float

class BoundedTTLCache:
    """Thread-safe, size-bounded TTLCache wrapper with hit/miss counter tracking."""

    def __init__(
        self,
        name: str,
        maxsize: int,
        ttl: float,
        timer: Callable[[], float] = time.monotonic,
    ) -> None:
        if maxsize <= 0:
            raise ValueError(f"Cache '{name}': maxsize must be > 0 (got {maxsize})")
        if ttl <= 0:
            raise ValueError(f"Cache '{name}': ttl must be > 0 (got {ttl})")

        self.name = name
        self._maxsize = maxsize
        self._ttl = ttl
        self._lock = threading.RLock()
        self._cache: TTLCache[Any, Any] = TTLCache(maxsize=maxsize, ttl=ttl, timer=timer)
        self._hits: int = 0
        self._misses: int = 0

    def get(self, key: Any, default: Any = None) -> Any:
        with self._lock:
            try:
                val = self._cache[key]
                self._hits += 1
                return val
            except KeyError:
                self._misses += 1
                return default

    def set(self, key: Any, value: Any) -> None:
        with self._lock:
            self._cache[key] = value

    def __getitem__(self, key: Any) -> Any:
        with self._lock:
            try:
                val = self._cache[key]
                self._hits += 1
                return val
            except KeyError:
                self._misses += 1
                raise

    def __setitem__(self, key: Any, value: Any) -> None:
        with self._lock:
            self._cache[key] = value

    def __delitem__(self, key: Any) -> None:
        with self._lock:
            del self._cache[key]

    def __contains__(self, key: Any) -> bool:
        with self._lock:
            return key in self._cache

    def __len__(self) -> int:
        with self._lock:
            return len(self._cache)

    def __iter__(self) -> Iterator[Any]:
        with self._lock:
            return iter(list(self._cache))

    def keys(self) -> list[Any]:
        with self._lock:
            return list(self._cache.keys())

    def values(self) -> list[Any]:
        with self._lock:
            return list(self._cache.values())

    def items(self) -> list[tuple[Any, Any]]:
        with self._lock:
            return list(self._cache.items())

    def pop(self, key: Any, default: Any = _SENTINEL) -> Any:
        with self._lock:
            try:
                val = self._cache.pop(key)
                self._hits += 1
                return val
            except KeyError:
                self._misses += 1
                if default is not _SENTINEL:
                    return default
                raise

    def clear(self) -> None:
        with self._lock:
            self._cache.clear()

    def reset_stats(self) -> None:
        with self._lock:
            self._hits = 0
            self._misses = 0

    @property
    def size(self) -> int:
        with self._lock:
            return len(self._cache)

    @property
    def maxsize(self) -> int:
        return self._maxsize

    @property
    def ttl(self) -> float:
        return self._ttl

    @property
    def hits(self) -> int:
        with self._lock:
            return self._hits

    @property
    def misses(self) -> int:
        with self._lock:
            return self._misses

    @property
    def hit_rate(self) -> float:
        with self._lock:
            total = self._hits + self._misses
            return round(self._hits / total, 4) if total > 0 else 0.0

    def metrics(self) -> CacheMetrics:
        with self._lock:
            total = self._hits + self._misses
            rate = round(self._hits / total, 4) if total > 0 else 0.0
            return CacheMetrics(
                name=self.name,
                size=len(self._cache),
                maxsize=self._maxsize,
                ttl=self._ttl,
                hits=self._hits,
                misses=self._misses,
                hit_rate=rate,
            )

# Global registry of active caches protected by a thread-safe RLock
_CACHE_REGISTRY_LOCK = threading.RLock()
CACHE_REGISTRY: dict[str, BoundedTTLCache] = {}


def register_cache(cache: BoundedTTLCache) -> BoundedTTLCache:
    """Register a BoundedTTLCache instance in the global registry."""
    with _CACHE_REGISTRY_LOCK:
        CACHE_REGISTRY[cache.name] = cache
        return cache


def get_cache(name: str) -> BoundedTTLCache:
    """Retrieve a cache from the global registry by name."""
    with _CACHE_REGISTRY_LOCK:
        return CACHE_REGISTRY[name]


def get_or_create_cache(
    name: str,
    maxsize: int = 1000,
    ttl: float = 3600,
) -> BoundedTTLCache:
    """Retrieve an existing cache by name or register a new BoundedTTLCache."""
    with _CACHE_REGISTRY_LOCK:
        if name in CACHE_REGISTRY:
            return CACHE_REGISTRY[name]
        cache = BoundedTTLCache(name=name, maxsize=maxsize, ttl=ttl)
        CACHE_REGISTRY[name] = cache
        return cache


def get_cache_stats() -> dict[str, CacheMetrics]:
    """Retrieve metrics dictionary for all registered caches."""
    with _CACHE_REGISTRY_LOCK:
        caches = list(CACHE_REGISTRY.values())
    return {cache.name: cache.metrics() for cache in caches}




def clear_all_caches() -> None:
    """Evict all entries across all registered caches."""
    with _CACHE_REGISTRY_LOCK:
        caches = list(CACHE_REGISTRY.values())
    for cache in caches:
        cache.clear()


# Pre-configured specification caches (ARCHITECTURE §6)
cf_access_keys_cache = register_cache(
    BoundedTTLCache(name="cf_access_keys", maxsize=1, ttl=3600)
)
cf_unknown_kids_cache = register_cache(
    BoundedTTLCache(name="cf_unknown_kids", maxsize=512, ttl=60)
)
tmdb_trending_cache = register_cache(
    BoundedTTLCache(name="tmdb_trending", maxsize=50, ttl=21600)
)
tmdb_search_cache = register_cache(
    BoundedTTLCache(name="tmdb_search", maxsize=500, ttl=3600)
)
tmdb_details_cache = register_cache(
    BoundedTTLCache(name="tmdb_details", maxsize=2000, ttl=86400)
)
tmdb_watch_providers_cache = register_cache(
    BoundedTTLCache(name="tmdb_watch_providers", maxsize=2000, ttl=86400)
)
mdblist_ratings_cache = register_cache(
    BoundedTTLCache(name="mdblist_ratings", maxsize=2000, ttl=86400)
)
for_you_recs_cache = register_cache(
    BoundedTTLCache(name="for_you_recs", maxsize=200, ttl=900)
)
openlibrary_search_cache = register_cache(
    BoundedTTLCache(name="openlibrary_search", maxsize=500, ttl=3600)
)
openlibrary_details_cache = register_cache(
    BoundedTTLCache(name="openlibrary_details", maxsize=1000, ttl=86400)
)
igdb_lists_cache = register_cache(
    BoundedTTLCache(name="igdb_lists", maxsize=500, ttl=3600)
)
igdb_trending_cache = register_cache(
    BoundedTTLCache(name="igdb_trending", maxsize=10, ttl=21600)
)
igdb_details_cache = register_cache(
    BoundedTTLCache(name="igdb_details", maxsize=1000, ttl=86400)
)
cinemeta_videos_cache = register_cache(
    BoundedTTLCache(name="cinemeta_videos", maxsize=500, ttl=21600)
)

__all__ = [
    "BoundedTTLCache",
    "CacheMetrics",
    "cf_access_keys_cache",
    "cf_unknown_kids_cache",
    "cinemeta_videos_cache",
    "clear_all_caches",
    "for_you_recs_cache",
    "get_cache",
    "get_cache_stats",
    "get_or_create_cache",
    "igdb_details_cache",
    "igdb_lists_cache",
    "igdb_trending_cache",
    "mdblist_ratings_cache",
    "openlibrary_details_cache",
    "openlibrary_search_cache",
    "register_cache",
    "tmdb_details_cache",
    "tmdb_search_cache",
    "tmdb_trending_cache",
    "tmdb_watch_providers_cache",
]

