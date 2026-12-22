"""Small in-process sliding-window rate limiter used on auth endpoints.

For multi-instance deployments swap the store for Redis (same interface).
"""

import threading
import time
from collections import defaultdict, deque

from fastapi import Request

from app.core.config import get_settings
from app.core.context import get_client_ip
from app.core.errors import RateLimitError


class SlidingWindowLimiter:
    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str, limit: int, window_s: int = 60) -> None:
        now = time.monotonic()
        with self._lock:
            q = self._hits[key]
            while q and now - q[0] > window_s:
                q.popleft()
            if len(q) >= limit:
                raise RateLimitError("Too many requests. Please try again shortly.")
            q.append(now)

    def blocked(self, key: str, limit: int, window_s: int) -> bool:
        """True if ``key`` already has ``limit`` recorded hits in the window (does not record a hit)."""
        now = time.monotonic()
        with self._lock:
            q = self._hits.get(key)
            if not q:
                return False
            while q and now - q[0] > window_s:
                q.popleft()
            return len(q) >= limit

    def hit(self, key: str) -> None:
        with self._lock:
            self._hits[key].append(time.monotonic())

    def clear(self, key: str) -> None:
        with self._lock:
            self._hits.pop(key, None)

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


limiter = SlidingWindowLimiter()


def auth_rate_limit(request: Request) -> None:
    limit = get_settings().rate_limit_per_minute
    # Behind a reverse proxy request.client is the proxy for everyone; the middleware resolves the real peer.
    client = get_client_ip() or (request.client.host if request.client else "unknown")
    limiter.check(f"auth:{client}:{request.url.path}", limit)
