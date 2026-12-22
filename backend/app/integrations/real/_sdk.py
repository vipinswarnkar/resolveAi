"""Shared call wrapper for adapters built on an official SDK.

The SDK does the protocol work (auth headers, request shape, serialisation). This wrapper adds what every adapter needs
around it: bounded retries with exponential backoff for transient failures, a typed ``ProviderError`` for every failure
(never the SDK's own message, which can contain a URL or a key), and one ``usage`` record per logical call.
"""
from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import Any

from app.core.errors import ProviderError
from app.integrations import usage

logger = logging.getLogger("resolveai.sdk")
MAX_RETRY_AFTER = 10.0

# classify(exc) -> (typed error, seconds to wait before retrying or None)
Classifier = Callable[[Exception], "tuple[ProviderError, float | None]"]


class SdkCalls:
    """Mixin. Subclasses set ``name`` and ``kind`` and call ``self._init_sdk(...)``."""

    name = "sdk"
    kind = "search"

    def _init_sdk(self, *, retries: int, sleep=time.sleep) -> None:
        self._retries = max(0, retries)
        self._sleep = sleep

    def _sdk_call(self, task: str, fn: Callable[[], Any], classify: Classifier) -> Any:
        started = time.monotonic()
        err: str | None = None
        attempts = 0
        try:
            last: ProviderError | None = None
            for attempt in range(self._retries + 1):
                attempts = attempt + 1
                try:
                    return fn()
                except ProviderError as exc:  # already typed by a nested call
                    raise exc
                except Exception as exc:  # noqa: BLE001 - every SDK has its own exception tree
                    last, wait = classify(exc)
                    if not last.retryable:
                        raise last from exc
                    if attempt < self._retries:
                        delay = min(wait, MAX_RETRY_AFTER) if wait else 0.5 * (2 ** attempt)
                        logger.warning("sdk_retry provider=%s attempt=%d reason=%s", self.name, attempt + 1,
                                       type(last).__name__)
                        self._sleep(delay)
                        continue
                    raise last from exc
            raise last or ProviderError(f"{self.name} call failed.")  # pragma: no cover - loop always returns or raises
        except ProviderError as exc:
            err = type(exc).__name__
            raise
        finally:
            usage.record(usage.ProviderCall(
                kind=self.kind, task=task, provider=self.name, model=None,
                latency_ms=int((time.monotonic() - started) * 1000), ok=err is None, error_type=err,
                retries=max(0, attempts - 1)))
