"""Source classification, URL hygiene, ranking and freshness for web-search results.

Nothing here talks to the network and nothing is invented: every output is derived from the URL and the fields the
search provider returned. The classes mean:

* ``official``     - a government domain (``gov.in``, ``nic.in``) or a domain the operator listed in
                     ``SEARCH_OFFICIAL_DOMAINS``.
* ``company_site`` - the host's registrable name equals the company name (``acme.com``, ``support.acme.in``). This is
                     a *heuristic*: a look-alike domain would match too, so findings from it still say "confirm".
* ``secondary``    - anything else (news, blogs, aggregators, review sites).
* ``simulated``    - mock-mode data.
"""

import re
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Literal
from urllib.parse import urlparse

SourceClass = Literal["official", "company_site", "secondary", "simulated"]

# Two-level public suffixes common for Indian company sites; enough to find the registrable label without a PSL file.
_SECOND_LEVEL = {"co", "com", "org", "net", "gov", "nic", "ac", "edu", "in"}


def csv_domains(value: str) -> list[str]:
    return [d.strip().lower().lstrip(".") for d in (value or "").split(",") if d.strip()]


def host_of(url: str) -> str:
    try:
        return (urlparse(url).hostname or "").lower().rstrip(".")
    except ValueError:
        return ""


def is_valid_url(url: str) -> bool:
    """Only absolute http(s) URLs with a dotted host are accepted as a citable source."""
    try:
        p = urlparse(url or "")
    except ValueError:
        return False
    return p.scheme in ("http", "https") and "." in (p.hostname or "")


def host_matches(host: str, domain: str) -> bool:
    return host == domain or host.endswith("." + domain)


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def registrable_label(host: str) -> str:
    parts = host.split(".")
    while len(parts) > 2 and parts[-2] in _SECOND_LEVEL:
        parts = parts[:-1]
    return parts[-2] if len(parts) >= 2 else (parts[0] if parts else "")


def classify(url: str, company: str | None, official_domains: list[str]) -> SourceClass:
    host = host_of(url)
    if not host:
        return "secondary"
    if any(host_matches(host, d) for d in official_domains):
        return "official"
    label = registrable_label(host)
    # Candidate brand names: the whole name minus legal suffixes ("Acme Electronics Pvt Ltd" -> acmeelectronics) and
    # its first word ("acme"). Exact label equality only, so "acme-deals.com" or "acme.reviews-site.com" never match.
    full = re.sub(r"(privatelimited|pvtltd|limited|ltd|pvt|llp|inc)$", "", _slug(company or ""))
    words = re.findall(r"[a-z0-9]+", (company or "").lower())
    candidates = {c for c in (full, words[0] if words else "") if len(c) >= 4}
    if label in candidates:
        return "company_site"
    return "secondary"


def parse_published(value: str | None) -> datetime | None:
    """Best-effort parse of a provider's publication date. Returns None rather than guessing."""
    if not value:
        return None
    v = value.strip()
    try:
        d = datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        try:
            d = parsedate_to_datetime(v)
        except (TypeError, ValueError):
            return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def is_stale(published: datetime | None, now: datetime, max_age_days: int) -> bool:
    return published is not None and max_age_days > 0 and now - published > timedelta(days=max_age_days)


def rank_key(source_class: SourceClass, host: str, preferred: list[str], score: float) -> tuple:
    """Sort key (ascending): official first, then company site, preferred domains next, then relevance."""
    order = {"official": 0, "company_site": 1, "secondary": 2, "simulated": 3}[source_class]
    pref = 0 if any(host_matches(host, d) for d in preferred) else 1
    return (order, pref, -score)


def prepare(results, company: str | None, *, official: list[str], preferred: list[str], blocked: list[str],
            max_age_days: int, now: datetime | None = None):
    """Clean, classify and rank raw provider results. Returns ``(kept, notes)``.

    Dropped, with a note for the user: results without a valid http(s) URL, and results from blocked domains.
    Duplicates (same URL ignoring fragment and trailing slash) are merged keeping the higher relevance score.
    """
    now = now or datetime.now(timezone.utc)
    notes: list[str] = []
    best: dict[str, object] = {}
    dropped_url = dropped_blocked = 0
    for r in results:
        if r.is_simulated:
            r.source_class, r.domain = "simulated", host_of(r.url)
            best.setdefault(r.url, r)
            continue
        if not is_valid_url(r.url):
            dropped_url += 1
            continue
        host = host_of(r.url)
        if any(host_matches(host, d) for d in blocked):
            dropped_blocked += 1
            continue
        r.domain, r.source_class = host, classify(r.url, company, official)
        key = r.url.split("#")[0].rstrip("/")
        if key not in best or r.confidence > best[key].confidence:
            best[key] = r
    if dropped_url:
        notes.append(f"{dropped_url} search result(s) without a valid web address were ignored.")
    if dropped_blocked:
        notes.append(f"{dropped_blocked} search result(s) from blocked domains were ignored.")
    kept = sorted(best.values(), key=lambda r: rank_key(r.source_class, r.domain, preferred, r.confidence))
    return kept, notes
