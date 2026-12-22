"""Hybrid reranking, official-source fetcher and the richer evaluation framework. No network."""
import hashlib
import json
from datetime import date

import httpx
import pytest

from app.core.config import Settings
from app.core.errors import ValidationAppError
from app.integrations.base import EmbeddingProvider, VectorHit, VectorStore
from app.rag import rerank
from app.rag.evaluate import EvalCase, compare
from app.rag.fetch import fetch_all, host_allowed, load_sources
from app.rag.retrieve import Retriever


# ------------------------------------------------------------------------------ BM25 / fusion
def test_bm25_prefers_exact_terms_and_handles_plurals_and_empty_input():
    docs = ["refund of the purchase price", "marketplace operator duties and grievance officer", "unrelated astronomy text"]
    s = rerank.bm25("grievance officer duties", docs)
    assert s[1] > s[0] and s[1] > s[2] and s[2] == 0
    assert rerank.bm25("refunds", docs)[0] > 0  # plural query matches singular text
    assert rerank.bm25("", docs) == [0.0, 0.0, 0.0] and rerank.bm25("x", []) == []


def test_fusion_keeps_vector_order_when_lexical_is_silent_and_respects_weight():
    assert rerank.fuse(3, [0, 0, 0]) == [0, 1, 2]
    assert rerank.fuse(3, [0, 0, 5], weight=1.0)[0] == 2          # lexical only
    assert rerank.fuse(3, [0, 0, 5], weight=0.0) == [0, 1, 2]     # vector only
    assert rerank.fuse(3, [0, 0, 5], weight=0.5)[0] in (0, 2)
    with pytest.raises(ValueError):
        rerank.fuse(2, [1, 1], weight=1.5)


class FixedEmb(EmbeddingProvider):
    name, is_simulated, dimension = "fixed", False, 2

    def embed(self, texts):
        return [[1.0, 0.0] for _ in texts]


class FixedStore(VectorStore):
    """Returns the given payloads in the given (vector) order, whatever the query."""
    name, is_simulated = "fixed", False

    def __init__(self, texts):
        self.texts = texts

    def upsert(self, c, items): ...
    def delete(self, c, f): ...
    def count(self, c):
        return len(self.texts)

    def query(self, c, vector, *, top_k=5, filters=None):
        out = []
        for i, t in enumerate(self.texts[:top_k]):
            out.append(VectorHit(id=f"d{i}", score=0.9 - 0.05 * i, payload={
                "chunk_id": f"doc{i}:0:x", "text": t, "title": "T", "instrument": "I", "source_url": "https://x.gov.in/a",
                "document_type": "statute", "jurisdiction": "IN", "authority": "official", "section_ref": None, "page": 1,
                "publication_date": None, "last_verified_date": date(2026, 1, 1).isoformat(), "categories": ["all"],
                "ecommerce_only": False}))
        return out


TEXTS = ["general rules about payments and prices", "interest on delayed refund payments", "grievance officer must acknowledge "
         "a complaint within forty eight hours", "definitions of terms"]


def test_retriever_reranks_only_the_candidate_pool_and_keeps_vector_scores():
    plain = Retriever(FixedEmb(), FixedStore(TEXTS), collection="c")
    hyb = Retriever(FixedEmb(), FixedStore(TEXTS), collection="c", rerank="lexical", rerank_weight=0.9)
    q = "grievance officer acknowledge complaint"
    assert plain.search(q, top_k=2)[0].chunk_id.startswith("doc0")
    top = hyb.search(q, top_k=2)
    assert top[0].chunk_id.startswith("doc2") and len(top) == 2
    assert top[0].score == pytest.approx(0.8)  # the reported score is still the vector similarity, not a fused number
    assert {p.chunk_id for p in top} <= {f"doc{i}:0:x" for i in range(4)}  # never invents a passage


def test_rerank_setting_validation():
    with pytest.raises(ValueError):
        Retriever(FixedEmb(), FixedStore([]), collection="c", rerank="llm")
    with pytest.raises(ValueError):
        Settings(_env_file=None, rag_rerank="neural")
    with pytest.raises(ValueError):
        Settings(_env_file=None, rag_rerank_weight=2)


# ------------------------------------------------------------------------------ evaluation
def test_evaluation_details_precision_forbidden_and_compare():
    plain = Retriever(FixedEmb(), FixedStore(TEXTS), collection="c")
    hyb = Retriever(FixedEmb(), FixedStore(TEXTS), collection="c", rerank="lexical", rerank_weight=0.9)
    q = "grievance officer acknowledge complaint"
    cases = [EvalCase(query=q, expect_doc_id="doc2"), EvalCase(query=q, forbid_doc_id="doc1")]
    reps = compare({"none": plain, "lexical": hyb}, cases, k=2)
    assert reps["none"].cases[0].rank is None and reps["lexical"].cases[0].rank == 1
    assert reps["lexical"].mrr > reps["none"].mrr and reps["lexical"].hit_at_k == 1.0
    assert reps["none"].cases[1].forbidden_hit is True and reps["none"].misses == [q, q]
    assert reps["lexical"].cases[1].forbidden_hit is False and reps["lexical"].cases[1].ok
    d = reps["lexical"].as_dict()
    assert d["k"] == 2 and d["cases"][0]["returned"][0].startswith("doc2")


# ------------------------------------------------------------------------------ fetcher
ITEM = {"doc_id": "act-1", "url": "https://consumeraffairs.nic.in/files/act.pdf", "title": "Act", "instrument": "The Act",
        "document_type": "statute", "jurisdiction": "IN", "authority": "official"}
PDF = b"%PDF-1.7\n" + b"x" * 200


def client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_allowlist_rules():
    ok = ("gov.in", "nic.in")
    assert host_allowed("https://consumeraffairs.nic.in/a", ok) and host_allowed("https://gov.in/a", ok)
    assert not host_allowed("http://consumeraffairs.nic.in/a", ok)          # not https
    assert not host_allowed("https://evilgov.in/a", ok)                    # suffix must be a whole label
    assert not host_allowed("https://nic.in.evil.com/a", ok)
    assert not host_allowed("https://user:pw@nic.in/a", ok)
    assert not host_allowed("https://example.com/a", ok)


def test_fetch_stores_bytes_with_sha256_and_a_draft_manifest_without_verification(tmp_path):
    c = client(lambda r: httpx.Response(200, content=PDF, headers={"content-type": "application/pdf"}))
    rep = fetch_all([ITEM], tmp_path, client=c)
    r = rep.results[0]
    assert r.ok and r.sha256 == hashlib.sha256(PDF).hexdigest() and (tmp_path / "act-1.pdf").read_bytes() == PDF
    draft = json.loads((tmp_path / "manifest.draft.json").read_text())["documents"][0]
    assert draft["last_verified_date"] is None and draft["verified_by"] is None and draft["source_url"] == ITEM["url"]
    assert draft["_fetch"]["sha256"] == r.sha256
    from app.rag.ingest import load_manifest

    with pytest.raises(Exception):  # unverified drafts cannot be ingested until a person fills the verification fields
        load_manifest(tmp_path / "manifest.draft.json")


def test_fetch_refuses_disallowed_hosts_wrong_types_and_off_site_redirects(tmp_path):
    seen = []
    c = client(lambda r: seen.append(r) or httpx.Response(200, content=PDF, headers={"content-type": "application/pdf"}))
    bad = {**ITEM, "doc_id": "bad", "url": "https://example.com/x.pdf"}
    rep = fetch_all([bad], tmp_path, client=c)
    assert not rep.results[0].ok and not seen and "not an allowed" in rep.results[0].error

    c = client(lambda r: httpx.Response(200, content=b"<script>", headers={"content-type": "application/javascript"}))
    assert "Unsupported content type" in fetch_all([ITEM], tmp_path, client=c).results[0].error

    c = client(lambda r: httpx.Response(302, headers={"location": "https://evil.example.com/x.pdf"}))
    assert "redirect leaves" in fetch_all([ITEM], tmp_path, client=c).results[0].error

    c = client(lambda r: httpx.Response(200, content=b"not a pdf at all", headers={"content-type": "application/pdf"}))
    assert "Not a PDF" in fetch_all([ITEM], tmp_path, client=c).results[0].error

    c = client(lambda r: httpx.Response(404))
    assert fetch_all([ITEM], tmp_path, client=c).results[0].error == "HTTP 404."
    assert json.loads((tmp_path / "manifest.draft.json").read_text())["documents"] == []  # nothing drafted for failures


def test_fetch_follows_allowed_redirects_only(tmp_path):
    def h(r):
        if r.url.path == "/files/act.pdf":
            return httpx.Response(301, headers={"location": "/new/act.pdf"})
        return httpx.Response(200, content=PDF, headers={"content-type": "application/pdf; charset=binary"})

    r = fetch_all([ITEM], tmp_path, client=client(h)).results[0]
    assert r.ok and r.final_url.endswith("/new/act.pdf")


def test_network_errors_do_not_leak_urls(tmp_path):
    def boom(r):
        raise httpx.ConnectError("boom https://secret/?k=1")

    r = fetch_all([ITEM], tmp_path, client=client(boom)).results[0]
    assert not r.ok and "secret" not in r.error and "ConnectError" in r.error


def test_sources_file_validation(tmp_path):
    f = tmp_path / "s.json"
    f.write_text(json.dumps({"sources": [{"doc_id": "a", "url": "https://x.gov.in"}]}))
    with pytest.raises(ValidationAppError, match="missing"):
        load_sources(f)
    f.write_text(json.dumps({"sources": [ITEM, ITEM]}))
    with pytest.raises(ValidationAppError, match="Duplicate"):
        load_sources(f)
    f.write_text(json.dumps({"sources": [ITEM]}))
    assert load_sources(f)[0]["doc_id"] == "act-1"


def test_example_sources_file_is_valid_json_and_contains_no_real_url():
    from pathlib import Path

    p = Path(__file__).resolve().parents[2] / "knowledge" / "sources.example.json"
    items = load_sources(p)
    assert items[0]["url"].startswith("https://example.invalid/")
