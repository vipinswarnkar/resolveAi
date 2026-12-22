"""Real web-search adapters (Tavily, Google Programmable Search).

Both share one HTTP core with timeouts, bounded retries on 429/5xx/timeouts (honouring ``Retry-After``), typed errors
and a structured ``provider_call`` log line. Error messages never include the request URL (Google's carries the API
key) or the response body. **Neither adapter has been run against the live service**; the tests use a mocked
transport. Results are returned exactly as the provider gave them: no URL, title, date or excerpt is ever filled in.
"""

import logging
import time
from datetime import datetime, timezone
from typing import Any

import httpx

from app.core.config import Settings
from app.core.errors import (
    ProviderAuthError, ProviderBadRequestError, ProviderConfigurationError, ProviderError,
    ProviderOutputError, ProviderRateLimitError, ProviderTimeoutError,
)
from app.integrations import usage
from app.integrations.base import SearchProvider, SearchResult
from app.integrations.sourcing import csv_domains

logger = logging.getLogger("resolveai.search")
_MAX_RETRY_AFTER = 10.0


class _HttpSearch(SearchProvider):
    def __init__(self, s: Settings, client: httpx.Client | None = None, sleep=time.sleep) -> None:
        self._timeout = s.search_timeout_seconds
        self._retries = max(0, s.search_max_retries)
        self._client = client or httpx.Client()
        self._sleep = sleep
        self._blocked = csv_domains(s.search_blocked_domains)

    def _call(self, method: str, url: str, **kw: Any) -> dict[str, Any]:
        started = time.monotonic()
        err: str | None = None
        try:
            return self._call_with_retries(method, url, **kw)
        except ProviderError as exc:
            err = type(exc).__name__
            raise
        finally:
            usage.record(usage.ProviderCall(
                kind="search", task="search", provider=self.name, model=None,
                latency_ms=int((time.monotonic() - started) * 1000), ok=err is None, error_type=err))

    def _call_with_retries(self, method: str, url: str, **kw: Any) -> dict[str, Any]:
        last: ProviderError | None = None
        for attempt in range(self._retries + 1):
            delay = 0.5 * (2 ** attempt)
            try:
                r = self._client.request(method, url, timeout=self._timeout, **kw)
            except httpx.TimeoutException:
                last = ProviderTimeoutError(f"{self.name} search timed out.")
            except httpx.TransportError as exc:  # message omitted on purpose: it can contain the URL
                last = ProviderError(f"{self.name} search could not connect ({type(exc).__name__}).")
            else:
                if r.status_code < 400:
                    try:
                        body = r.json()
                    except ValueError as exc:
                        raise ProviderOutputError(f"{self.name} returned a response that is not JSON.") from exc
                    if not isinstance(body, dict):
                        raise ProviderOutputError(f"{self.name} returned an unexpected response shape.")
                    return body
                last = self._error_for(r)
                if not last.retryable:
                    raise last
                ra = r.headers.get("retry-after")
                if ra:
                    try:
                        delay = min(float(ra), _MAX_RETRY_AFTER)
                    except ValueError:
                        pass
            if attempt < self._retries:
                logger.warning("search_retry provider=%s attempt=%d reason=%s", self.name, attempt + 1,
                               type(last).__name__)
                self._sleep(delay)
        assert last is not None
        raise last

    def _error_for(self, r: httpx.Response) -> ProviderError:
        c = r.status_code
        if c in (401, 403):
            return ProviderAuthError(f"{self.name} rejected the credentials (HTTP {c}). Check the API key.")
        if c == 429:
            return ProviderRateLimitError(f"{self.name} rate limit or quota exceeded (HTTP 429).")
        if c in (400, 404, 422):
            return ProviderBadRequestError(f"{self.name} rejected the request (HTTP {c}).")
        return ProviderError(f"{self.name} returned HTTP {c}.")


class TavilySearchProvider(_HttpSearch):
    name = "tavily"
    _URL = "https://api.tavily.com/search"

    def __init__(self, s: Settings, client: httpx.Client | None = None, sleep=time.sleep) -> None:
        if not s.tavily_api_key:
            raise ProviderConfigurationError("TavilySearchProvider requires TAVILY_API_KEY.")
        super().__init__(s, client, sleep)
        self._key = s.tavily_api_key

    def search(self, query, *, company=None, max_results=5):
        payload: dict[str, Any] = {"query": query, "max_results": max_results, "search_depth": "basic",
                                   "include_raw_content": False}
        if self._blocked:
            payload["exclude_domains"] = self._blocked
        body = self._call("POST", self._URL, headers={"Authorization": f"Bearer {self._key}"}, json=payload)
        now = datetime.now(timezone.utc)
        out: list[SearchResult] = []
        for i in body.get("results") or []:
            if not isinstance(i, dict) or not i.get("url"):
                continue  # a result with no URL cannot be cited
            content = i.get("content") or ""
            try:
                score = min(1.0, max(0.0, float(i.get("score", 0.5))))
            except (TypeError, ValueError):
                score = 0.5
            out.append(SearchResult(
                title=i.get("title") or "", url=i["url"], snippet=content[:200], content=content,
                retrieved_at=now, confidence=score, published=i.get("published_date") or None))
        return out


class GoogleSearchProvider(_HttpSearch):
    name = "google-cse"
    _URL = "https://www.googleapis.com/customsearch/v1"

    def __init__(self, s: Settings, client: httpx.Client | None = None, sleep=time.sleep) -> None:
        if not s.google_search_api_key or not s.google_search_engine_id:
            raise ProviderConfigurationError(
                "GoogleSearchProvider requires GOOGLE_SEARCH_API_KEY and GOOGLE_SEARCH_ENGINE_ID.")
        super().__init__(s, client, sleep)
        self._key, self._cx = s.google_search_api_key, s.google_search_engine_id

    def _error_for(self, r: httpx.Response) -> ProviderError:
        # Google reports an exhausted daily quota as HTTP 403, which would otherwise look like a bad key.
        if r.status_code == 403 and any(w in r.text for w in ("rateLimitExceeded", "dailyLimitExceeded", "quotaExceeded")):
            return ProviderRateLimitError(f"{self.name} rate limit or quota exceeded (HTTP 403).")
        return super()._error_for(r)

    def search(self, query, *, company=None, max_results=5):
        q = query + "".join(f" -site:{d}" for d in self._blocked)
        body = self._call("GET", self._URL, params={"key": self._key, "cx": self._cx, "q": q,
                                                     "num": min(max_results, 10)})
        now = datetime.now(timezone.utc)
        out: list[SearchResult] = []
        for rank, i in enumerate(body.get("items") or []):
            if not isinstance(i, dict) or not i.get("link"):
                continue
            snippet = i.get("snippet") or ""
            # Google returns no relevance score; use a rank-derived value and say so in the docs, never a fake score.
            out.append(SearchResult(title=i.get("title") or "", url=i["link"], snippet=snippet, content=snippet,
                                    retrieved_at=now, confidence=round(max(0.1, 0.9 - 0.08 * rank), 2)))
        return out
