"""Embedding and Qdrant adapters over a mocked transport, including a small in-process fake of Qdrant's REST API.

The fake mirrors only the endpoints the adapter uses. It proves our requests are self-consistent and that errors are
handled; **it does not prove compatibility with a real Qdrant server (live verification pending).**
"""

import json
import math

import httpx
import pytest

from app.core.config import Settings
from app.core.errors import (
    ProviderAuthError, ProviderBadRequestError, ProviderConfigurationError, ProviderError, ProviderOutputError,
)
from app.integrations.real.vector import OpenAICompatibleEmbeddingProvider, QdrantVectorStore


def cfg(**kw):
    base = dict(embedding_api_key="emb-SECRET", embedding_base_url="https://emb.example/v1", embedding_model="m",
                qdrant_url="http://qdrant.test:6333", qdrant_api_key="qd-SECRET", vector_max_retries=1,
                embedding_batch_size=2)
    base.update(kw)
    return Settings(_env_file=None, **base)


class FakeQdrant:
    def __init__(self):
        self.cols: dict[str, dict] = {}
        self.requests: list[tuple[str, str, dict | None]] = []
        self.fail_next: int | None = None

    def __call__(self, req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content) if req.content else None
        path = req.url.path
        self.requests.append((req.method, path, body))
        assert req.headers.get("api-key") == "qd-SECRET"
        if self.fail_next:
            code, self.fail_next = self.fail_next, None
            return httpx.Response(code, json={"status": {"error": "boom"}})
        parts = path.strip("/").split("/")
        name = parts[1]
        col = self.cols.get(name)
        if len(parts) == 2 and req.method == "GET":
            if col is None:
                return httpx.Response(404, json={"status": {"error": "Not found"}})
            return httpx.Response(200, json={"result": {"config": {"params": {"vectors": {"size": col["size"]}}}}})
        if len(parts) == 2 and req.method == "PUT":
            self.cols[name] = {"size": body["vectors"]["size"], "points": {}, "indexes": []}
            return httpx.Response(200, json={"result": True})
        if col is None:
            return httpx.Response(404, json={})
        op = parts[2] + ("/" + parts[3] if len(parts) > 3 else "")
        if op == "index":
            col["indexes"].append(body["field_name"])
            return httpx.Response(200, json={"result": {}})
        if op == "points" and req.method == "PUT":
            for p in body["points"]:
                assert len(p["vector"]) == col["size"]
                col["points"][p["id"]] = p
            return httpx.Response(200, json={"result": {}})
        if op == "points/search":
            hits = [dict(p, score=self._cos(body["vector"], p["vector"])) for p in col["points"].values()
                    if self._match(p["payload"], body.get("filter"))]
            hits.sort(key=lambda h: -h["score"])
            return httpx.Response(200, json={"result": hits[: body["limit"]]})
        if op == "points/delete":
            for i in [i for i, p in col["points"].items() if self._match(p["payload"], body["filter"])]:
                del col["points"][i]
            return httpx.Response(200, json={"result": {}})
        if op == "points/count":
            return httpx.Response(200, json={"result": {"count": len(col["points"])}})
        return httpx.Response(400, json={})

    @staticmethod
    def _cos(a, b):
        return sum(x * y for x, y in zip(a, b)) / ((math.hypot(*a) * math.hypot(*b)) or 1)

    @staticmethod
    def _match(payload, flt):
        for m in (flt or {}).get("must", []):
            have = payload.get(m["key"])
            have = have if isinstance(have, list) else [have]
            ok = (set(m["match"]["any"]) & set(have)) if "any" in m["match"] else (m["match"]["value"] in have)
            if not ok:
                return False
        return True


def store(fake=None, **kw):
    fake = fake or FakeQdrant()
    c = httpx.Client(transport=httpx.MockTransport(fake))
    return QdrantVectorStore(cfg(**kw), c, sleep=lambda s: None), fake


# ------------------------------------------------------------------------------ qdrant
def test_create_upsert_query_with_filters_and_payload_indexes():
    s, fake = store()
    s.upsert("kb", [("a", [1.0, 0.0], {"jurisdiction": "IN", "categories": ["refund", "all"], "ecommerce_only": False}),
                    ("b", [0.0, 1.0], {"jurisdiction": "US", "categories": ["all"], "ecommerce_only": True})])
    assert fake.cols["kb"]["size"] == 2 and "jurisdiction" in fake.cols["kb"]["indexes"]
    hits = s.query("kb", [1.0, 0.1], top_k=5)
    assert [h.id for h in hits] == ["a", "b"] and hits[0].payload["_id"] == "a"
    assert [h.id for h in s.query("kb", [1.0, 0.1], filters={"jurisdiction": "US"})] == ["b"]
    assert [h.id for h in s.query("kb", [1.0, 0.1], filters={"categories": ["refund"]})] == ["a"]
    assert [h.id for h in s.query("kb", [1.0, 0.1], filters={"ecommerce_only": [False]})] == ["a"]
    assert s.count("kb") == 2


def test_delete_by_filter_replaces_a_document():
    s, _ = store()
    s.upsert("kb", [("a", [1.0, 0.0], {"doc_id": "d1"}), ("b", [0.0, 1.0], {"doc_id": "d2"})])
    s.delete("kb", {"doc_id": "d1"})
    assert [h.id for h in s.query("kb", [1.0, 1.0])] == ["b"]
    s.delete("never-created", {"doc_id": "x"})  # no collection: nothing to delete, no error


def test_missing_collection_is_empty_not_an_error_and_is_not_created_by_a_query():
    s, fake = store()
    assert s.query("nothing", [1.0, 0.0]) == [] and s.count("nothing") == 0
    assert "nothing" not in fake.cols


def test_dimension_mismatch_is_refused_on_upsert_and_query():
    s, fake = store()
    s.upsert("kb", [("a", [1.0, 0.0], {})])
    s2, _ = store(fake)
    with pytest.raises(ProviderBadRequestError, match="vector size 2"):
        s2.upsert("kb", [("b", [1.0, 0.0, 0.0], {})])
    with pytest.raises(ProviderBadRequestError, match="(?i)re-ingest"):
        s2.query("kb", [1.0, 0.0, 0.0])


def test_server_errors_are_not_swallowed_as_not_found():
    s, fake = store(vector_max_retries=0)
    fake.fail_next = 500
    with pytest.raises(ProviderError) as e:
        s.upsert("kb", [("a", [1.0, 0.0], {})])
    assert "500" in e.value.message and "boom" not in e.value.message
    fake.fail_next = 401
    s2, _ = store(fake, vector_max_retries=0)
    with pytest.raises(ProviderAuthError):
        s2.query("kb", [1.0, 0.0])


def test_transient_5xx_is_retried():
    s, fake = store()
    s.upsert("kb", [("a", [1.0, 0.0], {})])
    fake.fail_next = 503
    assert len(s.query("kb", [1.0, 0.0])) == 1


def test_ids_are_stable_and_upsert_is_idempotent():
    s, fake = store()
    for _ in range(2):
        s.upsert("kb", [("same-id", [1.0, 0.0], {"x": 1})])
    assert s.count("kb") == 1


def test_qdrant_requires_url():
    with pytest.raises(ProviderConfigurationError):
        QdrantVectorStore(cfg(qdrant_url=""))


# --------------------------------------------------------------------------- embeddings
def emb(handler, **kw):
    calls: list[dict] = []

    def h(req):
        body = json.loads(req.content)
        calls.append({"auth": req.headers["authorization"], "body": body})
        return handler(body)

    return OpenAICompatibleEmbeddingProvider(cfg(**kw), httpx.Client(transport=httpx.MockTransport(h)),
                                             sleep=lambda s: None), calls


def ok(body, dim=3, shuffle=False):
    data = [{"index": i, "embedding": [float(i)] * dim} for i in range(len(body["input"]))]
    return httpx.Response(200, json={"data": list(reversed(data)) if shuffle else data})


def test_embeddings_batch_preserve_order_and_set_dimension():
    p, calls = emb(lambda b: ok(b, shuffle=True))
    vecs = p.embed(["a", "b", "c", "d", "e"])
    assert [len(c["body"]["input"]) for c in calls] == [2, 2, 1] and len(vecs) == 5 and p.dimension == 3
    assert vecs[1] == [1.0, 1.0, 1.0] and vecs[0] == [0.0, 0.0, 0.0]  # sorted back by index within a batch
    assert calls[0]["auth"] == "Bearer emb-SECRET" and calls[0]["body"]["model"] == "m"


def test_embeddings_wrong_count_dimension_or_shape_is_rejected():
    p, _ = emb(lambda b: httpx.Response(200, json={"data": [{"index": 0, "embedding": [1.0]}]}))
    with pytest.raises(ProviderOutputError, match="wrong number"):
        p.embed(["a", "b"])
    p, _ = emb(lambda b: httpx.Response(200, json={"data": [{"index": i, "embedding": []} for i in range(len(b["input"]))]}))
    with pytest.raises(ProviderOutputError, match="empty"):
        p.embed(["a"])
    p, _ = emb(lambda b: httpx.Response(200, json={"data": [{"index": 0, "emb": [1.0]}]}))
    with pytest.raises(ProviderOutputError, match="unreadable"):
        p.embed(["a"])
    sizes = iter([2, 3])
    p, _ = emb(lambda b: ok(b, dim=next(sizes)), embedding_batch_size=1)
    with pytest.raises(ProviderOutputError, match="different sizes"):
        p.embed(["a", "b"])


def test_embedding_auth_error_does_not_leak_key():
    p, calls = emb(lambda b: httpx.Response(401, text="emb-SECRET invalid"))
    with pytest.raises(ProviderAuthError) as e:
        p.embed(["a"])
    assert len(calls) == 1 and "SECRET" not in e.value.message


def test_embedding_requires_config():
    with pytest.raises(ProviderConfigurationError):
        OpenAICompatibleEmbeddingProvider(cfg(embedding_model=""))
