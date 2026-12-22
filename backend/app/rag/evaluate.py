"""Retrieval evaluation: does the right provision come back for a labelled question?

The labelled set is written by a person (``knowledge/eval.json``). The metrics describe how well the configured
embedding model, corpus and reranking work together; they say nothing about whether the corpus is legally correct.

Per case: the 1-based ``rank`` of the first matching passage (or ``None``) and ``precision`` (the share of returned
passages that match). Aggregates: ``hit_at_k`` (answered at all), ``mrr`` (how early), ``mean_precision``. A case may
also name ``forbid_doc_id``: the run fails that case if a passage from that document is returned, which is how filters
(jurisdiction, category, e-commerce-only) are checked. ``compare`` runs the same cases through several retrievers
(e.g. rerank off vs lexical) so a setting is chosen on evidence rather than on taste.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from pydantic import BaseModel

from app.rag.retrieve import Retriever


class EvalCase(BaseModel):
    query: str
    expect_doc_id: str | None = None
    expect_section: str | None = None  # if given, the passage must also carry this section_ref
    forbid_doc_id: str | None = None   # no passage from this document may be returned
    categories: list[str] | None = None
    is_ecommerce: bool | None = None


@dataclass
class CaseResult:
    query: str
    rank: int | None
    precision: float
    forbidden_hit: bool
    ok: bool
    returned: list[str] = field(default_factory=list)  # chunk ids, in order


@dataclass
class EvalReport:
    total: int
    hit_at_k: float
    mrr: float
    k: int
    misses: list[str] = field(default_factory=list)
    mean_precision: float = 0.0
    cases: list[CaseResult] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"total": self.total, "k": self.k, "hit_at_k": round(self.hit_at_k, 4), "mrr": round(self.mrr, 4),
                "mean_precision": round(self.mean_precision, 4), "misses": self.misses,
                "cases": [c.__dict__ for c in self.cases]}


def _match(p, case: EvalCase) -> bool:
    if case.expect_doc_id is None:
        return False
    return p.chunk_id.split(":")[0] == case.expect_doc_id and (
        case.expect_section is None or (p.section_ref or "").lower() == case.expect_section.lower())


def evaluate(retriever: Retriever, cases: list[EvalCase], *, k: int = 5, min_score: float = 0.0) -> EvalReport:
    hits, rr, prec, results, misses = 0, 0.0, 0.0, [], []
    for c in cases:
        passages = retriever.search(c.query, categories=c.categories, is_ecommerce=c.is_ecommerce, top_k=k,
                                    min_score=min_score)
        rank = next((i + 1 for i, p in enumerate(passages) if _match(p, c)), None)
        forbidden = bool(c.forbid_doc_id) and any(p.chunk_id.split(":")[0] == c.forbid_doc_id for p in passages)
        precision = (sum(_match(p, c) for p in passages) / len(passages)) if passages else 0.0
        wants_hit = c.expect_doc_id is not None
        ok = (rank is not None if wants_hit else True) and not forbidden
        if wants_hit and rank:
            hits += 1
            rr += 1 / rank
        prec += precision if wants_hit else 0.0
        if not ok:
            misses.append(c.query)
        results.append(CaseResult(c.query, rank, round(precision, 4), forbidden, ok, [p.chunk_id for p in passages]))
    n = sum(1 for c in cases if c.expect_doc_id is not None) or 1
    return EvalReport(total=len(cases), hit_at_k=hits / n, mrr=rr / n, k=k, misses=misses,
                      mean_precision=prec / n, cases=results)


def compare(retrievers: dict[str, Retriever], cases: list[EvalCase], *, k: int = 5,
            min_score: float = 0.0) -> dict[str, EvalReport]:
    return {name: evaluate(r, cases, k=k, min_score=min_score) for name, r in retrievers.items()}
