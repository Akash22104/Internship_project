"""Small cache-backed request throttles for costly and authentication-sensitive endpoints."""

import hashlib
import time

from django.core.cache import cache


def client_key(request, scope: str, user_id: int | None = None) -> str:
    """Create a stable, non-PII cache key for a user or client address."""
    identity = f"user:{user_id}" if user_id else request.META.get("REMOTE_ADDR", "unknown")
    digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:24]
    return f"rate-limit:{scope}:{digest}"


def is_limited(request, scope: str, limit: int, window_seconds: int, user_id: int | None = None) -> tuple[bool, int]:
    """Increment a fixed-window bucket and return ``(blocked, retry_after_seconds)``.

    Use a shared cache such as Redis in multi-worker production deployments. Django's
    default local-memory cache is sufficient for development but cannot coordinate limits
    across hosts.
    """
    now = time.time()
    bucket = int(now // window_seconds)
    retry_after = max(1, window_seconds - int(now % window_seconds))
    key = f"{client_key(request, scope, user_id)}:{bucket}"
    cache.add(key, 0, timeout=window_seconds + 1)
    try:
        count = cache.incr(key)
    except ValueError:
        cache.set(key, 1, timeout=window_seconds + 1)
        count = 1
    return count > limit, retry_after
