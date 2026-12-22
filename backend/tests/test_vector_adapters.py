"""Embedding and Qdrant adapters on the official SDKs (``openai``, ``qdrant-client``).

The Qdrant tests run against ``qdrant-client``'s own in-process engine (``QdrantClient(":memory:")``), which implements
the same API, filters and cosine scoring as the server, so they exercise real client behaviour rather than a stub.
Server-side failures are produced by raising the SDK's own exception types from a wrapped client.
The embedding tests drive the real OpenAI SDK over a fake HTTP transport.
**Live verification against a Qdrant server and an embeddings endpoint is pending credentials (tests_live/).**
"""

import json

import httpx
import pytest

from app.core.config import Settings
from app.core.errors import (
    ProviderAuthError, ProviderBadRequestError, ProviderConfigurationError, ProviderError, ProviderOutputError,
    ProviderTimeoutError,
)
from app.integrations import usage
from app.integrations.real.vector import OpenAICompatibleEmbeddingProvider, QdrantVectorStore


def cfg(**kw):
    base = dict(embedding_api_key="emb-SECRET", embedding_base_url="https://emb.example/v1", embedding_model="m",
                qdrant_url="http://qdrant.test:6333", qdrant_api_key="qd-SECRET", vector_max_retries=1,
                embedding_batch_size=2)
    base.update(kw)
    return Settings(_env_file=None, **base)


# ------------------------------------------------------------------------------ qdrant
def local_client():
    from qdrant_client import QdrantClient

    return QdrantClient(":memory:")


class Flaky:
    """Wraps a real client; the next ``fail`` calls to any method raise ``exc``."""

    def __init__(self, inner, exc=None, fail=0):
        self._inner, self.exc, self.fail, self.calls = inner, exc, fail, 0

    def __getattr__(self, name):
        attr = getattr(self._inner, name)
        if not callable(attr):
            return attr

        def call(*a, **k):
            self.calls += 1
            if self.fail > 0:
                self.fail -= 1
                raise self.exc
            return attr(*a, **k)

        return call


def store(client=None, **kw):
    client = client or local_client()
    return QdrantVectorStore(cfg(**kw), client, sleep=lambda s: None), client


def test_create_upsert_query_with_filters_and_payload_indexes():
    s, c = store()
    s.upsert("kb", [("a", [1.0, 0.0], {"jurisdiction": "IN", "categories": ["refund", "all"], "ecommerce_only": False}),
                    ("b", [0.0, 1.0], {"jurisdiction": "US", "categories": ["all"], "ecommerce_only": True})])
    assert c.get_collection("kb").config.params.vectors.size == 2
    hits = s.query("kb", [1.0, 0.1], top_k=5)
    assert [h.id for h in hits] == ["a", "b"] and hits[0].payload["_id"] == "a" and hits[0].score > hits[1].score
    assert [h.id for h in s.query("kb", [1.0, 0.1], filters={"jurisdiction": "US"})] == ["b"]
    assert [h.id for h in s.query("kb", [1.0, 0.1], filters={"categories": ["refund"]})] == ["a"]
    assert [h.id for h in s.query("kb", [1.0, 0.1], filters={"ecommerce_only": [False]})] == ["a"]
    assert s.count("kb") == 2


def test_create_collection_requests_cosine_and_indexes_the_filter_fields():
    from qdrant_client import models

    s, c = store()
    seen: list = []
    real = c.create_payload_index
    c.create_payload_index = lambda col, **k: (seen.append((k["field_name"], k["field_schema"])), real(col, **k))[1]
    s.upsert("kb", [("a", [1.0, 0.0, 0.0], {})])
    assert c.get_collection("kb").config.params.vectors.distance == models.Distance.COSINE
    fields = dict(seen)
    assert set(fields) == set(QdrantVectorStore.INDEXED_FIELDS)
    assert fields["ecommerce_only"] == models.PayloadSchemaType.BOOL and fields["jurisdiction"] == models.PayloadSchemaType.KEYWORD


def test_delete_by_filter_replaces_a_document():
    s, _ = store()
    s.upsert("kb", [("a", [1.0, 0.0], {"doc_id": "d1"}), ("b", [0.0, 1.0], {"doc_id": "d2"})])
    s.delete("kb", {"doc_id": "d1"})
    assert [h.id for h in s.query("kb", [1.0, 1.0])] == ["b"]
    s.delete("never-created", {"doc_id": "x"})  # no collection: nothing to delete, no error


def test_missing_collection_is_empty_not_an_error_and_is_not_created_by_a_query():
    s, c = store()
    assert s.query("nothing", [1.0, 0.0]) == [] and s.count("nothing") == 0
    assert not c.collection_exists("nothing")


def test_dimension_mismatch_is_refused_on_upsert_and_query():
    s, c = store()
    s.upsert("kb", [("a", [1.0, 0.0], {})])
    s2, _ = store(c)  # a fresh adapter has no cached dimension, as after a restart
    with pytest.raises(ProviderBadRequestError, match="vector size 2"):
        s2.upsert("kb", [("b", [1.0, 0.0, 0.0], {})])
    with pytest.raises(ProviderBadRequestError, match="(?i)re-ingest"):
        s2.query("kb", [1.0, 0.0, 0.0])


def test_ids_are_stable_and_upsert_is_idempotent():
    s, _ = store()
    for _ in range(2):
        s.upsert("kb", [("same-id", [1.0, 0.0], {"x": 1})])
    assert s.count("kb") == 1


def test_large_upserts_are_batched():
    s, _ = store()
    s.upsert("kb", [(f"id{i}", [1.0, float(i)], {}) for i in range(300)])
    assert s.count("kb") == 300


def _unexpected(code):
    from qdrant_client.http.exceptions import UnexpectedResponse

    return UnexpectedResponse(code, "x", b'{"status":{"error":"boom qd-SECRET"}}', httpx.Headers())


def test_server_errors_are_typed_not_swallowed_and_do_not_leak():
    s, c = store(Flaky(local_client(), _unexpected(500), fail=5), vector_max_retries=0)
    with pytest.raises(ProviderError) as e:
        s.upsert("kb", [("a", [1.0, 0.0], {})])
    assert "500" in e.value.message and "boom" not in e.value.message and "SECRET" not in e.value.message
    s2, _ = store(Flaky(local_client(), _unexpected(401), fail=5), vector_max_retries=0)
    with pytest.raises(ProviderAuthError):
        s2.query("kb", [1.0, 0.0])


def test_transient_failures_are_retried_with_backoff_and_recorded():
    inner = local_client()
    store(inner)[0].upsert("kb", [("a", [1.0, 0.0], {})])
    flaky = Flaky(inner, _unexpected(503), fail=1)
    sleeps: list[float] = []
    s = QdrantVectorStore(cfg(), flaky, sleep=sleeps.append)
    with usage.collect() as calls:
        assert len(s.query("kb", [1.0, 0.0])) == 1
    assert sleeps == [0.5] and [c.retries for c in calls if c.retries] == [1] and all(c.ok for c in calls)


def test_timeouts_and_connection_failures_are_typed():
    from qdrant_client.http.exceptions import ResponseHandlingException

    s, _ = store(Flaky(local_client(), ResponseHandlingException(httpx.ReadTimeout("slow")), fail=9), vector_max_retries=0)
    with pytest.raises(ProviderTimeoutError):
        s.count("kb")
    s2, _ = store(Flaky(local_client(), ResponseHandlingException(httpx.ConnectError("http://x?key=qd-SECRET")), fail=9),
                  vector_max_retries=0)
    with pytest.raises(ProviderError) as e:
        s2.count("kb")
    assert "SECRET" not in e.value.message and "ConnectError" in e.value.message


def test_qdrant_requires_url():
    with pytest.raises(ProviderConfigurationError):
        QdrantVectorStore(cfg(qdrant_url=""))


def test_real_client_is_built_from_settings_without_connecting(recwarn):
    s = QdrantVectorStore(cfg())  # QdrantClient is lazy: building it makes no request
    assert s.name == "qdrant"


# --------------------------------------------------------------------------- embeddings
def emb(handler, **kw):
    calls: list[dict] = []

    def h(req):
        body = json.loads(req.content)
        calls.append({"auth": req.headers["authorization"], "body": body, "url": str(req.url)})
        return handler(body)

    return OpenAICompatibleEmbeddingProvider(cfg(**kw), http_client=httpx.Client(transport=httpx.MockTransport(h))), calls


def ok(body, dim=3, shuffle=False):
    data = [{"object": "embedding", "index": i, "embedding": [float(i)] * dim} for i in range(len(body["input"]))]
    return httpx.Response(200, json={"object": "list", "model": "m", "data": list(reversed(data)) if shuffle else data,
                                     "usage": {"prompt_tokens": 7, "total_tokens": 7}})


def test_embeddings_batch_preserve_order_and_set_dimension():
    p, calls = emb(lambda b: ok(b, shuffle=True))
    with usage.collect() as recorded:
        vecs = p.embed(["a", "b", "c", "d", "e"])
    assert [len(c["body"]["input"]) for c in calls] == [2, 2, 1] and len(vecs) == 5 and p.dimension == 3
    assert vecs[1] == [1.0, 1.0, 1.0] and vecs[0] == [0.0, 0.0, 0.0]  # sorted back by index within a batch
    assert calls[0]["auth"] == "Bearer emb-SECRET" and calls[0]["body"]["model"] == "m"
    assert calls[0]["url"] == "https://emb.example/v1/embeddings"
    assert [c.kind for c in recorded] == ["embedding"] * 3 and sum(c.input_tokens for c in recorded) == 21


def test_embeddings_wrong_count_dimension_or_shape_is_rejected():
    p, _ = emb(lambda b: httpx.Response(200, json={"object": "list", "model": "m", "data": [
        {"object": "embedding", "index": 0, "embedding": [1.0]}]}))
    with pytest.raises(ProviderOutputError, match="wrong number"):
        p.embed(["a", "b"])
    p, _ = emb(lambda b: httpx.Response(200, json={"object": "list", "model": "m", "data": [
        {"object": "embedding", "index": i, "embedding": []} for i in range(len(b["input"]))]}))
    with pytest.raises(ProviderOutputError, match="empty"):
        p.embed(["a"])
    sizes = iter([2, 3])
    p, _ = emb(lambda b: ok(b, dim=next(sizes)), embedding_batch_size=1)
    with pytest.raises(ProviderOutputError, match="different sizes"):
        p.embed(["a", "b"])


def test_embedding_auth_error_does_not_leak_key_and_is_not_retried():
    p, calls = emb(lambda b: httpx.Response(401, json={"error": {"message": "emb-SECRET invalid", "type": "auth"}}))
    with usage.collect() as recorded:
        with pytest.raises(ProviderAuthError) as e:
            p.embed(["a"])
    assert len(calls) == 1 and "SECRET" not in e.value.message and recorded[0].ok is False


def test_embedding_rate_limit_is_retried_by_the_sdk_then_typed():
    from app.core.errors import ProviderRateLimitError

    p, calls = emb(lambda b: httpx.Response(429, json={"error": {"message": "slow down"}}, headers={"retry-after-ms": "1"}),
                   vector_max_retries=1)
    with pytest.raises(ProviderRateLimitError):
        p.embed(["a"])
    assert len(calls) == 2


def test_embedding_requires_config():
    with pytest.raises(ProviderConfigurationError):
        OpenAICompatibleEmbeddingProvider(cfg(embedding_model=""))
