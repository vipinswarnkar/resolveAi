"""Shared HTTP core for the real adapters: timeouts, bounded retries, typed errors, usage logging.

Error messages never include the request URL (Google's carries an API key) or any response body.
"""

import logging
import time
from typing import Any

import httpx

from app.core.errors import (
    ProviderAuthError, ProviderBadRequestError, ProviderError, ProviderOutputError,
    ProviderRateLimitError, ProviderTimeoutError,
)
from app.integrations import usage

logger = logging.getLogger("resolveai.http")
MAX_RETRY_AFTER = 10.0


class RetryingHttp:
    """Mixin. Subclasses set ``name`` and ``kind`` and call ``self._init_http(...)``."""

    name = "http"
    kind = "search"

    def _init_http(self, *, timeout: float, retries: int, client: httpx.Client | None, sleep=time.sleep) -> None:
        self._timeout = timeout
        self._retries = max(0, retries)
        self._client = client or httpx.Client()
        self._sleep = sleep

    def _call(self, method: str, url: str, *, task: str | None = None, **kw: Any) -> Any:
        started = time.monotonic()
        err: str | None = None
        attempts = [0]
        try:
            return self._call_with_retries(method, url, _attempts=attempts, **kw)
        except ProviderError as exc:
            err = type(exc).__name__
            raise
        finally:
            usage.record(usage.ProviderCall(
                kind=self.kind, task=task or self.kind, provider=self.name, model=None,
                latency_ms=int((time.monotonic() - started) * 1000), ok=err is None, error_type=err,
                retries=max(0, attempts[0] - 1)))

    def _call_with_retries(self, method: str, url: str, _attempts: list[int] | None = None, **kw: Any) -> Any:
        last: ProviderError | None = None
        for attempt in range(self._retries + 1):
            if _attempts is not None:
                _attempts[0] = attempt + 1
            delay = 0.5 * (2 ** attempt)
            try:
                r = self._client.request(method, url, timeout=self._timeout, **kw)
            except httpx.TimeoutException:
                last = ProviderTimeoutError(f"{self.name} request timed out.")
            except httpx.TransportError as exc:  # message omitted on purpose: it can contain the URL
                last = ProviderError(f"{self.name} request could not connect ({type(exc).__name__}).")
            else:
                if r.status_code < 400:
                    try:
                        return r.json()
                    except ValueError as exc:
                        raise ProviderOutputError(f"{self.name} returned a response that is not JSON.") from exc
                last = self._error_for(r)
                if not last.retryable:
                    raise last
                ra = r.headers.get("retry-after")
                if ra:
                    try:
                        delay = min(float(ra), MAX_RETRY_AFTER)
                    except ValueError:
                        pass
            if attempt < self._retries:
                logger.warning("http_retry provider=%s attempt=%d reason=%s", self.name, attempt + 1,
                               type(last).__name__)
                self._sleep(delay)
        assert last is not None
        raise last

    def _error_for(self, r: httpx.Response) -> ProviderError:
        return error_for_status(self.name, r.status_code)


def error_for_status(name: str, c: int) -> ProviderError:
    """The typed, safe-to-show error for an HTTP status (no URL, no body)."""
    if c in (401, 403):
        return ProviderAuthError(f"{name} rejected the credentials (HTTP {c}). Check the API key.")
    if c == 429:
        return ProviderRateLimitError(f"{name} rate limit or quota exceeded (HTTP 429).")
    if c in (400, 404, 422):
        return ProviderBadRequestError(f"{name} rejected the request (HTTP {c}).")
    return ProviderError(f"{name} returned HTTP {c}.")
