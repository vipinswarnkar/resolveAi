"""Sliding-window rate limiting and login lockout, in-process or shared through Redis.

``RATE_LIMIT_BACKEND``:
  * ``memory`` - per-process counters. Correct for one API process; with N processes the real limit is N times higher.
  * ``redis``  - counters in Redis, shared by every API process and worker (one sorted set per key).
  * ``auto``   - (default) ``redis`` when ``TASK_RUNNER=celery`` (a Redis is already required), otherwise ``memory``.

If Redis is unreachable the limiter falls back to the in-process counters and logs a warning (at most once a minute).
That is deliberately fail-*local*, not fail-open: limits keep working per process, and a Redis outage cannot lock every
user out of signing in. The trade-off is documented in SECURITY.md.
"""
from __future__ import annotations

import logging
import threading
import time
import uuid
from collections import defaultdict, deque

from fastapi import Request

from app.core.config import get_settings
from app.core.context import get_client_ip
from app.core.errors import RateLimitError

logger = logging.getLogger("resolveai.ratelimit")
_MSG = "Too many requests. Please try again shortly."


class MemoryBackend:
    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str, limit: int, window_s: int) -> bool:
        """Record a hit unless the key is already at ``limit``. True = allowed."""
        now = time.monotonic()
        with self._lock:
            q = self._hits[key]
            while q and now - q[0] > window_s:
                q.popleft()
            if len(q) >= limit:
                return False
            q.append(now)
            return True

    def blocked(self, key: str, limit: int, window_s: int) -> bool:
        now = time.monotonic()
        with self._lock:
            q = self._hits.get(key)
            if not q:
                return False
            while q and now - q[0] > window_s:
                q.popleft()
            return len(q) >= limit

    def hit(self, key: str, window_s: int) -> None:
        with self._lock:
            self._hits[key].append(time.monotonic())

    def clear(self, key: str) -> None:
        with self._lock:
            self._hits.pop(key, None)

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


class RedisBackend:
    """One sorted set per key: member = unique hit id, score = wall-clock seconds. Each operation is one MULTI/EXEC, so
    concurrent API processes cannot interleave a trim with a count."""

    PREFIX = "rl:"

    def __init__(self, client) -> None:
        self.r = client

    def check(self, key: str, limit: int, window_s: int) -> bool:
        k, now, member = self.PREFIX + key, time.time(), uuid.uuid4().hex
        pipe = self.r.pipeline(transaction=True)
        pipe.zremrangebyscore(k, 0, now - window_s)
        pipe.zadd(k, {member: now})
        pipe.zcard(k)
        pipe.expire(k, window_s + 1)
        count = pipe.execute()[2]
        if count > limit:
            self.r.zrem(k, member)  # a rejected request does not extend its own penalty
            return False
        return True

    def blocked(self, key: str, limit: int, window_s: int) -> bool:
        k, now = self.PREFIX + key, time.time()
        pipe = self.r.pipeline(transaction=True)
        pipe.zremrangebyscore(k, 0, now - window_s)
        pipe.zcard(k)
        return pipe.execute()[1] >= limit

    def hit(self, key: str, window_s: int) -> None:
        k, now = self.PREFIX + key, time.time()
        pipe = self.r.pipeline(transaction=True)
        pipe.zadd(k, {uuid.uuid4().hex: now})
        pipe.expire(k, window_s + 1)
        pipe.execute()

    def clear(self, key: str) -> None:
        self.r.delete(self.PREFIX + key)

    def reset(self) -> None:
        for k in self.r.scan_iter(self.PREFIX + "*"):
            self.r.delete(k)


class Limiter:
    def __init__(self) -> None:
        self.memory = MemoryBackend()
        self._redis: RedisBackend | None = None
        self._redis_sig: tuple | None = None
        self._last_warn = 0.0
        self._injected: RedisBackend | None = None

    # -------------------------------------------------------------- backend selection
    def use_redis_client(self, client) -> None:  # tests and embedders
        self._injected = RedisBackend(client) if client is not None else None

    def _backend(self):
        if self._injected is not None:
            return self._injected
        s = get_settings()
        mode = s.rate_limit_backend
        if mode == "auto":
            mode = "redis" if s.task_runner == "celery" else "memory"
        if mode != "redis":
            return self.memory
        sig = (s.redis_url,)
        if self._redis is None or self._redis_sig != sig:
            import redis

            self._redis = RedisBackend(redis.Redis.from_url(
                s.redis_url, socket_connect_timeout=1, socket_timeout=1, health_check_interval=30))
            self._redis_sig = sig
        return self._redis

    def _run(self, op: str, *args):
        backend = self._backend()
        if backend is self.memory:
            return getattr(backend, op)(*args)
        try:
            return getattr(backend, op)(*args)
        except Exception as exc:  # noqa: BLE001 - any Redis failure degrades to per-process limiting
            now = time.monotonic()
            if now - self._last_warn > 60:
                self._last_warn = now
                logger.warning("rate_limit_redis_unavailable error=%s; using per-process limits", type(exc).__name__)
            return getattr(self.memory, op)(*args)

    # --------------------------------------------------------------------------- API
    def check(self, key: str, limit: int, window_s: int = 60) -> None:
        if not self._run("check", key, limit, window_s):
            raise RateLimitError(_MSG)

    def blocked(self, key: str, limit: int, window_s: int) -> bool:
        """True if ``key`` already has ``limit`` recorded hits in the window (does not record a hit)."""
        return bool(self._run("blocked", key, limit, window_s))

    def hit(self, key: str, window_s: int = 3600) -> None:
        self._run("hit", key, window_s)

    def clear(self, key: str) -> None:
        self._run("clear", key)
        if self._backend() is not self.memory:
            self.memory.clear(key)  # also drop any hits recorded locally during an outage

    def reset(self) -> None:
        self.memory.reset()
        b = self._backend()
        if b is not self.memory:
            try:
                b.reset()
            except Exception:  # noqa: BLE001
                pass


limiter = Limiter()


def auth_rate_limit(request: Request) -> None:
    limit = get_settings().rate_limit_per_minute
    # Behind a reverse proxy request.client is the proxy for everyone; the middleware resolves the real peer.
    client = get_client_ip() or (request.client.host if request.client else "unknown")
    limiter.check(f"auth:{client}:{request.url.path}", limit)
