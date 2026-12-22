"""Real web-search adapters built on the official SDKs: ``tavily-python`` and ``google-api-python-client``
(Programmable Search / Custom Search JSON API).

Both run through ``SdkCalls``: bounded retries on 429/5xx/timeouts, typed errors that never contain a URL (Google's
carries the API key) or a response body, and one usage record per call. **Not run against the live services**: the
tests drive the real SDK code paths over a fake transport. Results are returned exactly as the provider gave them: no
URL, title, date or excerpt is ever filled in.
"""
from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any

from app.core.config import Settings
from app.core.errors import (
    ProviderAuthError,
    ProviderBadRequestError,
    ProviderConfigurationError,
    ProviderError,
    ProviderOutputError,
    ProviderRateLimitError,
    ProviderTimeoutError,
)
from app.integrations.base import SearchProvider, SearchResult
from app.integrations.real._http import error_for_status
from app.integrations.real._sdk import SdkCalls
from app.integrations.sourcing import csv_domains


def _http_status_error(name: str, status: int | None) -> ProviderError:
    return error_for_status(name, status) if status else ProviderError(f"{name} call failed.")


class TavilySearchProvider(SdkCalls, SearchProvider):
    name = "tavily"
    kind = "search"

    def __init__(self, s: Settings, client: Any = None, sleep=time.sleep) -> None:
        if not s.tavily_api_key:
            raise ProviderConfigurationError("TavilySearchProvider requires TAVILY_API_KEY.")
        self._init_sdk(retries=s.search_max_retries, sleep=sleep)
        self._timeout = s.search_timeout_seconds
        self._blocked = csv_domains(s.search_blocked_domains)
        if client is None:
            from tavily import TavilyClient

            client = TavilyClient(api_key=s.tavily_api_key, client_source="resolveai")
        self._client = client

    def _classify(self, exc: Exception) -> tuple[ProviderError, float | None]:
        import requests
        from tavily import errors as te

        if isinstance(exc, (te.InvalidAPIKeyError, te.ForbiddenError, te.MissingAPIKeyError)):
            return ProviderAuthError(f"{self.name} rejected the credentials. Check TAVILY_API_KEY."), None
        if isinstance(exc, te.UsageLimitExceededError):
            return ProviderRateLimitError(f"{self.name} rate limit or quota exceeded (HTTP 429)."), None
        if isinstance(exc, te.BadRequestError):
            return ProviderBadRequestError(f"{self.name} rejected the request (HTTP 400)."), None
        if isinstance(exc, (te.TimeoutError, requests.exceptions.Timeout)):
            return ProviderTimeoutError(f"{self.name} request timed out."), None
        if isinstance(exc, requests.exceptions.HTTPError):
            return _http_status_error(self.name, getattr(exc.response, "status_code", None)), None
        if isinstance(exc, requests.exceptions.ConnectionError):
            return ProviderError(f"{self.name} request could not connect."), None
        if isinstance(exc, (AttributeError, KeyError, TypeError, ValueError)):  # the SDK choked on the response body
            out = ProviderOutputError(f"{self.name} returned an unexpected response.")
            out.retryable = False
            return out, None
        return ProviderError(f"{self.name} call failed ({type(exc).__name__})."), None

    def search(self, query, *, company=None, max_results=5):
        kwargs: dict[str, Any] = {"query": query, "max_results": max_results, "search_depth": "basic",
                                  "include_raw_content": False, "timeout": self._timeout}
        if self._blocked:
            kwargs["exclude_domains"] = self._blocked
        body = self._sdk_call("search", lambda: self._client.search(**kwargs), self._classify)
        if not isinstance(body, dict):
            raise ProviderOutputError(f"{self.name} returned an unexpected response shape.")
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


class GoogleSearchProvider(SdkCalls, SearchProvider):
    """Google Programmable Search (Custom Search JSON API) through ``googleapiclient``. The discovery document is
    bundled with the library (``static_discovery=True``), so building the client makes no network request."""

    name = "google-cse"
    kind = "search"

    def __init__(self, s: Settings, service: Any = None, sleep=time.sleep, http: Any = None) -> None:
        if not s.google_search_api_key or not s.google_search_engine_id:
            raise ProviderConfigurationError(
                "GoogleSearchProvider requires GOOGLE_SEARCH_API_KEY and GOOGLE_SEARCH_ENGINE_ID.")
        self._init_sdk(retries=s.search_max_retries, sleep=sleep)
        self._cx = s.google_search_engine_id
        self._blocked = csv_domains(s.search_blocked_domains)
        if service is None:
            import httplib2
            from googleapiclient.discovery import build

            service = build("customsearch", "v1", developerKey=s.google_search_api_key, cache_discovery=False,
                            static_discovery=True, http=http or httplib2.Http(timeout=s.search_timeout_seconds))
        self._service = service

    def _classify(self, exc: Exception) -> tuple[ProviderError, float | None]:
        import socket

        from googleapiclient.errors import HttpError

        if isinstance(exc, HttpError):
            status = getattr(exc.resp, "status", None)
            # Google reports an exhausted daily quota as HTTP 403, which would otherwise look like a bad key.
            text = str(getattr(exc, "reason", "") or "") + (exc.content.decode("utf-8", "ignore") if exc.content else "")
            if status == 403 and any(w in text for w in ("rateLimitExceeded", "dailyLimitExceeded", "quotaExceeded")):
                return ProviderRateLimitError(f"{self.name} rate limit or quota exceeded (HTTP 403)."), None
            wait = None
            try:
                wait = float(exc.resp.get("retry-after")) if exc.resp.get("retry-after") else None
            except (TypeError, ValueError):
                wait = None
            return _http_status_error(self.name, int(status) if status else None), wait
        if isinstance(exc, (TimeoutError, socket.timeout)):
            return ProviderTimeoutError(f"{self.name} request timed out."), None
        return ProviderError(f"{self.name} request could not connect ({type(exc).__name__})."), None

    def search(self, query, *, company=None, max_results=5):
        q = query + "".join(f" -site:{d}" for d in self._blocked)
        req = self._service.cse().list(q=q, cx=self._cx, num=min(max_results, 10))
        body = self._sdk_call("search", lambda: req.execute(num_retries=0), self._classify)
        if not isinstance(body, dict):
            raise ProviderOutputError(f"{self.name} returned an unexpected response shape.")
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
