"""Caching for plan proposals and rendered templates.

The expensive step is the Claude planning call. Identical normalised intents
within the TTL reuse the previous plan, which saves tokens and gives
deterministic demos. The default backend is an in-process TTL cache; Redis is
optional for multi-replica deployments.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Protocol

from cachetools import TTLCache

from onboarding_agent.logging_config import get_logger

_log = get_logger(__name__)


class Cache(Protocol):
    """Minimal key-value cache contract."""

    def get(self, key: str) -> str | None:
        """Return the cached string or ``None``."""
        ...

    def set(self, key: str, value: str) -> None:
        """Store ``value`` under ``key`` with the backend TTL."""
        ...


class MemoryCache:
    """In-process TTL cache (single replica or best-effort)."""

    def __init__(self, max_entries: int, ttl_seconds: int) -> None:
        """Create a cache holding at most ``max_entries`` for ``ttl_seconds``."""
        self._store: TTLCache[str, str] = TTLCache(maxsize=max_entries, ttl=ttl_seconds)

    def get(self, key: str) -> str | None:
        """Return the cached string or ``None``."""
        return self._store.get(key)

    def set(self, key: str, value: str) -> None:
        """Store ``value`` under ``key``."""
        self._store[key] = value


class RedisCache:
    """Redis-backed cache for multi-replica deployments."""

    def __init__(self, url: str, ttl_seconds: int) -> None:
        """Connect lazily to ``url``; values expire after ``ttl_seconds``."""
        import redis  # noqa: PLC0415 - optional dependency, imported only when selected

        self._client = redis.Redis.from_url(url, decode_responses=True)
        self._ttl = ttl_seconds

    def get(self, key: str) -> str | None:
        """Return the cached string or ``None``."""
        value = self._client.get(key)
        return str(value) if value is not None else None

    def set(self, key: str, value: str) -> None:
        """Store ``value`` under ``key`` with expiry."""
        self._client.set(key, value, ex=self._ttl)


def build_cache(
    backend: str, *, max_entries: int, ttl_seconds: int, redis_url: str | None
) -> Cache:
    """Create the cache named by ``backend``; falls back to memory if Redis is unusable."""
    if backend == "redis" and redis_url:
        try:
            return RedisCache(redis_url, ttl_seconds)
        except Exception:
            _log.warning("cache.redis_unavailable_falling_back")
    return MemoryCache(max_entries, ttl_seconds)


def cache_key(namespace: str, payload: Any) -> str:
    """Build a stable key from ``namespace`` and any JSON-serialisable ``payload``."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:32]
    return f"{namespace}:{digest}"
