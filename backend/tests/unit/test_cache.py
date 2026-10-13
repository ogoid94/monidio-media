"""Unit tests for bounded TTLCache implementation."""

import threading

import pytest

from app.core.cache import (
    BoundedTTLCache,
    CacheMetrics,
    clear_all_caches,
    get_all_cache_stats,
    get_cache,
    get_cache_stats,
)


def test_bounded_ttl_cache_basic_ops() -> None:
    """Test standard dictionary operations and lifecycle."""
    cache = BoundedTTLCache("test_basic", maxsize=5, ttl=60.0)
    cache.set("a", 100)
    assert cache.get("a") == 100
    assert cache["a"] == 100
    assert "a" in cache
    assert len(cache) == 1

    cache["b"] = 200
    assert len(cache) == 2
    del cache["a"]
    assert "a" not in cache
    assert len(cache) == 1

    val = cache.pop("b")
    assert val == 200
    assert len(cache) == 0

    # Pop with default on missing
    assert cache.pop("missing", "default_val") == "default_val"
    with pytest.raises(KeyError):
        cache.pop("still_missing")


def test_bounded_ttl_cache_maxsize_enforcement() -> None:
    """Test that cache never exceeds maxsize and evicts via LRU policy."""
    cache = BoundedTTLCache("test_bounds", maxsize=3, ttl=60.0)
    cache.set("k1", "v1")
    cache.set("k2", "v2")
    cache.set("k3", "v3")
    assert len(cache) == 3

    # Adding 4th item triggers LRU eviction of oldest unaccessed item (k1)
    cache.set("k4", "v4")
    assert len(cache) == 3
    assert cache.get("k1") is None
    assert cache.get("k4") == "v4"

    # Add 100 more items; assert bounds invariant holds at all times
    for i in range(10, 110):
        cache.set(f"k_{i}", i)
        assert len(cache) <= 3

    assert cache.size == 3
    assert cache.metrics().size == 3
    assert cache.metrics().maxsize == 3


def test_bounded_ttl_cache_hit_miss_stats() -> None:
    """Test accurate tracking of hits, misses, and hit rate."""
    cache = BoundedTTLCache("test_stats", maxsize=10, ttl=60.0)
    assert cache.hits == 0
    assert cache.misses == 0
    assert cache.hit_rate == 0.0

    # Miss on missing key
    res = cache.get("missing")
    assert res is None
    assert cache.misses == 1
    assert cache.hits == 0
    assert cache.hit_rate == 0.0

    # Put and hit
    cache.set("hit_me", 42)
    assert cache.get("hit_me") == 42
    assert cache.hits == 1
    assert cache.misses == 1
    assert cache.hit_rate == 0.5

    # More hits
    for _ in range(3):
        assert cache.get("hit_me") == 42
    assert cache.hits == 4
    assert cache.misses == 1
    assert cache.hit_rate == 0.8

    m = cache.metrics()
    assert m.hits == 4
    assert m.misses == 1
    assert m.hit_rate == 0.8

    # Reset stats
    cache.reset_stats()
    assert cache.hits == 0
    assert cache.misses == 0
    assert cache.hit_rate == 0.0


def test_bounded_ttl_cache_fake_timer_expiration() -> None:
    """Test TTL expiration and miss accounting using an injected fake clock."""
    clock = 1000.0

    def fake_timer() -> float:
        return clock

    cache = BoundedTTLCache("test_timer", maxsize=5, ttl=10.0, timer=fake_timer)
    cache.set("temp", "val")
    assert cache.get("temp") == "val"
    assert cache.hits == 1

    # Advance time within TTL
    clock += 5.0
    assert cache.get("temp") == "val"
    assert cache.hits == 2

    # Advance time past TTL
    clock += 6.0  # elapsed 11.0s > 10.0s TTL
    assert cache.get("temp") is None
    assert cache.misses == 1
    assert len(cache) == 0


def test_bounded_ttl_cache_concurrency() -> None:
    """Test multi-threaded operations maintain bound and do not corrupt state."""
    cache = BoundedTTLCache("test_concurrent", maxsize=25, ttl=100.0)
    errors: list[Exception] = []

    def worker(worker_id: int) -> None:
        try:
            for i in range(100):
                k = f"{worker_id}-{i}"
                cache.set(k, i)
                _ = cache.get(k)
        except Exception as e:
            errors.append(e)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert not errors
    assert len(cache) <= 25
    assert cache.metrics().size <= 25


def test_bounded_ttl_cache_invalid_args() -> None:
    """Test constructor validates bounds strictly."""
    with pytest.raises(ValueError, match="maxsize must be > 0"):
        BoundedTTLCache("invalid", maxsize=0, ttl=10.0)
    with pytest.raises(ValueError, match="ttl must be > 0"):
        BoundedTTLCache("invalid", maxsize=10, ttl=0.0)


def test_cache_registry_and_stats() -> None:
    """Test global registry holds the 6 specification caches and statistics."""
    expected_caches = {
        "cf_access_keys",
        "tmdb_trending",
        "tmdb_search",
        "tmdb_details",
        "tmdb_recommendations",
        "for_you",
    }
    stats = get_cache_stats()
    assert expected_caches.issubset(stats.keys())
    assert stats["cf_access_keys"].maxsize == 1
    assert stats["tmdb_trending"].maxsize == 50
    assert stats["tmdb_search"].maxsize == 500
    assert stats["tmdb_details"].maxsize == 2000
    assert stats["tmdb_recommendations"].maxsize == 2000
    assert stats["for_you"].maxsize == 200

    assert get_cache("cf_access_keys").maxsize == 1

    clear_all_caches()
    for m in get_cache_stats().values():
        assert m.size == 0


def test_bounded_ttl_cache_collection_protocol() -> None:
    """Test __iter__, keys(), values(), items() snapshot copies without altering metrics."""
    cache = BoundedTTLCache("test_collection", maxsize=10, ttl=60.0)
    cache.set("a", 10)
    cache.set("b", 20)
    cache.set("c", 30)

    # 1. Iteration protocol
    iterated_keys = list(cache)
    assert set(iterated_keys) == {"a", "b", "c"}

    # 2. keys(), values(), items()
    assert set(cache.keys()) == {"a", "b", "c"}
    assert set(cache.values()) == {10, 20, 30}
    assert set(cache.items()) == {("a", 10), ("b", 20), ("c", 30)}

    # 3. Collection operations must return independent lists (snapshots)
    keys_list = cache.keys()
    keys_list.append("mutated")
    assert "mutated" not in cache
    assert len(cache) == 3

    # 4. Collection operations must NOT alter hits or misses
    assert cache.hits == 0
    assert cache.misses == 0


def test_bounded_ttl_cache_fractional_ttl() -> None:
    """Test that fractional TTL values preserve sub-second precision in CacheMetrics."""
    cache = BoundedTTLCache("test_fractional", maxsize=5, ttl=0.5)
    assert cache.ttl == 0.5
    m = cache.metrics()
    assert m.ttl == 0.5
    assert isinstance(m.ttl, float)


def test_bounded_ttl_cache_concurrent_iteration() -> None:
    """Test thread-safe iteration while concurrent threads mutate cache."""
    cache = BoundedTTLCache("test_concurrent_iter", maxsize=50, ttl=60.0)
    errors: list[Exception] = []
    stop_event = threading.Event()

    def writer() -> None:
        try:
            i = 0
            while not stop_event.is_set():
                cache.set(f"k_{i % 50}", i)
                i += 1
        except Exception as exc:
            errors.append(exc)

    def reader() -> None:
        try:
            for _ in range(50):
                _ = list(cache)
                _ = cache.keys()
                _ = cache.values()
                _ = cache.items()
        except Exception as exc:
            errors.append(exc)

    w_threads = [threading.Thread(target=writer) for _ in range(3)]
    r_threads = [threading.Thread(target=reader) for _ in range(3)]

    for t in w_threads + r_threads:
        t.start()

    for t in r_threads:
        t.join()

    stop_event.set()
    for t in w_threads:
        t.join()

    assert not errors


def test_cache_aliases_and_computed_hit_ratio() -> None:
    """Verify get_stats method alias, get_all_cache_stats module export, and hit_ratio property."""
    cache = BoundedTTLCache("test_alias", maxsize=5, ttl=30.0)
    cache.set("k1", "v1")
    assert cache.get("k1") == "v1"
    assert cache.get("missing") is None

    # Verify get_stats() returns CacheMetrics equivalent to metrics()
    stats = cache.get_stats()
    metrics = cache.metrics()
    assert isinstance(stats, CacheMetrics)
    assert stats.hits == metrics.hits == 1
    assert stats.misses == metrics.misses == 1
    assert stats.hit_rate == 0.5
    assert stats.hit_ratio == 0.5

    # Verify model_dump / JSON serialization includes both hit_rate and hit_ratio
    dumped = stats.model_dump()
    assert "hit_rate" in dumped
    assert "hit_ratio" in dumped
    assert dumped["hit_rate"] == 0.5
    assert dumped["hit_ratio"] == 0.5

    # Verify module-level get_all_cache_stats alias
    all_stats = get_all_cache_stats()
    assert all_stats == get_cache_stats()

