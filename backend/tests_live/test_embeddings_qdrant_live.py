"""Embedding endpoint and Qdrant. The Qdrant tests need no paid key; they create and remove one throwaway collection."""

import os
import uuid

import pytest

from app.core.errors import ProviderBadRequestError

from .conftest import require
from .helpers import cosine


def test_embeddings_have_a_stable_dimension_and_reflect_meaning(settings):
    from app.integrations.real.vector import OpenAICompatibleEmbeddingProvider

    require(EMBEDDING_API_KEY=settings.embedding_api_key, EMBEDDING_BASE_URL=settings.embedding_base_url,
            EMBEDDING_MODEL=settings.embedding_model)
    emb = OpenAICompatibleEmbeddingProvider(settings)
    refund, repay, weather = emb.embed([
        "The seller must refund the consumer for a defective product.",
        "A defective item has to be paid back to the buyer by the shop.",
        "Tomorrow will be sunny with light winds along the coast.",
    ])
    assert len(refund) == len(repay) == len(weather) > 0
    assert cosine(refund, repay) > cosine(refund, weather), "paraphrases should be closer than unrelated text"
    # Re-embedding is stable in size, which the Qdrant collection depends on.
    assert len(emb.embed(["another sentence"])[0]) == len(refund)


@pytest.fixture
def qdrant(settings):
    # Explicit opt-in: the default QDRANT_URL (localhost) is not evidence that a Qdrant is meant to be tested.
    if not os.environ.get("QDRANT_URL"):
        pytest.skip("missing config: QDRANT_URL (set it to a disposable Qdrant; the CI workflow starts one)")
    from app.integrations.real.vector import QdrantVectorStore

    store = QdrantVectorStore(settings)
    name = f"resolveai_live_{uuid.uuid4().hex[:12]}"
    try:
        yield store, name
    finally:
        try:
            store._req("DELETE", f"/collections/{name}")  # only ever the collection created above
        except Exception:  # noqa: BLE001 - cleanup must not mask the test result
            pass


def _vec(*head):
    return [*head, 0.0, 0.0, 0.0, 0.0][:8]


def test_upsert_filter_count_delete_and_dimension_guard(qdrant):
    store, name = qdrant
    assert store.count(name) == 0  # a missing collection counts as empty
    store.upsert(name, [
        ("a#1", _vec(1, 0), {"doc_id": "a", "jurisdiction": "IN", "document_type": "act"}),
        ("a#2", _vec(0.9, 0.1), {"doc_id": "a", "jurisdiction": "IN", "document_type": "act"}),
        ("b#1", _vec(1, 0.1), {"doc_id": "b", "jurisdiction": "US", "document_type": "act"}),
    ])
    assert store.count(name) == 3

    hits = store.query(name, _vec(1, 0), top_k=5, filters={"jurisdiction": "IN"})
    assert hits and {h.payload["jurisdiction"] for h in hits} == {"IN"}, "the jurisdiction filter must never leak other rows"
    assert hits[0].score >= hits[-1].score

    store.delete(name, {"doc_id": "a"})
    assert store.count(name) == 1

    with pytest.raises(ProviderBadRequestError):  # a different embedding size must be refused, not silently mixed
        store.upsert(name, [("c#1", [1.0, 0.0, 0.0], {"doc_id": "c", "jurisdiction": "IN"})])
