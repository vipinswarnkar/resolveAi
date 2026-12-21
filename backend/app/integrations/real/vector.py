import uuid

import httpx

from app.core.config import Settings
from app.core.errors import ProviderConfigurationError, ProviderError
from app.integrations.base import EmbeddingProvider, VectorHit, VectorStore


class OpenAICompatibleEmbeddingProvider(EmbeddingProvider):
    name = "openai-compatible-embeddings"

    def __init__(self, s: Settings) -> None:
        if not (s.embedding_api_key and s.embedding_base_url and s.embedding_model):
            raise ProviderConfigurationError(
                "Embeddings require EMBEDDING_API_KEY, EMBEDDING_BASE_URL and EMBEDDING_MODEL."
            )
        self._key, self._base, self._model = (
            s.embedding_api_key, s.embedding_base_url.rstrip("/"), s.embedding_model,
        )

    def embed(self, texts):
        try:
            r = httpx.post(
                f"{self._base}/embeddings",
                headers={"Authorization": f"Bearer {self._key}"},
                json={"model": self._model, "input": texts}, timeout=60,
            )
            r.raise_for_status()
        except httpx.HTTPError as exc:
            raise ProviderError(f"Embedding request failed: {type(exc).__name__}") from exc
        vecs = [d["embedding"] for d in sorted(r.json()["data"], key=lambda d: d["index"])]
        self.dimension = len(vecs[0]) if vecs else 0
        return vecs


class QdrantVectorStore(VectorStore):
    """Minimal Qdrant REST client (no extra dependency)."""

    name = "qdrant"

    def __init__(self, s: Settings) -> None:
        if not s.qdrant_url:
            raise ProviderConfigurationError("QdrantVectorStore requires QDRANT_URL.")
        self._url = s.qdrant_url.rstrip("/")
        self._headers = {"api-key": s.qdrant_api_key} if s.qdrant_api_key else {}
        self._ready: set[str] = set()

    def _req(self, method: str, path: str, **kw):
        try:
            r = httpx.request(method, f"{self._url}{path}", headers=self._headers, timeout=30, **kw)
            r.raise_for_status()
            return r.json()
        except httpx.HTTPError as exc:
            raise ProviderError(f"Qdrant request failed: {type(exc).__name__}") from exc

    def _ensure(self, collection: str, dim: int) -> None:
        if collection in self._ready:
            return
        try:
            httpx.get(f"{self._url}/collections/{collection}", headers=self._headers, timeout=15).raise_for_status()
        except httpx.HTTPError:
            self._req("PUT", f"/collections/{collection}",
                      json={"vectors": {"size": dim, "distance": "Cosine"}})
        self._ready.add(collection)

    def upsert(self, collection, items):
        if not items:
            return
        self._ensure(collection, len(items[0][1]))
        points = [
            {"id": str(uuid.uuid5(uuid.NAMESPACE_URL, id_)), "vector": vec, "payload": {**payload, "_id": id_}}
            for id_, vec, payload in items
        ]
        self._req("PUT", f"/collections/{collection}/points?wait=true", json={"points": points})

    def query(self, collection, vector, *, top_k=5, filters=None):
        self._ensure(collection, len(vector))
        body: dict = {"vector": vector, "limit": top_k, "with_payload": True}
        if filters:
            body["filter"] = {"must": [
                {"key": k, "match": {"any": v if isinstance(v, list) else [v]}}
                for k, v in filters.items()
            ]}
        res = self._req("POST", f"/collections/{collection}/points/search", json=body)
        return [
            VectorHit(id=p["payload"].get("_id", str(p["id"])), score=p["score"], payload=p["payload"])
            for p in res.get("result", [])
        ]
