"""In-process metrics: provider calls, HTTP requests and agent runs.

Counters live in memory, **per process**: they reset on restart and each API/Celery worker has its own. Durable
per-investigation figures (tokens, cost, duration) are in the database (``agent_executions``). Nothing here records
prompts, responses, user data or credentials; labels are fixed vocabularies (provider names, route templates, status
classes), and the label space is capped so a bug cannot grow memory without bound.
"""

import threading
from bisect import bisect_left
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

BUCKETS_MS = (25, 50, 100, 250, 500, 1000, 2500, 5000, 10000, 30000, 60000)
MAX_SERIES = 400


@dataclass
class Stat:
    count: int = 0
    total_ms: int = 0
    max_ms: int = 0
    buckets: list[int] = field(default_factory=lambda: [0] * (len(BUCKETS_MS) + 1))
    retries: int = 0
    input_tokens: int = 0
    output_tokens: int = 0

    def add(self, ms: int, *, retries: int = 0, tin: int = 0, tout: int = 0) -> None:
        self.count += 1
        self.total_ms += ms
        self.max_ms = max(self.max_ms, ms)
        self.buckets[bisect_left(BUCKETS_MS, ms)] += 1
        self.retries += retries
        self.input_tokens += tin
        self.output_tokens += tout

    def quantile(self, q: float) -> int:
        """Upper bound of the bucket holding the quantile, capped at the observed maximum (a coarse over-estimate)."""
        if not self.count:
            return 0
        target, seen = q * self.count, 0
        for i, n in enumerate(self.buckets):
            seen += n
            if seen >= target:
                return min(BUCKETS_MS[i], self.max_ms) if i < len(BUCKETS_MS) else self.max_ms
        return self.max_ms

    def as_dict(self) -> dict[str, Any]:
        return {
            "count": self.count, "avg_ms": round(self.total_ms / self.count) if self.count else 0,
            "p50_ms": self.quantile(0.5), "p95_ms": self.quantile(0.95), "max_ms": self.max_ms,
            "retries": self.retries, "input_tokens": self.input_tokens, "output_tokens": self.output_tokens,
        }


class Registry:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.started_at = datetime.now(timezone.utc)
        self._series: dict[str, dict[tuple, Stat]] = {"provider": {}, "http": {}, "agent": {}}

    def _stat(self, family: str, key: tuple) -> Stat:
        d = self._series[family]
        if key not in d and len(d) >= MAX_SERIES:
            key = ("other",) * len(key)
        return d.setdefault(key, Stat())

    def provider_call(self, kind: str, provider: str, task: str, ok: bool, ms: int, *, retries: int = 0, tin: int = 0, tout: int = 0) -> None:
        with self._lock:
            self._stat("provider", (kind, provider, task, "ok" if ok else "error")).add(ms, retries=retries, tin=tin, tout=tout)

    def http_request(self, method: str, route: str, status: int, ms: int) -> None:
        with self._lock:
            self._stat("http", (method, route, f"{status // 100}xx")).add(ms)

    def agent_run(self, agent: str, status: str, ms: int) -> None:
        with self._lock:
            self._stat("agent", (agent, status)).add(ms)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            def rows(fam: str, names: tuple[str, ...]) -> list[dict[str, Any]]:
                out = [{**dict(zip(names, k)), **v.as_dict()} for k, v in self._series[fam].items()]
                return sorted(out, key=lambda r: tuple(str(r[n]) for n in names))
            return {
                "since": self.started_at.isoformat(),
                "provider_calls": rows("provider", ("kind", "provider", "task", "outcome")),
                "http": rows("http", ("method", "route", "status_class")),
                "agents": rows("agent", ("agent", "status")),
            }

    def reset(self) -> None:
        with self._lock:
            for d in self._series.values():
                d.clear()
            self.started_at = datetime.now(timezone.utc)


metrics = Registry()
