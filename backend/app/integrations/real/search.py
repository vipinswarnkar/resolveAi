from datetime import datetime, timezone

import httpx

from app.core.config import Settings
from app.core.errors import ProviderConfigurationError, ProviderError
from app.integrations.base import SearchProvider, SearchResult


class TavilySearchProvider(SearchProvider):
    name = "tavily"

    def __init__(self, s: Settings) -> None:
        if not s.tavily_api_key:
            raise ProviderConfigurationError("TavilySearchProvider requires TAVILY_API_KEY.")
        self._key = s.tavily_api_key

    def search(self, query, *, company=None, max_results=5):
        try:
            r = httpx.post(
                "https://api.tavily.com/search",
                headers={"Authorization": f"Bearer {self._key}"},
                json={"query": query, "max_results": max_results, "include_raw_content": False},
                timeout=30,
            )
            r.raise_for_status()
        except httpx.HTTPError as exc:
            raise ProviderError(f"Tavily search failed: {type(exc).__name__}") from exc
        now = datetime.now(timezone.utc)
        return [
            SearchResult(
                title=i.get("title", ""), url=i.get("url", ""),
                snippet=(i.get("content") or "")[:200], content=i.get("content") or "",
                retrieved_at=now, confidence=float(i.get("score", 0.5)),
                published=i.get("published_date"),
            )
            for i in r.json().get("results", [])
        ]


class GoogleSearchProvider(SearchProvider):
    name = "google-cse"

    def __init__(self, s: Settings) -> None:
        if not s.google_search_api_key or not s.google_search_engine_id:
            raise ProviderConfigurationError(
                "GoogleSearchProvider requires GOOGLE_SEARCH_API_KEY and GOOGLE_SEARCH_ENGINE_ID."
            )
        self._key, self._cx = s.google_search_api_key, s.google_search_engine_id

    def search(self, query, *, company=None, max_results=5):
        try:
            r = httpx.get(
                "https://www.googleapis.com/customsearch/v1",
                params={"key": self._key, "cx": self._cx, "q": query, "num": min(max_results, 10)},
                timeout=30,
            )
            r.raise_for_status()
        except httpx.HTTPError as exc:
            raise ProviderError(f"Google search failed: {type(exc).__name__}") from exc
        now = datetime.now(timezone.utc)
        return [
            SearchResult(
                title=i.get("title", ""), url=i.get("link", ""), snippet=i.get("snippet", ""),
                content=i.get("snippet", ""), retrieved_at=now, confidence=0.5,
            )
            for i in r.json().get("items", [])
        ]
