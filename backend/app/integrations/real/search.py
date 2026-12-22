"""Real web-search adapters (Tavily, Google Programmable Search).

Both share one HTTP core with timeouts, bounded retries on 429/5xx/timeouts (honouring ``Retry-After``), typed errors
and a structured ``provider_call`` log line. Error messages never include the request URL (Google's carries the API
key) or the response body. **Neither adapter has been run against the live service**; the tests use a mocked
transport. Results are returned exactly as the provider gave them: no URL, title, date or excerpt is ever filled in.
"""

import time
from datetime import datetime, timezone
from typing import Any

import httpx

from app.core.config import Settings
from app.core.errors import ProviderConfigurationError, ProviderError, ProviderOutputError, ProviderRateLimitError
from app.integrations.base import SearchProvider, SearchResult
from app.integrations.real._http import RetryingHttp
from app.integrations.sourcing import csv_domains


class _HttpSearch(RetryingHttp, SearchProvider):
    kind = "search"

    def __init__(self, s: Settings, client: httpx.Client | None = None, sleep=time.sleep) -> None:
        self._init_http(timeout=s.search_timeout_seconds, retries=s.search_max_retries, client=client, sleep=sleep)
        self._blocked = csv_domains(s.search_blocked_domains)

    def _call(self, method: str, url: str, **kw: Any) -> dict[str, Any]:  # type: ignore[override]
        body = super()._call(method, url, task="search", **kw)
        if not isinstance(body, dict):
            raise ProviderOutputError(f"{self.name} returned an unexpected response shape.")
        return body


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
