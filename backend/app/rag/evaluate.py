"""Retrieval evaluation: does the right provision come back for a labelled question?

The labelled set is written by a person (``knowledge/eval.json``). The metrics below only describe how well the
configured embedding model and corpus work together; they say nothing about whether the corpus is legally correct.
"""

from dataclasses import dataclass, field

from pydantic import BaseModel

from app.rag.retrieve import Retriever


class EvalCase(BaseModel):
    query: str
    expect_doc_id: str
    expect_section: str | None = None  # if given, the passage must also carry this section_ref
    categories: list[str] | None = None


@dataclass
class EvalReport:
    total: int
    hit_at_k: float
    mrr: float
    k: int
    misses: list[str] = field(default_factory=list)


def _match(p, case: EvalCase) -> bool:
    return p.chunk_id.split(":")[0] == case.expect_doc_id and (
        case.expect_section is None or (p.section_ref or "").lower() == case.expect_section.lower())


def evaluate(retriever: Retriever, cases: list[EvalCase], *, k: int = 5, min_score: float = 0.0) -> EvalReport:
    hits, rr, misses = 0, 0.0, []
    for c in cases:
        passages = retriever.search(c.query, categories=c.categories, top_k=k, min_score=min_score)
        rank = next((i + 1 for i, p in enumerate(passages) if _match(p, c)), None)
        if rank:
            hits += 1
            rr += 1 / rank
        else:
            misses.append(c.query)
    n = len(cases) or 1
    return EvalReport(total=len(cases), hit_at_k=hits / n, mrr=rr / n, k=k, misses=misses)
