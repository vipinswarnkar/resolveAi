import hashlib
import math
import re
from typing import Any

from app.integrations.base import EmbeddingProvider, VectorHit, VectorStore

_DIM = 256
_STOP = {"the", "a", "an", "of", "to", "and", "or", "in", "on", "for", "is", "are", "be", "by", "as"}


class MockEmbeddingProvider(EmbeddingProvider):
    """Deterministic hashing bag-of-words embedding. Good enough to rank the small curated KB."""

    name = "mock-embedding"
    is_simulated = True
    dimension = _DIM

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._one(t) for t in texts]

    def _one(self, text: str) -> list[float]:
        vec = [0.0] * _DIM
        for tok in re.findall(r"[a-z0-9]+", text.lower()):
            if tok in _STOP or len(tok) < 2:
                continue
            h = int(hashlib.md5(tok.encode()).hexdigest(), 16)
            vec[h % _DIM] += 1.0
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]


class InMemoryVectorStore(VectorStore):
    name = "in-memory"

    def __init__(self) -> None:
        self._data: dict[str, dict[str, tuple[list[float], dict[str, Any]]]] = {}

    def upsert(self, collection, items):
        col = self._data.setdefault(collection, {})
        for id_, vec, payload in items:
            col[id_] = (vec, payload)

    def count(self, collection: str) -> int:
        return len(self._data.get(collection, {}))

    def delete(self, collection, filters):
        col = self._data.get(collection, {})
        for id_ in [i for i, (_, payload) in col.items() if self._match(payload, filters)]:
            del col[id_]

    @staticmethod
    def _match(payload: dict[str, Any], filters: dict[str, Any] | None) -> bool:
        if not filters:
            return True
        for key, wanted in filters.items():
            have = payload.get(key)
            wanted_l = wanted if isinstance(wanted, list) else [wanted]
            have_l = have if isinstance(have, list) else [have]
            if not set(wanted_l) & set(have_l):
                return False
        return True

    def query(self, collection, vector, *, top_k=5, filters=None):
        hits = []
        for id_, (vec, payload) in self._data.get(collection, {}).items():
            if not self._match(payload, filters):
                continue
            score = sum(a * b for a, b in zip(vector, vec))
            hits.append(VectorHit(id=id_, score=float(score), payload=payload))
        hits.sort(key=lambda h: h.score, reverse=True)
        return hits[:top_k]
