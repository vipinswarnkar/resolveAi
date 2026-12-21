"""Retrieval over the curated consumer-law knowledge base (embedding + vector store + filters)."""

from app.integrations.base import EmbeddingProvider, VectorStore
from app.rules.knowledge_base import ALL, KB, KB_BY_ID, KBEntry

COLLECTION = "consumer_law_kb"


class KnowledgeBase:
    def __init__(self, embeddings: EmbeddingProvider, store: VectorStore):
        self.embeddings, self.store = embeddings, store

    def ensure_indexed(self) -> None:
        # Flag lives on the store instance so a fresh store is always (re)indexed.
        if getattr(self.store, "_kb_indexed", None) == self.embeddings.name:
            return
        texts = [
            f"{e.title}. {e.summary}. {' '.join(e.concepts)} {' '.join(e.keywords)}" for e in KB
        ]
        vectors = self.embeddings.embed(texts)
        self.store.upsert(
            COLLECTION,
            [
                (e.id, v, {"id": e.id, "categories": list(e.categories),
                           "ecommerce_only": e.ecommerce_only})
                for e, v in zip(KB, vectors)
            ],
        )
        self.store._kb_indexed = self.embeddings.name  # type: ignore[attr-defined]

    def search(
        self, query: str, *, category: str, is_ecommerce: bool, top_k: int = 6
    ) -> list[tuple[KBEntry, float]]:
        self.ensure_indexed()
        qvec = self.embeddings.embed([query])[0]
        hits = self.store.query(
            COLLECTION, qvec, top_k=len(KB), filters={"categories": [category, ALL]}
        )
        out: list[tuple[KBEntry, float]] = []
        for h in hits:
            entry = KB_BY_ID.get(h.payload.get("id", h.id))
            if entry is None or (entry.ecommerce_only and not is_ecommerce):
                continue
            out.append((entry, h.score))
        # Category-specific provisions first, then by similarity score.
        out.sort(key=lambda t: (category in t[0].categories, t[1]), reverse=True)
        return out[:top_k]
