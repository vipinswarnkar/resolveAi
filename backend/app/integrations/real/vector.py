"""Real embedding and vector-store adapters (OpenAI-compatible embeddings, Qdrant over REST).

Both use the shared retrying HTTP core and typed errors. **Neither has been run against a live service**: the tests
use a mocked transport. Embedding vectors are validated (count, equal dimension, numeric) and never padded or faked.
"""

import time
import uuid
from typing import Any

import httpx

from app.core.config import Settings
from app.core.errors import ProviderBadRequestError, ProviderConfigurationError, ProviderError, ProviderOutputError
from app.integrations.base import EmbeddingProvider, VectorHit, VectorStore
from app.integrations.real._http import RetryingHttp


class OpenAICompatibleEmbeddingProvider(RetryingHttp, EmbeddingProvider):
    name = "openai-compatible-embeddings"
    kind = "embedding"

    def __init__(self, s: Settings, client: httpx.Client | None = None, sleep=time.sleep) -> None:
        if not (s.embedding_api_key and s.embedding_base_url and s.embedding_model):
            raise ProviderConfigurationError(
                "Embeddings require EMBEDDING_API_KEY, EMBEDDING_BASE_URL and EMBEDDING_MODEL.")
        self._init_http(timeout=s.vector_timeout_seconds, retries=s.vector_max_retries, client=client, sleep=sleep)
        self._key, self._base, self._model = s.embedding_api_key, s.embedding_base_url.rstrip("/"), s.embedding_model
        self._batch = max(1, s.embedding_batch_size)

    def embed(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for i in range(0, len(texts), self._batch):
            out.extend(self._embed_batch(texts[i:i + self._batch]))
        dims = {len(v) for v in out}
        if len(dims) > 1:
            raise ProviderOutputError("The embedding provider returned vectors of different sizes.")
        if out:
            self.dimension = dims.pop()
        return out

    def _embed_batch(self, batch: list[str]) -> list[list[float]]:
        body = self._call("POST", f"{self._base}/embeddings", task="embed",
                          headers={"Authorization": f"Bearer {self._key}"},
                          json={"model": self._model, "input": batch})
        data = body.get("data") if isinstance(body, dict) else None
        if not isinstance(data, list) or len(data) != len(batch):
            raise ProviderOutputError("The embedding provider returned the wrong number of vectors.")
        try:
            vecs = [[float(x) for x in d["embedding"]] for d in sorted(data, key=lambda d: d["index"])]
        except (KeyError, TypeError, ValueError) as exc:
            raise ProviderOutputError("The embedding provider returned an unreadable response.") from exc
        if any(not v for v in vecs):
            raise ProviderOutputError("The embedding provider returned an empty vector.")
        return vecs


class QdrantVectorStore(RetryingHttp, VectorStore):
    """Minimal Qdrant REST client (no extra dependency)."""

    name = "qdrant"
    kind = "vector"
    # Payload fields filtered on; indexed as keywords when a collection is created.
    INDEXED_FIELDS = ("jurisdiction", "document_type", "authority", "categories", "doc_id", "ecommerce_only")

    def __init__(self, s: Settings, client: httpx.Client | None = None, sleep=time.sleep) -> None:
        if not s.qdrant_url:
            raise ProviderConfigurationError("QdrantVectorStore requires QDRANT_URL.")
        self._init_http(timeout=s.vector_timeout_seconds, retries=s.vector_max_retries, client=client, sleep=sleep)
        self._url = s.qdrant_url.rstrip("/")
        self._headers = {"api-key": s.qdrant_api_key} if s.qdrant_api_key else {}
        self._ready: dict[str, int] = {}

    def _req(self, method: str, path: str, **kw: Any) -> Any:
        return self._call(method, f"{self._url}{path}", task=path.split("/")[1] if "/" in path else "qdrant",
                          headers=self._headers, **kw)

    def _info(self, collection: str) -> dict[str, Any] | None:
        """Collection info, or None if the collection does not exist. Any other failure is raised, not swallowed."""
        try:
            return self._req("GET", f"/collections/{collection}").get("result") or {}
        except ProviderBadRequestError:  # HTTP 404
            return None

    @staticmethod
    def _size(info: dict[str, Any]) -> int | None:
        vectors = (((info.get("config") or {}).get("params") or {}).get("vectors"))
        if isinstance(vectors, dict) and "size" in vectors:
            return int(vectors["size"])
        return None  # named vectors or an unexpected shape: do not guess

    def _ensure(self, collection: str, dim: int) -> None:
        if self._ready.get(collection) == dim:
            return
        info = self._info(collection)
        if info is None:
            self._req("PUT", f"/collections/{collection}", json={"vectors": {"size": dim, "distance": "Cosine"}})
            for field in self.INDEXED_FIELDS:
                self._req("PUT", f"/collections/{collection}/index?wait=true",
                          json={"field_name": field, "field_schema": "keyword"})
        else:
            existing = self._size(info)
            if existing is not None and existing != dim:
                raise ProviderBadRequestError(
                    f"Qdrant collection '{collection}' has vector size {existing} but the embedding model returns "
                    f"{dim}. The embedding model changed: re-ingest into a new collection (RAG_COLLECTION).")
        self._ready[collection] = dim

    def upsert(self, collection, items):
        if not items:
            return
        self._ensure(collection, len(items[0][1]))
        points = [{"id": str(uuid.uuid5(uuid.NAMESPACE_URL, id_)), "vector": vec, "payload": {**payload, "_id": id_}}
                  for id_, vec, payload in items]
        for i in range(0, len(points), 128):
            self._req("PUT", f"/collections/{collection}/points?wait=true", json={"points": points[i:i + 128]})

    @staticmethod
    def _filter(filters: dict[str, Any]) -> dict[str, Any]:
        must = []
        for k, v in filters.items():
            vals = v if isinstance(v, list) else [v]
            must.append({"key": k, "match": {"any": vals} if len(vals) != 1 or isinstance(vals[0], str)
                         else {"value": vals[0]}})
        return {"must": must}

    def query(self, collection, vector, *, top_k=5, filters=None):
        info = self._info(collection)
        if info is None:
            return []  # nothing ingested yet: an empty result, not an error and not invented content
        existing = self._size(info)
        if existing is not None and existing != len(vector):
            raise ProviderBadRequestError(
                f"Qdrant collection '{collection}' has vector size {existing} but the query embedding has "
                f"{len(vector)}. Re-ingest after changing the embedding model.")
        body: dict[str, Any] = {"vector": vector, "limit": top_k, "with_payload": True}
        if filters:
            body["filter"] = self._filter(filters)
        res = self._req("POST", f"/collections/{collection}/points/search", json=body)
        hits = []
        for p in (res or {}).get("result", []):
            payload = p.get("payload") or {}
            hits.append(VectorHit(id=payload.get("_id", str(p.get("id"))), score=float(p["score"]), payload=payload))
        return hits

    def delete(self, collection, filters):
        if self._info(collection) is None or not filters:
            return
        self._req("POST", f"/collections/{collection}/points/delete?wait=true", json={"filter": self._filter(filters)})

    def count(self, collection):
        if self._info(collection) is None:
            return 0
        res = self._req("POST", f"/collections/{collection}/points/count", json={"exact": True})
        return int(((res or {}).get("result") or {}).get("count", 0))


__all__ = ["OpenAICompatibleEmbeddingProvider", "QdrantVectorStore", "ProviderError"]
