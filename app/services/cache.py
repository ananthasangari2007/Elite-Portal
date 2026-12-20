"""Lightweight thread-safe in-memory TTL cache for hot read endpoints."""
from __future__ import annotations

import os
import threading
import time
from typing import Callable, TypeVar

T = TypeVar("T")

_LOCK = threading.Lock()
_STORE: dict[tuple, tuple[float, object]] = {}


def cached(key: tuple, ttl_seconds: float, loader: Callable[[], T]) -> T:
    """Return a cached value if fresh; bypassed during pytest runs."""
    if os.getenv("PYTEST_CURRENT_TEST") or ttl_seconds <= 0:
        return loader()

    now = time.monotonic()
    with _LOCK:
        entry = _STORE.get(key)
        if entry is not None:
            expires_at, value = entry
            if now < expires_at:
                return value  # type: ignore[return-value]

    value = loader()
    with _LOCK:
        _STORE[key] = (time.monotonic() + ttl_seconds, value)
    return value


def invalidate_prefix(*prefixes: str) -> None:
    """Drop all cached entries whose tuple key starts with any given prefix."""
    if not prefixes:
        return
    with _LOCK:
        for k in list(_STORE.keys()):
            if k and k[0] in prefixes:
                _STORE.pop(k, None)


def invalidate_key(key: tuple) -> None:
    with _LOCK:
        _STORE.pop(key, None)
