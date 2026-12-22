"""Download official source documents for the knowledge base, with a checksum and *no invented provenance*.

What this does: for each entry of a ``sources.json`` that **you** wrote (doc_id, url, title, instrument, ...), fetch the
URL over HTTPS from an allow-listed government host, refuse anything else, store the bytes with their SHA-256, and write
a **draft** manifest. What it deliberately does not do: set ``last_verified_date`` or ``verified_by``. Those say that a
person compared the file with the source; the draft leaves them empty, so ``load_manifest`` rejects it until a human
fills them in. It never searches for documents, never guesses a URL and never rewrites document text.

Network policy: only ``https``; host must equal or be a subdomain of an allowed suffix (default ``gov.in``, ``nic.in``);
every redirect hop is re-checked against the same rules; size and content-type are capped.
**Not run against the live sites**: tests use a mock transport (the build environment cannot reach them).
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from app.core.errors import ValidationAppError

DEFAULT_ALLOWED = ("gov.in", "nic.in")
MAX_BYTES = 60_000_000
MAX_REDIRECTS = 4
CONTENT_TYPES = {"application/pdf": ".pdf", "text/html": ".html", "text/plain": ".txt",
                 "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx"}
REQUIRED = ("doc_id", "url", "title", "instrument", "document_type", "jurisdiction", "authority")


def host_allowed(url: str, allowed: tuple[str, ...]) -> bool:
    u = urlparse(url)
    host = (u.hostname or "").lower().rstrip(".")
    return u.scheme == "https" and bool(host) and u.username is None and any(
        host == a or host.endswith("." + a) for a in (x.lower().lstrip(".") for x in allowed))


@dataclass
class FetchResult:
    doc_id: str
    ok: bool
    file: str | None = None
    sha256: str | None = None
    bytes: int = 0
    final_url: str | None = None
    content_type: str | None = None
    error: str | None = None


@dataclass
class FetchReport:
    results: list[FetchResult] = field(default_factory=list)

    @property
    def failed(self) -> list[FetchResult]:
        return [r for r in self.results if not r.ok]


def load_sources(path: Path) -> list[dict[str, Any]]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    items = raw.get("sources", [])
    ids = []
    for it in items:
        missing = [k for k in REQUIRED if not it.get(k)]
        if missing:
            raise ValidationAppError(f"Source '{it.get('doc_id', '?')}' is missing: {', '.join(missing)}.")
        ids.append(it["doc_id"])
    if len(ids) != len(set(ids)):
        raise ValidationAppError("Duplicate doc_id in sources.")
    return items


def fetch_one(client: httpx.Client, item: dict[str, Any], out_dir: Path, allowed: tuple[str, ...]) -> FetchResult:
    doc_id, url = item["doc_id"], item["url"]
    if not host_allowed(url, allowed):
        return FetchResult(doc_id, False, error=f"Refused: {urlparse(url).hostname or 'that host'} is not an allowed "
                                                f"official host ({', '.join(allowed)}) or the URL is not https.")
    hops = 0
    while True:
        try:
            with client.stream("GET", url, follow_redirects=False, headers={"Accept": "application/pdf,text/html,text/plain"}) as r:
                if r.is_redirect:
                    hops += 1
                    nxt = str(httpx.URL(url).join(r.headers.get("location", "")))
                    if hops > MAX_REDIRECTS or not host_allowed(nxt, allowed):
                        return FetchResult(doc_id, False, error="Refused: the redirect leaves the allowed official hosts "
                                                                "or loops.")
                    url = nxt
                    continue
                if r.status_code != 200:
                    return FetchResult(doc_id, False, final_url=url, error=f"HTTP {r.status_code}.")
                ctype = r.headers.get("content-type", "").split(";")[0].strip().lower()
                if ctype not in CONTENT_TYPES:
                    return FetchResult(doc_id, False, final_url=url, content_type=ctype,
                                       error=f"Unsupported content type '{ctype or 'unknown'}'.")
                buf = bytearray()
                for chunk in r.iter_bytes():
                    buf.extend(chunk)
                    if len(buf) > MAX_BYTES:
                        return FetchResult(doc_id, False, final_url=url, error="Refused: the file is over the size limit.")
        except httpx.HTTPError as exc:
            return FetchResult(doc_id, False, error=f"Request failed ({type(exc).__name__}).")
        break
    if ctype == "application/pdf" and not bytes(buf[:1024]).lstrip().startswith(b"%PDF-"):
        return FetchResult(doc_id, False, final_url=url, content_type=ctype, error="Not a PDF despite its content type.")
    if not buf:
        return FetchResult(doc_id, False, final_url=url, error="The response was empty.")
    name = f"{doc_id}{CONTENT_TYPES[ctype]}"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / name).write_bytes(bytes(buf))
    return FetchResult(doc_id, True, file=name, sha256=hashlib.sha256(buf).hexdigest(), bytes=len(buf), final_url=url,
                       content_type=ctype)


def fetch_all(items: list[dict[str, Any]], out_dir: Path, *, allowed: tuple[str, ...] = DEFAULT_ALLOWED,
              client: httpx.Client | None = None) -> FetchReport:
    own = client is None
    client = client or httpx.Client(timeout=60.0, headers={"User-Agent": "ResolveAI-source-fetch/1.0"})
    try:
        report = FetchReport([fetch_one(client, it, out_dir, allowed) for it in items])
    finally:
        if own:
            client.close()
    fetched_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    by_id = {r.doc_id: r for r in report.results}
    draft = []
    for it in items:
        r = by_id[it["doc_id"]]
        if not r.ok:
            continue
        entry = {k: v for k, v in it.items() if k != "url"}
        entry.update(file=r.file, source_url=it["url"], publication_date=it.get("publication_date"),
                     categories=it.get("categories", ["all"]), ecommerce_only=it.get("ecommerce_only", False),
                     last_verified_date=None, verified_by=None)  # a person must compare the file and fill these
        entry["_fetch"] = {"sha256": r.sha256, "bytes": r.bytes, "final_url": r.final_url, "fetched_at": fetched_at}
        draft.append(entry)
    (out_dir / "manifest.draft.json").write_text(json.dumps({"documents": draft}, indent=2, ensure_ascii=False))
    (out_dir / "fetch_report.json").write_text(json.dumps(
        {"fetched_at": fetched_at, "results": [r.__dict__ for r in report.results]}, indent=2))
    return report
