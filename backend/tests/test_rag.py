"""Stage 5: ingestion, chunking, retrieval, citations, evaluation and the real-mode Rights agent.

The corpus below is a FICTIONAL test fixture ("Widget Act"), not legal content. Embeddings are a deterministic
hashing model flagged as non-simulated so the real code path runs; real embedding quality is not measured here.
"""

import json
from datetime import date, timedelta

import pytest
from pydantic import ValidationError

from app.agents.rights import ConsumerRightsAgent
from app.agents.schemas import RightsAgentInput, PolicyResearch
from app.core.errors import ValidationAppError
from app.integrations.mock.llm import MockLLMProvider
from app.integrations.mock.vector import InMemoryVectorStore, MockEmbeddingProvider
from app.rag.chunking import chunk_document
from app.rag.evaluate import EvalCase, evaluate
from app.rag.ingest import ingest_document, load_manifest, read_pages
from app.rag.models import DocumentMeta
from app.rag.retrieve import Retriever, build_context, check_citations
from tests.test_agents import ctx, profile

TODAY = date(2026, 6, 1)
COL = "test_docs"


class RealishEmbeddings(MockEmbeddingProvider):
    name = "test-embed"
    is_simulated = False


def meta(doc_id="widget-act", **kw):
    base = dict(doc_id=doc_id, title="Fictional Widget Protection Act (TEST FIXTURE)",
                instrument="Fictional Widget Protection Act", source_url="https://example.invalid/widget-act",
                document_type="statute", jurisdiction="IN", authority="official", publication_date=date(2020, 1, 1),
                last_verified_date=TODAY - timedelta(days=30), verified_by="Test Reviewer",
                categories=["all"], ecommerce_only=False)
    base.update(kw)
    return DocumentMeta(**base)


ACT = [(1, "Section 1 Short title\n\nThis Act may be cited as the Fictional Widget Protection Act."),
       (2, "Section 5 Refund for defective widgets\n\nA buyer of a defective widget may request a refund of the "
           "purchase price from the seller. The seller must respond to the refund request in writing.\n\n"
           "Section 6 Warranty claims\n\nA widget warranty covers manufacturing faults only.")]
RULES = [(1, "Rule 4 Marketplace duties\n\nA marketplace operator must display seller contact details and handle "
             "grievances about marketplace listings.")]
GUIDE = [(1, "Guidance on gadget refunds in another place. Refund requests for defective gadgets should be answered.")]


@pytest.fixture
def kb():
    emb, store = RealishEmbeddings(), InMemoryVectorStore()
    ingest_document(meta(), ACT, emb, store, collection=COL)
    ingest_document(meta("widget-ecom", title="Fictional Marketplace Rules (TEST FIXTURE)",
                         instrument="Fictional Marketplace Rules", document_type="rules", ecommerce_only=True,
                         categories=["refund_denied", "delayed_delivery"]), RULES, emb, store, collection=COL)
    ingest_document(meta("other-guide", title="Gadget refund guide (TEST FIXTURE)", instrument="Gadget guide",
                         jurisdiction="XX", authority="secondary", document_type="guideline"),
                    GUIDE, emb, store, collection=COL)
    return emb, store, Retriever(emb, store, collection=COL)


# ----------------------------------------------------------------------------- chunking
def test_chunks_keep_page_and_section_and_never_mix_sections():
    chunks = chunk_document("d", ACT)
    secs = [(c.section_ref, c.page) for c in chunks]
    assert secs == [("Section 1", 1), ("Section 5", 2), ("Section 6", 2)]
    assert all("Section 6" not in c.text for c in chunks if c.section_ref == "Section 5")


def test_section_refs_are_never_invented():
    chunks = chunk_document("d", [(None, "Plain prose with no headings at all. " * 5)])
    assert chunks and all(c.section_ref is None for c in chunks)
    # a reference mentioned inside a sentence is not a heading
    c = chunk_document("d", [(1, "Buyers may rely on Section 99 of another law when disputes arise.")])[0]
    assert c.section_ref is None


def test_chunk_size_overlap_and_determinism():
    text = "Section 9 Long\n\n" + " ".join(f"Sentence number {i} about widgets and refunds." for i in range(120))
    a = chunk_document("d", [(1, text)], max_chars=400, overlap=60)
    b = chunk_document("d", [(1, text)], max_chars=400, overlap=60)
    assert len(a) > 5 and all(len(c.text) <= 400 for c in a) and [c.chunk_id for c in a] == [c.chunk_id for c in b]
    assert all(c.section_ref == "Section 9" for c in a)
    assert len({c.chunk_id for c in a}) == len(a)
    first_tail = a[0].text.split()[-3:]
    assert " ".join(first_tail) in a[1].text  # overlap carried into the next chunk


def test_run_on_text_without_sentence_breaks_is_still_split():
    chunks = chunk_document("d", [(1, "word " * 1000)], max_chars=300, overlap=0)
    assert len(chunks) > 10 and all(len(c.text) <= 300 for c in chunks)


def test_empty_pages_give_no_chunks():
    assert chunk_document("d", [(1, "   \n\n  ")]) == []
    with pytest.raises(ValueError):
        chunk_document("d", ACT, max_chars=50)


# ----------------------------------------------------------------------------- metadata / ingest
def test_metadata_requires_real_provenance():
    for bad in (dict(source_url="not a url"), dict(verified_by=""), dict(document_type="blog"), dict(doc_id="Bad Id!"),
                dict(categories=[]), dict(authority="trusted")):
        with pytest.raises(ValidationError):
            meta(**bad)
    with pytest.raises(ValidationError):
        DocumentMeta.model_validate({k: v for k, v in meta().model_dump().items() if k != "last_verified_date"})


def test_every_chunk_payload_carries_full_provenance(kb):
    _, store, _ = kb
    payloads = [p for _, p in store._data[COL].values()]
    assert payloads
    for p in payloads:
        for key in ("title", "source_url", "publication_date", "last_verified_date", "document_type",
                    "jurisdiction", "section_ref", "page", "text", "authority", "verified_by"):
            assert key in p
    assert any(p["section_ref"] == "Section 5" and p["page"] == 2 for p in payloads)


def test_ingest_refuses_mock_embeddings_and_empty_documents():
    with pytest.raises(ValidationAppError, match="mock embedding"):
        ingest_document(meta(), ACT, MockEmbeddingProvider(), InMemoryVectorStore(), collection=COL)
    with pytest.raises(ValidationAppError, match="no text"):
        ingest_document(meta(), [(1, " ")], RealishEmbeddings(), InMemoryVectorStore(), collection=COL)


def test_reingest_replaces_instead_of_duplicating(kb):
    emb, store, _ = kb
    before = store.count(COL)
    r = ingest_document(meta(), ACT, emb, store, collection=COL)
    assert store.count(COL) == before and r.replaced
    shorter = ACT[:1]
    ingest_document(meta(), shorter, emb, store, collection=COL)
    assert store.count(COL) < before  # stale chunks of the old version are gone


def test_read_pages_and_manifest_safety(tmp_path):
    (tmp_path / "a.txt").write_text("Section 1 Hello\n\nBody text here.", encoding="utf-8")
    (tmp_path / "b.docx").write_text("x")
    assert read_pages(tmp_path / "a.txt")[0][1].startswith("Section 1")
    with pytest.raises(ValidationAppError, match="Unsupported"):
        read_pages(tmp_path / "b.docx")
    m = meta().model_dump(mode="json")
    (tmp_path / "manifest.json").write_text(json.dumps({"documents": [{**m, "file": "a.txt"}]}))
    docs = load_manifest(tmp_path / "manifest.json")
    assert docs[0][0].doc_id == "widget-act" and docs[0][1].name == "a.txt"
    (tmp_path / "manifest.json").write_text(json.dumps({"documents": [{**m, "file": "../../etc/passwd"}]}))
    with pytest.raises(ValidationAppError, match="outside|does not exist"):
        load_manifest(tmp_path / "manifest.json")
    (tmp_path / "manifest.json").write_text(json.dumps({"documents": [{**m, "file": "a.txt"}, {**m, "file": "a.txt"}]}))
    with pytest.raises(ValidationAppError, match="Duplicate"):
        load_manifest(tmp_path / "manifest.json")


def test_scanned_pdf_without_text_is_rejected(tmp_path):
    import pymupdf as fitz

    doc = fitz.open()
    doc.new_page()
    doc.save(tmp_path / "blank.pdf")
    with pytest.raises(ValidationAppError, match="no text layer"):
        read_pages(tmp_path / "blank.pdf")


def test_pdf_pages_are_numbered(tmp_path):
    import pymupdf as fitz

    doc = fitz.open()
    for t in ("Section 1 First page text.", "Section 2 Second page text."):
        doc.new_page().insert_text((72, 72), t)
    doc.save(tmp_path / "two.pdf")
    pages = read_pages(tmp_path / "two.pdf")
    assert [p for p, _ in pages] == [1, 2] and "Second page" in pages[1][1]


# ---------------------------------------------------------------------------- retrieval
def test_relevant_passage_ranks_first_with_a_full_citation(kb):
    _, _, r = kb
    top = r.search("buyer wants refund for a defective widget from the seller", top_k=3)[0]
    assert top.section_ref == "Section 5" and top.page == 2 and top.chunk_id.startswith("widget-act:")
    assert top.source_url == "https://example.invalid/widget-act" and top.last_verified_date
    assert top.citation == "Fictional Widget Protection Act, Section 5, p. 2"


def test_metadata_filters(kb):
    _, _, r = kb
    q = "refund request for defective item"
    assert {p.jurisdiction for p in r.search(q, jurisdiction="IN")} == {"IN"}
    assert {p.jurisdiction for p in r.search(q, jurisdiction="XX")} == {"XX"}
    assert {p.document_type for p in r.search(q, document_types=["rules"])} == {"rules"}
    assert {p.authority for p in r.search(q, authority="secondary")} == {"secondary"}
    non_ecom = r.search("marketplace seller grievance", is_ecommerce=False)
    assert all(not p.ecommerce_only for p in non_ecom)
    assert any(p.ecommerce_only for p in r.search("marketplace seller grievance", is_ecommerce=True))


def test_category_filter_includes_all_and_excludes_other_categories(kb):
    _, _, r = kb
    cats = lambda c: {p.chunk_id.split(":")[0] for p in r.search("marketplace refund widget", categories=[c], top_k=20)}  # noqa: E731
    assert "widget-ecom" in cats("refund_denied") and "widget-ecom" not in cats("subscription_dispute")
    assert "widget-act" in cats("subscription_dispute")  # categories=['all']


def test_missing_documents_and_blank_queries_return_nothing():
    r = Retriever(RealishEmbeddings(), InMemoryVectorStore(), collection="empty")
    assert r.search("anything") == [] and r.search("   ") == []


def test_min_score_floor(kb):
    _, _, r = kb
    assert r.search("zzz qqq unrelated words", min_score=0.9) == []
    assert r.search("refund defective widget", min_score=0.0)


def test_point_without_provenance_is_never_returned():
    emb, store = RealishEmbeddings(), InMemoryVectorStore()
    store.upsert(COL, [("x", emb.embed(["refund widget"])[0], {"text": "orphan text", "chunk_id": "x"})])
    assert Retriever(emb, store, collection=COL).search("refund widget") == []


def test_context_is_numbered_and_budgeted_and_citations_checked(kb):
    _, _, r = kb
    passages = r.search("refund defective widget", top_k=3)
    ctx_text, used = build_context(passages, max_chars=10_000)
    assert ctx_text.startswith("[1] ") and f"[{len(used)}]" in ctx_text
    _, one = build_context(passages, max_chars=50)
    assert len(one) == 1  # always at least one, never over-budget beyond the first
    assert check_citations("See [1] and [2].", passages) == []
    assert check_citations(f"See [{len(passages) + 3}].", passages)
    assert check_citations("No markers here.", passages)


# ------------------------------------------------------------------------------ evaluation
def test_evaluation_reports_hit_rate_and_mrr(kb):
    _, _, r = kb
    cases = [EvalCase(query="refund for a defective widget from the seller", expect_doc_id="widget-act",
                      expect_section="Section 5"),
             EvalCase(query="marketplace operator must display seller contact details", expect_doc_id="widget-ecom"),
             EvalCase(query="completely unrelated astronomy question about nebulae", expect_doc_id="widget-act",
                      expect_section="Section 6")]
    rep = evaluate(r, cases, k=3)
    assert rep.total == 3 and 0.66 <= rep.hit_at_k <= 1.0 and rep.mrr > 0.5
    assert evaluate(r, [], k=3).total == 0
    wrong = evaluate(r, [EvalCase(query="refund widget", expect_doc_id="no-such-doc")], k=3)
    assert wrong.hit_at_k == 0 and wrong.misses == ["refund widget"]


# --------------------------------------------------------------------- Rights agent (real path)
class PickLLM(MockLLMProvider):
    """Selects the given kb_ids (plus one it invents) for the rights task."""

    def __init__(self, pick=lambda c: [c["kb_id"] for c in c["candidates"]], invent=True):
        super().__init__()
        self.pick, self.invent, self.seen = pick, invent, None

    def _task_rights(self, c):
        self.seen = c
        ids = self.pick(c) + (["widget-act:99:deadbeef", "cpa-2-47"] if self.invent else [])
        return {"items": [{"kb_id": i, "why_it_may_apply": "May relate to the refund dispute.",
                           "limitations": "Applies only on the facts."} for i in ids], "uncertainties": []}


def rights(llm, emb, store, **pk):
    p = profile(**pk)
    agent_ctx = ctx(llm=llm)
    agent_ctx.embeddings, agent_ctx.vector_store = emb, store
    agent_ctx.today = TODAY
    return ConsumerRightsAgent().run(RightsAgentInput(profile=p, policy=PolicyResearch()), agent_ctx)


@pytest.fixture(autouse=True)
def _rag_settings(monkeypatch):
    from app.core import config

    monkeypatch.setenv("RAG_COLLECTION", COL)
    config.get_settings.cache_clear()
    yield
    config.get_settings.cache_clear()


def test_real_path_cites_only_retrieved_passages_with_verbatim_excerpts(kb):
    emb, store, _ = kb
    out = rights(PickLLM(), emb, store)
    assert out.findings
    ids = {f.kb_id for f in out.findings}
    assert "widget-act:99:deadbeef" not in ids and "cpa-2-47" not in ids  # invented ids dropped
    stored = {p["chunk_id"]: p for _, p in store._data[COL].values()}
    for f in out.findings:
        assert f.excerpt == stored[f.kb_id]["text"]                       # verbatim, not paraphrased
        assert f.source.url == stored[f.kb_id]["source_url"] and f.page == stored[f.kb_id]["page"]
        assert f.provision.startswith(stored[f.kb_id]["instrument"])


def test_real_path_never_uses_the_hand_written_demo_table(kb):
    emb, store, _ = kb
    llm = PickLLM(invent=False)
    out = rights(llm, emb, store)
    assert not any(f.kb_id.startswith("cpa-") or f.kb_id.startswith("ecom-") for f in out.findings)
    assert all(not c["kb_id"].startswith("cpa-") for c in llm.seen["candidates"])
    assert "Consumer Protection Act, 2019" not in json.dumps([f.model_dump(mode="json") for f in out.findings])


def test_empty_knowledge_base_suggests_nothing_and_says_so():
    llm = PickLLM()
    out = rights(llm, RealishEmbeddings(), InMemoryVectorStore())
    assert out.findings == [] and "knowledge/README.md" in out.uncertainties[0] and llm.seen is None


def test_verification_status_follows_authority_and_freshness(kb):
    emb, store, _ = kb
    out = rights(PickLLM(invent=False), emb, store, category="refund_denied")
    by_doc = {f.kb_id.split(":")[0]: f for f in out.findings}
    assert by_doc["widget-act"].verification_status == "verified_source" and not by_doc["widget-act"].notes
    # a stale verification date downgrades to needs_verification with a note
    emb2, store2 = RealishEmbeddings(), InMemoryVectorStore()
    ingest_document(meta(last_verified_date=TODAY - timedelta(days=900)), ACT, emb2, store2, collection=COL)
    f = rights(PickLLM(invent=False), emb2, store2).findings[0]
    assert f.verification_status == "needs_verification" and any("last verified 900 days ago" in n for n in f.notes)
    # a secondary publication is never marked verified
    emb3, store3 = RealishEmbeddings(), InMemoryVectorStore()
    ingest_document(meta(authority="secondary"), ACT, emb3, store3, collection=COL)
    g = rights(PickLLM(invent=False), emb3, store3).findings[0]
    assert g.verification_status == "needs_verification" and any("not an official" in n for n in g.notes)


def test_jurisdiction_filter_keeps_foreign_documents_out(kb):
    emb, store, _ = kb
    llm = PickLLM(invent=False)
    rights(llm, emb, store)
    assert all(not c["kb_id"].startswith("other-guide") for c in llm.seen["candidates"])


def test_mock_path_still_uses_the_labelled_demo_table():
    from app.integrations.mock.vector import InMemoryVectorStore as Mem

    p = profile()
    c = ctx()
    c.vector_store = Mem()
    out = ConsumerRightsAgent().run(RightsAgentInput(profile=p, policy=PolicyResearch()), c)
    assert out.findings and all(f.verification_status == "needs_verification" and f.excerpt is None
                                for f in out.findings)
