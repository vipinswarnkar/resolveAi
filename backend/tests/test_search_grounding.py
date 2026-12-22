"""Stage 4: web-search adapters (mocked transport), source classification and policy grounding.

No test here touches the network. The adapters run the *real* official SDKs (tavily-python, google-api-python-client) over a fake transport; **live verification
against Tavily and Google is pending credentials.**
"""

from datetime import datetime, timedelta, timezone

import pytest

from app.agents.policy import PolicyResearchAgent
from app.agents.schemas import PolicyAgentInput
from app.core.config import Settings
from app.core.errors import (
    ProviderAuthError, ProviderBadRequestError, ProviderConfigurationError, ProviderError,
    ProviderOutputError, ProviderRateLimitError, ProviderTimeoutError,
)
from app.integrations import sourcing, usage
from app.integrations.base import SearchProvider, SearchResult
from app.integrations.mock.llm import MockLLMProvider
from app.integrations.real.search import GoogleSearchProvider, TavilySearchProvider
from tests.test_agents import ctx, profile

NOW = datetime.now(timezone.utc)


def settings(**kw):
    base = dict(tavily_api_key="tvly-SECRET-KEY", google_search_api_key="g-SECRET-KEY",
                google_search_engine_id="cx-1", search_max_retries=2)
    base.update(kw)
    return Settings(_env_file=None, **base)


class Resp:
    """What a fake transport answers with."""

    def __init__(self, status=200, json=None, text=None, headers=None):
        self.status, self.json, self.text, self.headers = status, json, text, headers or {}

    @property
    def body(self) -> bytes:
        import json as _json
        return (self.text if self.text is not None else _json.dumps(self.json)).encode()


class _Seen:
    """Records each outgoing request, then answers via ``handler(req, n)`` (or raises what the handler raises)."""

    def __init__(self, handler):
        self.handler, self.seen = handler, []

    def answer(self, req):
        self.seen.append(req)
        return self.handler(req, len(self.seen))


def _requests_session(seen: _Seen):
    """A real requests.Session whose transport is the fake: the Tavily SDK runs its own request/error code."""
    import requests
    from requests.adapters import BaseAdapter

    class Adapter(BaseAdapter):
        def send(self, request, **kw):
            r = seen.answer(request)
            out = requests.Response()
            out.status_code, out._content, out.headers = r.status, r.body, requests.structures.CaseInsensitiveDict(r.headers)
            out.request = request
            return out

        def close(self):
            pass

    s = requests.Session()
    s.mount("https://", Adapter())
    return s


def tavily(handler, **kw):
    from tavily import TavilyClient

    seen, sleeps = _Seen(handler), []
    st = settings(**kw)
    sdk = TavilyClient(api_key=st.tavily_api_key, session=_requests_session(seen))
    return TavilySearchProvider(st, sdk, sleep=sleeps.append), seen.seen, sleeps


def google(handler, **kw):
    import httplib2

    seen, sleeps = _Seen(handler), []

    class FakeHttp(httplib2.Http):
        def request(self, uri, method="GET", body=None, headers=None, **k):
            r = seen.answer(type("Req", (), {"url": uri, "method": method})())
            return httplib2.Response({"status": str(r.status), "content-type": "application/json", **r.headers}), r.body

    return GoogleSearchProvider(settings(**kw), sleep=sleeps.append, http=FakeHttp()), seen.seen, sleeps


OK_BODY = {"results": [
    {"title": "Returns", "url": "https://www.acme.com/returns", "content": "Items may be returned within 10 days.",
     "score": 0.91, "published_date": "2026-03-01"},
    {"title": "No URL", "content": "x", "score": 0.5},
    {"title": "Odd score", "url": "https://blog.example.org/acme", "content": "y", "score": "high"}]}


# ------------------------------------------------------------------------------ adapters (official SDKs)
def test_tavily_request_and_parsing_keeps_only_provider_data():
    p, seen, _ = tavily(lambda req, n: Resp(200, OK_BODY), search_blocked_domains="spam.com")
    res = p.search("acme return policy", company="Acme", max_results=3)
    req = seen[0]
    assert req.url == "https://api.tavily.com/search" and req.headers["Authorization"] == "Bearer tvly-SECRET-KEY"
    import json
    sent = json.loads(req.body)
    assert sent["query"] == "acme return policy" and sent["max_results"] == 3 and sent["exclude_domains"] == ["spam.com"]
    assert [r.url for r in res] == ["https://www.acme.com/returns", "https://blog.example.org/acme"]  # no-URL item dropped
    assert res[0].confidence == 0.91 and res[0].published == "2026-03-01"
    assert res[1].confidence == 0.5  # unreadable score falls back, it is not invented as high


def test_tavily_rate_limit_is_retried_then_typed():
    p, seen, sleeps = tavily(lambda req, n: Resp(429, {"detail": {"error": "limit"}}))
    with pytest.raises(ProviderRateLimitError):
        p.search("q")
    assert len(seen) == 3 and sleeps == [0.5, 1.0]  # 1 try + 2 retries, exponential backoff


def test_tavily_recovers_after_a_transient_failure():
    p, seen, sleeps = tavily(lambda req, n: Resp(503) if n < 3 else Resp(200, OK_BODY))
    assert len(p.search("q")) == 2 and len(seen) == 3 and len(sleeps) == 2


@pytest.mark.parametrize("status,exc", [(401, ProviderAuthError), (403, ProviderAuthError), (432, ProviderAuthError),
                                        (400, ProviderBadRequestError)])
def test_tavily_fails_fast_on_client_errors(status, exc):
    p, seen, sleeps = tavily(lambda req, n: Resp(status, text='{"detail":{"error":"tvly-SECRET-KEY echoed"}}'))
    with pytest.raises(exc) as e:
        p.search("q")
    assert len(seen) == 1 and not sleeps and e.value.retryable is False
    assert "SECRET" not in e.value.message


def test_tavily_5xx_retries_then_raises():
    p, seen, _ = tavily(lambda req, n: Resp(503))
    with pytest.raises(ProviderError) as e:
        p.search("q")
    assert len(seen) == 3 and "503" in e.value.message


def test_timeout_and_connection_errors_are_typed_and_do_not_leak_the_url():
    import requests

    def boom_timeout(req, n):
        raise requests.exceptions.ReadTimeout("slow")

    p, _, _ = tavily(boom_timeout, search_max_retries=0)
    with pytest.raises(ProviderTimeoutError):
        p.search("q")

    def boom_conn(req, n):
        raise requests.exceptions.ConnectionError("could not reach https://x/?key=tvly-SECRET-KEY")

    p, _, _ = tavily(boom_conn, search_max_retries=0)
    with pytest.raises(ProviderError) as e:
        p.search("q")
    assert "SECRET" not in e.value.message

    def g_conn(req, n):
        raise ConnectionRefusedError("could not reach https://x/?key=g-SECRET-KEY")

    g, _, _ = google(g_conn, search_max_retries=0)
    with pytest.raises(ProviderError) as e2:
        g.search("q")
    assert "SECRET" not in e2.value.message and "ConnectionRefusedError" in e2.value.message


def test_wrong_shape_responses_are_output_errors():
    p, _, _ = tavily(lambda req, n: Resp(200, [1, 2]))
    with pytest.raises(ProviderOutputError):
        p.search("q")


def test_google_request_parsing_and_quota_403():
    from urllib.parse import parse_qs, urlparse

    body = {"items": [{"title": "T1", "link": "https://acme.com/a", "snippet": "s1"},
                      {"title": "T2", "link": "https://acme.com/b", "snippet": "s2"}, {"title": "no link"}]}
    g, seen, _ = google(lambda req, n: Resp(200, body), search_blocked_domains="spam.com")
    res = g.search("acme refund", max_results=20)
    u = urlparse(seen[0].url)
    q = {k: v[0] for k, v in parse_qs(u.query).items()}
    assert u.path == "/customsearch/v1" and q["cx"] == "cx-1" and q["num"] == "10" and q["q"] == "acme refund -site:spam.com"
    assert q["key"] == "g-SECRET-KEY"  # the SDK sends the key; it must never reach our errors or logs
    assert [r.url for r in res] == ["https://acme.com/a", "https://acme.com/b"]
    assert res[0].confidence > res[1].confidence  # rank-derived, documented as not a provider score

    g2, _, _ = google(lambda req, n: Resp(403, {"error": {"code": 403, "message": "Quota", "errors": [
        {"reason": "dailyLimitExceeded", "domain": "usageLimits"}]}}), search_max_retries=0)
    with pytest.raises(ProviderRateLimitError):
        g2.search("q")
    g3, _, _ = google(lambda req, n: Resp(403, {"error": {"code": 403, "message": "no", "errors": [{"reason": "forbidden"}]}}))
    with pytest.raises(ProviderAuthError) as e:
        g3.search("q")
    assert "SECRET" not in e.value.message


def test_google_retries_5xx_and_honours_retry_after():
    g, seen, sleeps = google(lambda req, n: Resp(503, headers={"retry-after": "3"}) if n < 3 else Resp(200, {"items": []}))
    assert g.search("q") == [] and len(seen) == 3 and sleeps == [3.0, 3.0]


def test_search_calls_are_recorded_without_polluting_llm_totals():
    p, _, _ = tavily(lambda req, n: Resp(200, OK_BODY))
    with usage.collect() as calls:
        p.search("q")
    assert [c.kind for c in calls] == ["search"] and calls[0].ok
    assert usage.summarize(calls)["llm_calls"] == 0


def test_missing_keys_still_raise_configuration_error():
    with pytest.raises(ProviderConfigurationError):
        TavilySearchProvider(settings(tavily_api_key=""))
    with pytest.raises(ProviderConfigurationError):
        GoogleSearchProvider(settings(google_search_engine_id=""))


# ------------------------------------------------------------------------ classification
OFFICIAL = ["gov.in", "nic.in"]


@pytest.mark.parametrize("url,company,expected", [
    ("https://consumerhelpline.gov.in/x", "Acme", "official"),
    ("https://www.meity.nic.in/p", "Acme", "official"),
    ("https://www.acme.com/returns", "Acme Electronics Pvt Ltd", "company_site"),
    ("https://support.acmeelectronics.co.in/p", "Acme Electronics Pvt Ltd", "company_site"),
    ("https://acme-deals.com/acme", "Acme Electronics Pvt Ltd", "secondary"),     # look-alike is not a match
    ("https://acme.reviews-site.com/acme", "Acme Electronics Pvt Ltd", "secondary"),
    ("https://notgov.in.evil.com/x", "Acme", "secondary"),
    ("https://www.xyz.com/x", "Ab", "secondary"),                                 # names under 4 chars never match
])
def test_classification(url, company, expected):
    assert sourcing.classify(url, company, OFFICIAL) == expected


def test_operator_listed_domains_are_official_including_subdomains():
    assert sourcing.classify("https://help.rbi.example/x", "Acme", ["rbi.example"]) == "official"


def test_url_validation():
    for bad in ("", "javascript:alert(1)", "ftp://x.com/a", "https://localhost/a", "not a url", "//x.com"):
        assert not sourcing.is_valid_url(bad), bad
    assert sourcing.is_valid_url("https://a.b/c")


def test_prepare_drops_blocked_and_invalid_dedupes_and_ranks_official_first():
    def r(url, score, **kw):
        return SearchResult(title="t", url=url, snippet="s", content="c", retrieved_at=NOW, confidence=score, **kw)

    raw = [r("https://news.example.org/acme", 0.99), r("https://www.acme.com/returns#top", 0.4),
           r("https://www.acme.com/returns/", 0.7), r("https://spam.com/x", 0.9), r("ftp://bad.com/x", 0.9),
           r("https://dept.gov.in/p", 0.1), r("https://pref.example.net/a", 0.2)]
    kept, notes = sourcing.prepare(raw, "Acme", official=OFFICIAL, preferred=["pref.example.net"],
                                   blocked=["spam.com"], max_age_days=730)
    assert [x.domain for x in kept] == ["dept.gov.in", "www.acme.com", "pref.example.net", "news.example.org"]
    assert [x.source_class for x in kept] == ["official", "company_site", "secondary", "secondary"]
    assert next(x for x in kept if x.domain == "www.acme.com").confidence == 0.7  # duplicate keeps best score
    assert len(notes) == 2 and any("blocked" in n for n in notes) and any("valid web address" in n for n in notes)


def test_published_date_parsing_and_staleness():
    assert sourcing.parse_published("2026-03-01").year == 2026
    assert sourcing.parse_published("2026-03-01T10:00:00Z").tzinfo is not None
    assert sourcing.parse_published("Mon, 02 Mar 2026 10:00:00 GMT").month == 3
    assert sourcing.parse_published("sometime last year") is None and sourcing.parse_published(None) is None
    old = NOW - timedelta(days=1000)
    assert sourcing.is_stale(old, NOW, 730) and not sourcing.is_stale(NOW - timedelta(days=10), NOW, 730)
    assert not sourcing.is_stale(None, NOW, 730)  # unknown date is flagged separately, never assumed old


# -------------------------------------------------------------------------- policy agent
class Canned(SearchProvider):
    name = "canned"

    def __init__(self, results=None, fail=None):
        self.results, self.fail, self.calls = results or [], fail, 0

    def search(self, query, *, company=None, max_results=5):
        self.calls += 1
        if self.fail and (self.fail == "all" or self.calls == 1):
            raise ProviderRateLimitError("quota")
        return self.results


class QuoteLLM(MockLLMProvider):
    """Quotes `quote` from result 0 as the clause."""

    def __init__(self, quote):
        super().__init__()
        self.quote = quote

    def _task_policy(self, c):
        return {"items": [{"result_index": 0, "policy_type": "return", "summary": "Returns window.",
                           "clause_excerpt": self.quote}], "conflicts_or_outdated": []}


def result(url="https://www.acme.com/returns", published="2026-03-01", content="Items may be returned within 10 days of delivery."):
    return SearchResult(title="Acme Returns", url=url, snippet=content[:60], content=content, retrieved_at=NOW,
                        confidence=0.8, published=published)


def run(search, quote="returned within 10 days of delivery"):
    return PolicyResearchAgent().run(PolicyAgentInput(profile=profile(company_name="Acme")),
                                     ctx(llm=QuoteLLM(quote), search=search))


def test_verbatim_quote_from_company_site_is_verified_with_full_attribution():
    out = run(Canned([result()]))
    f = out.findings[0]
    s = f.source
    assert s.verification_status == "verified_source" and s.source_class == "company_site"
    assert s.url == "https://www.acme.com/returns" and s.retrieved_at and s.published == "2026-03-01"
    assert s.excerpt == f.clause_excerpt and "10 days" in s.excerpt and 0 <= s.confidence <= 1
    assert any("confirm it is the company's own site" in n for n in f.notes)


def test_secondary_source_is_never_marked_verified():
    f = run(Canned([result(url="https://blog.example.org/acme-returns")])).findings[0]
    assert f.source.source_class == "secondary" and f.source.verification_status == "needs_verification"
    assert any("secondary" in n for n in f.notes)


def test_unmatched_quote_is_replaced_and_not_verified():
    f = run(Canned([result()]), quote="Returns accepted for 90 days, no questions.").findings[0]
    assert "90 days" not in f.clause_excerpt and f.source.verification_status == "needs_verification"


def test_outdated_and_undated_pages_are_flagged():
    out = run(Canned([result(published="2021-01-01")]))
    assert out.findings[0].source.verification_status == "needs_verification"
    assert any("out of date" in c for c in out.conflicts_or_outdated)
    undated = run(Canned([result(published=None)])).findings[0]
    assert any("No publication date" in n for n in undated.notes)


def test_urls_come_only_from_search_results_not_from_the_model():
    class UrlLLM(QuoteLLM):
        def _task_policy(self, c):
            d = super()._task_policy(c)
            d["items"][0]["source_url"] = "https://invented.example/fake"
            return d

    out = PolicyResearchAgent().run(PolicyAgentInput(profile=profile(company_name="Acme")),
                                    ctx(llm=UrlLLM("returned within 10 days"), search=Canned([result()])))
    assert {f.source.url for f in out.findings} == {"https://www.acme.com/returns"}
    assert "invented" not in out.model_dump_json()


def test_partial_search_failure_is_reported_not_hidden():
    out = run(Canned([result()], fail="first"))
    assert out.findings and any("failed" in w for w in out.warnings)


def test_all_searches_failing_raises_instead_of_falling_back():
    with pytest.raises(ProviderRateLimitError):
        run(Canned([result()], fail="all"))


def test_no_results_says_so_and_invents_nothing():
    out = run(Canned([]))
    assert out.findings == [] and out.sources == [] and out.verification_status == "needs_verification"
    assert any("No policy documents" in c for c in out.conflicts_or_outdated)


def test_blocked_domain_results_are_never_cited(monkeypatch):
    from app.core import config

    monkeypatch.setenv("SEARCH_BLOCKED_DOMAINS", "example.org")
    config.get_settings.cache_clear()
    try:
        out = run(Canned([result(url="https://blog.example.org/x")]))
    finally:
        monkeypatch.delenv("SEARCH_BLOCKED_DOMAINS")
        config.get_settings.cache_clear()
    assert out.findings == [] and any("blocked" in w for w in out.warnings)


def test_mock_search_remains_simulated_and_labelled():
    out = PolicyResearchAgent().run(PolicyAgentInput(profile=profile()), ctx())
    assert out.is_simulated and all(f.source.verification_status == "simulated" for f in out.findings)
    assert all(f.source.source_class == "simulated" for f in out.findings)
