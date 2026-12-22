"""Lexical reranking (BM25 over the retrieved candidate pool) and rank fusion with the vector order.

Dense embeddings are good at meaning and weak at exact legal terms ("Section 39", "e-commerce entity", a statute's
defined words). BM25 is the opposite. Fusing the two ranks (weighted reciprocal-rank fusion) is a standard, cheap hybrid
that needs no extra model or service. It only *reorders* the candidates the vector search returned: it never adds a
passage, and the reported ``score`` of each passage stays the vector similarity.

Whether it helps on a given corpus is an empirical question: ``scripts/eval_retrieval.py --compare`` measures both
orderings on your labelled questions. It is off by default (``RAG_RERANK=none``).
"""
from __future__ import annotations

import math
import re
from collections import Counter

_TOKEN = re.compile(r"\w+", re.UNICODE)
_STOP = frozenset("""a an and are as at be by for from has have in is it its of on or that the their this to was were
will with shall may any such not no under per""".split())
RRF_K = 60


def tokens(text: str) -> list[str]:
    out = []
    for t in _TOKEN.findall(text.lower()):
        if t in _STOP or len(t) < 2:
            continue
        if len(t) > 3 and t.endswith("s") and not t.endswith("ss"):
            t = t[:-1]  # plural -> singular; deliberately crude, the same rule is applied to query and passages
        out.append(t)
    return out


def bm25(query: str, docs: list[str], *, k1: float = 1.5, b: float = 0.75) -> list[float]:
    """BM25 scores of ``docs`` for ``query``; IDF comes from the pool itself, which is all that is available."""
    q = list(dict.fromkeys(tokens(query)))
    toks = [tokens(d) for d in docs]
    n = len(docs)
    if not q or not n:
        return [0.0] * n
    avg = (sum(len(t) for t in toks) / n) or 1.0
    df = Counter(w for t in toks for w in set(t))
    scores = []
    for t in toks:
        tf, dl, s = Counter(t), len(t), 0.0
        for w in q:
            if not tf[w]:
                continue
            idf = math.log(1 + (n - df[w] + 0.5) / (df[w] + 0.5))
            s += idf * tf[w] * (k1 + 1) / (tf[w] + k1 * (1 - b + b * dl / avg))
        scores.append(s)
    return scores


def fuse(n: int, lexical: list[float], *, weight: float = 0.5) -> list[int]:
    """Order indices ``0..n-1`` (given in vector order) by weighted RRF of vector rank and lexical rank.

    Passages with no lexical match share the last lexical rank, so they are neither promoted nor dropped."""
    if not 0.0 <= weight <= 1.0:
        raise ValueError("weight must be between 0 and 1")
    lex_order = sorted(range(n), key=lambda i: -lexical[i])
    lex_rank = {i: r for r, i in enumerate(lex_order)}
    for i in range(n):
        if lexical[i] <= 0:
            lex_rank[i] = n
    score = [(1 - weight) / (RRF_K + i) + weight / (RRF_K + lex_rank[i]) for i in range(n)]
    return sorted(range(n), key=lambda i: (-score[i], i))
