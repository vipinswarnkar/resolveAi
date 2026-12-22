"""Real embedding and vector-store adapters on the official SDKs: ``openai`` (OpenAI-compatible embeddings endpoint)
and ``qdrant-client``.

**Not run against a live service.** The embedding adapter is tested over a fake HTTP transport that the real OpenAI SDK
talks to; the Qdrant adapter is tested against ``qdrant-client``'s own in-process engine (``QdrantClient(":memory:")``),
which implements the same API, filters and scoring, so those tests check real behaviour rather than a stub.
Embedding vectors are validated (count, equal dimension, numeric) and never padded or faked.
"""
from __future__ import annotations

import time
import uuid
from typing import Any

from app.core.config import Settings
from app.core.errors import (
    ProviderAuthError,
    ProviderBadRequestError,
    ProviderConfigurationError,
    ProviderError,
    ProviderOutputError,
    ProviderRateLimitError,
    ProviderTimeoutError,
)
from app.integrations import usage
from app.integrations.base import EmbeddingProvider, VectorHit, VectorStore
from app.integrations.real._http import error_for_status
from app.integrations.real._sdk import SdkCalls


class OpenAICompatibleEmbeddingProvider(EmbeddingProvider):
    """``POST {EMBEDDING_BASE_URL}/embeddings`` through the official ``openai`` SDK (also works for any
    OpenAI-compatible server: Azure OpenAI, DashScope, vLLM, Ollama...). The SDK retries 429/5xx/timeouts itself."""

    name = "openai-compatible-embeddings"

    def __init__(self, s: Settings, http_client: Any = None, client: Any = None) -> None:
        if not (s.embedding_api_key and s.embedding_base_url and s.embedding_model):
            raise ProviderConfigurationError(
                "Embeddings require EMBEDDING_API_KEY, EMBEDDING_BASE_URL and EMBEDDING_MODEL.")
        import openai

        self._sdk = openai
        self._model = s.embedding_model
        self._batch = max(1, s.embedding_batch_size)
        self._retries = s.vector_max_retries
        self._client = client or openai.OpenAI(
            api_key=s.embedding_api_key, base_url=s.embedding_base_url.rstrip("/"), timeout=s.vector_timeout_seconds,
            max_retries=s.vector_max_retries, http_client=http_client)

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
        from app.integrations.real.llm import _map_sdk_error

        started, tokens, err = time.monotonic(), 0, None
        try:
            try:
                resp = self._client.embeddings.create(model=self._model, input=batch, encoding_format="float")
            except Exception as exc:  # noqa: BLE001
                raise _map_sdk_error(self._sdk, exc, "The embedding provider", self._retries) from exc
            tokens = int(getattr(getattr(resp, "usage", None), "prompt_tokens", 0) or 0)
            data = getattr(resp, "data", None)
            if not isinstance(data, list) or len(data) != len(batch):
                raise ProviderOutputError("The embedding provider returned the wrong number of vectors.")
            try:
                vecs = [[float(x) for x in d.embedding] for d in sorted(data, key=lambda d: d.index)]
            except (AttributeError, TypeError, ValueError) as exc:
                raise ProviderOutputError("The embedding provider returned an unreadable response.") from exc
            if any(not v for v in vecs):
                raise ProviderOutputError("The embedding provider returned an empty vector.")
            return vecs
        except ProviderError as exc:
            err = type(exc).__name__
            raise
        finally:
            usage.record(usage.ProviderCall(
                kind="embedding", task="embed", provider=self.name, model=self._model, input_tokens=tokens,
                latency_ms=int((time.monotonic() - started) * 1000), ok=err is None, error_type=err))


class QdrantVectorStore(SdkCalls, VectorStore):
    name = "qdrant"
    kind = "vector"
    # Payload fields filtered on; indexed when a collection is created (the flag is a boolean, the rest are keywords).
    INDEXED_FIELDS = ("jurisdiction", "document_type", "authority", "categories", "doc_id", "ecommerce_only")
    BOOL_FIELDS = ("ecommerce_only",)

    def __init__(self, s: Settings, client: Any = None, sleep=time.sleep) -> None:
        if not s.qdrant_url and client is None:
            raise ProviderConfigurationError("QdrantVectorStore requires QDRANT_URL.")
        self._init_sdk(retries=s.vector_max_retries, sleep=sleep)
        if client is None:
            from qdrant_client import QdrantClient

            client = QdrantClient(url=s.qdrant_url, api_key=s.qdrant_api_key or None,
                                  timeout=max(1, int(s.vector_timeout_seconds)), prefer_grpc=False,
                                  check_compatibility=False)  # no request at construction
        self._c = client
        self._ready: dict[str, int] = {}

    # ----------------------------------------------------------------------------- errors
    def _classify(self, exc: Exception) -> tuple[ProviderError, float | None]:
        from qdrant_client.http.exceptions import ResponseHandlingException, UnexpectedResponse

        if isinstance(exc, UnexpectedResponse):
            return error_for_status(self.name, exc.status_code), None
        if isinstance(exc, ResponseHandlingException):
            src = getattr(exc, "source", None)
            if type(src).__name__ in ("ReadTimeout", "ConnectTimeout", "WriteTimeout", "PoolTimeout", "TimeoutException"):
                return ProviderTimeoutError(f"{self.name} request timed out."), None
            return ProviderError(f"{self.name} request could not connect ({type(src).__name__})."), None
        if isinstance(exc, (ValueError, TypeError)):  # the client rejected our arguments: retrying cannot help
            out = ProviderBadRequestError(f"{self.name} rejected the request.")
            return out, None
        return ProviderError(f"{self.name} call failed ({type(exc).__name__})."), None

    def _do(self, task: str, fn):
        return self._sdk_call(task, fn, self._classify)

    # ------------------------------------------------------------------------ collections
    def _size(self, collection: str) -> int | None | bool:
        """Vector size of an existing collection; ``False`` if it does not exist; ``None`` if it cannot be determined
        (named vectors): do not guess."""
        if not self._do("collection_exists", lambda: self._c.collection_exists(collection)):
            return False
        info = self._do("get_collection", lambda: self._c.get_collection(collection))
        vectors = info.config.params.vectors
        size = getattr(vectors, "size", None)
        return int(size) if size is not None else None

    def _ensure(self, collection: str, dim: int) -> None:
        if self._ready.get(collection) == dim:
            return
        from qdrant_client import models

        existing = self._size(collection)
        if existing is False:
            self._do("create_collection", lambda: self._c.create_collection(
                collection, vectors_config=models.VectorParams(size=dim, distance=models.Distance.COSINE)))
            for f in self.INDEXED_FIELDS:
                schema = models.PayloadSchemaType.BOOL if f in self.BOOL_FIELDS else models.PayloadSchemaType.KEYWORD
                self._do("create_payload_index", lambda f=f, schema=schema: self._c.create_payload_index(
                    collection, field_name=f, field_schema=schema, wait=True))
        elif existing is not None and existing != dim:
            raise ProviderBadRequestError(
                f"Qdrant collection '{collection}' has vector size {existing} but the embedding model returns "
                f"{dim}. The embedding model changed: re-ingest into a new collection (RAG_COLLECTION).")
        self._ready[collection] = dim

    # ------------------------------------------------------------------------- operations
    def upsert(self, collection, items):
        if not items:
            return
        from qdrant_client import models

        self._ensure(collection, len(items[0][1]))
        points = [models.PointStruct(id=str(uuid.uuid5(uuid.NAMESPACE_URL, id_)), vector=list(vec),
                                     payload={**payload, "_id": id_}) for id_, vec, payload in items]
        for i in range(0, len(points), 128):
            batch = points[i:i + 128]
            self._do("upsert", lambda b=batch: self._c.upsert(collection, points=b, wait=True))

    @staticmethod
    def _filter(filters: dict[str, Any]):
        from qdrant_client import models

        must = []
        for k, v in filters.items():
            vals = v if isinstance(v, list) else [v]
            if len(vals) == 1 and not isinstance(vals[0], str):
                match = models.MatchValue(value=vals[0])  # booleans and numbers
            else:
                match = models.MatchAny(any=vals)
            must.append(models.FieldCondition(key=k, match=match))
        return models.Filter(must=must)

    def query(self, collection, vector, *, top_k=5, filters=None):
        size = self._size(collection)
        if size is False:
            return []  # nothing ingested yet: an empty result, not an error and not invented content
        if size is not None and size != len(vector):
            raise ProviderBadRequestError(
                f"Qdrant collection '{collection}' has vector size {size} but the query embedding has "
                f"{len(vector)}. Re-ingest after changing the embedding model.")
        flt = self._filter(filters) if filters else None
        res = self._do("query", lambda: self._c.query_points(
            collection, query=list(vector), limit=top_k, query_filter=flt, with_payload=True))
        return [VectorHit(id=(p.payload or {}).get("_id", str(p.id)), score=float(p.score), payload=p.payload or {})
                for p in res.points]

    def delete(self, collection, filters):
        if not filters or self._size(collection) is False:
            return
        from qdrant_client import models

        sel = models.FilterSelector(filter=self._filter(filters))
        self._do("delete", lambda: self._c.delete(collection, points_selector=sel, wait=True))

    def count(self, collection):
        if self._size(collection) is False:
            return 0
        return int(self._do("count", lambda: self._c.count(collection, exact=True)).count)


__all__ = ["OpenAICompatibleEmbeddingProvider", "ProviderAuthError", "ProviderRateLimitError", "QdrantVectorStore"]
