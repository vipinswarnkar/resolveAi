"""Tavily and Google Programmable Search: one query each. Checks structure and honesty, not what the web contains."""

import re

import pytest

from app.integrations import usage
from app.integrations.sourcing import prepare

from .conftest import require

QUERY = "Consumer Protection (E-Commerce) Rules 2020 India refund obligations"


def _provider(name, settings):
    from app.integrations.real.search import GoogleSearchProvider, TavilySearchProvider

    if name == "tavily":
        require(TAVILY_API_KEY=settings.tavily_api_key)
        return TavilySearchProvider(settings)
    require(GOOGLE_SEARCH_API_KEY=settings.google_search_api_key, GOOGLE_SEARCH_ENGINE_ID=settings.google_search_engine_id)
    return GoogleSearchProvider(settings)


@pytest.mark.parametrize("name", ["tavily", "google"])
def test_results_are_real_attributed_and_classified(name, settings, record_property):
    provider = _provider(name, settings)
    with usage.collect() as calls:
        raw = provider.search(QUERY, max_results=5)
    assert calls and calls[0].ok and calls[0].kind == "search"
    assert raw, "a plain, well-known query returned nothing: check the key, quota and (for Google) the engine configuration"

    kept, _notes = prepare(raw, None, official=["gov.in", "nic.in"], preferred=[], blocked=[], max_age_days=730)
    assert kept
    for r in kept:
        assert re.match(r"https?://[^/\s]+", r.url), f"not a usable URL: {r.url!r}"
        assert r.title.strip() and r.domain
        assert r.retrieved_at is not None
        assert not r.is_simulated
        assert r.source_class in {"official", "company_site", "secondary"}
    # Informational only: whether an official source turns up depends on the web, so it is reported, not asserted.
    record_property("official_results", sum(r.source_class == "official" for r in kept))
