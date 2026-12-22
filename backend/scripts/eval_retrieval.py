"""Measure retrieval quality against a labelled question set.

    python scripts/eval_retrieval.py ../knowledge/eval.json [-k 5] [--min-score 0.0] [--compare] [--json out.json]

The file is ``{"cases": [{"query": ..., "expect_doc_id": ..., "expect_section": "Section 2(47)"}]}`` written by a
person who has read the ingested documents (see knowledge/README.md). ``--compare`` runs the cases with reranking off
and with the lexical (BM25) hybrid so ``RAG_RERANK`` can be chosen on evidence. Exit code 1 if any case fails.
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import get_settings  # noqa: E402
from app.integrations import factory  # noqa: E402
from app.rag.evaluate import EvalCase, compare  # noqa: E402
from app.rag.retrieve import Retriever  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cases", type=Path)
    ap.add_argument("-k", type=int, default=5)
    ap.add_argument("--min-score", type=float, default=0.0)
    ap.add_argument("--compare", action="store_true", help="evaluate rerank=none and rerank=lexical side by side")
    ap.add_argument("--json", type=Path, help="write the full per-case report here")
    args = ap.parse_args()
    cfg = get_settings()
    cases = [EvalCase.model_validate(c) for c in json.loads(args.cases.read_text())["cases"]]
    emb, store = factory.get_embeddings(), factory.get_vector_store()
    mk = lambda mode: Retriever(emb, store, collection=cfg.rag_collection, rerank=mode,  # noqa: E731
                                rerank_weight=cfg.rag_rerank_weight)
    modes = {"none": mk("none"), "lexical": mk("lexical")} if args.compare else {cfg.rag_rerank: mk(cfg.rag_rerank)}
    reports = compare(modes, cases, k=args.k, min_score=args.min_score)
    failed = False
    for name, rep in reports.items():
        print(f"[rerank={name}] cases={rep.total} hit@{rep.k}={rep.hit_at_k:.2f} mrr={rep.mrr:.2f} "
              f"precision={rep.mean_precision:.2f}")
        for q in rep.misses:
            print(f"  FAIL: {q}")
        failed = failed or bool(rep.misses)
    if args.json:
        args.json.write_text(json.dumps({n: r.as_dict() for n, r in reports.items()}, indent=2))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
