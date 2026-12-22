"""Retrieval, context construction and citation checking."""

import re
from datetime import date

from pydantic import ValidationError

from app.integrations.base import EmbeddingProvider, VectorStore
from app.rag.models import Passage

CITATION = re.compile(r"\[(\d+)\]")


class Retriever:
    def __init__(self, embeddings: EmbeddingProvider, store: VectorStore, *, collection: str) -> None:
        self.embeddings, self.store, self.collection = embeddings, store, collection

    def search(self, query: str, *, categories: list[str] | None = None, jurisdiction: str | None = None,
               document_types: list[str] | None = None, authority: str | None = None,
               is_ecommerce: bool | None = None, top_k: int = 6, min_score: float = 0.0) -> list[Passage]:
        """Top passages for ``query``. Metadata filters are applied by the store; ``is_ecommerce=False`` drops
        e-commerce-only documents. Returns [] when nothing is indexed or nothing clears ``min_score``."""
        if not query.strip():
            return []
        filters: dict = {}
        if categories:
            filters["categories"] = list(dict.fromkeys([*categories, "all"]))
        if jurisdiction:
            filters["jurisdiction"] = jurisdiction
        if document_types:
            filters["document_type"] = document_types
        if authority:
            filters["authority"] = authority
        if is_ecommerce is False:
            filters["ecommerce_only"] = [False]
        vector = self.embeddings.embed([query])[0]
        hits = self.store.query(self.collection, vector, top_k=top_k, filters=filters or None)
        out: list[Passage] = []
        for h in hits:
            if h.score < min_score:
                continue
            try:
                out.append(Passage(score=h.score, **{k: v for k, v in h.payload.items() if k in Passage.model_fields}
                                   | {"text": h.payload["text"], "chunk_id": h.payload["chunk_id"]}))
            except (KeyError, ValidationError):
                continue  # a point without full provenance is never shown as a citation
        out.sort(key=lambda p: p.score, reverse=True)
        return out


def build_context(passages: list[Passage], *, max_chars: int = 6000) -> tuple[str, list[Passage]]:
    """Numbered context block ``[1] <citation>\\n<text>`` and the passages actually included (budget-limited)."""
    blocks, used, total = [], [], 0
    for p in passages:
        block = f"[{len(used) + 1}] {p.citation} ({p.title})\n{p.text}"
        if total + len(block) > max_chars and used:
            break
        blocks.append(block[:max_chars])
        used.append(p)
        total += len(block)
    return "\n\n".join(blocks), used


def check_citations(text: str, passages: list[Passage]) -> list[str]:
    """Problems with ``[n]`` markers in ``text``: out-of-range numbers, or no marker at all."""
    nums = [int(n) for n in CITATION.findall(text)]
    problems = [f"citation [{n}] does not match any retrieved passage" for n in sorted(set(nums))
                if not 1 <= n <= len(passages)]
    if passages and not nums:
        problems.append("the text cites no retrieved passage")
    return problems


def verification_age_days(p: Passage, today: date) -> int:
    return (today - p.last_verified_date).days
