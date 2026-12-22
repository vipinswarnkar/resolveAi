"""Measure retrieval quality against a labelled question set.

    python scripts/eval_retrieval.py ../knowledge/eval.json [-k 5] [--min-score 0.0]

The file is ``{"cases": [{"query": ..., "expect_doc_id": ..., "expect_section": "Section 2(47)"}]}`` written by a
person who has read the ingested documents. Exit code 1 if any case misses.
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import get_settings  # noqa: E402
from app.integrations import factory  # noqa: E402
from app.rag.evaluate import EvalCase, evaluate  # noqa: E402
from app.rag.retrieve import Retriever  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cases", type=Path)
    ap.add_argument("-k", type=int, default=5)
    ap.add_argument("--min-score", type=float, default=0.0)
    args = ap.parse_args()
    cases = [EvalCase.model_validate(c) for c in json.loads(args.cases.read_text())["cases"]]
    r = Retriever(factory.get_embeddings(), factory.get_vector_store(), collection=get_settings().rag_collection)
    rep = evaluate(r, cases, k=args.k, min_score=args.min_score)
    print(f"cases={rep.total} hit@{rep.k}={rep.hit_at_k:.2f} mrr={rep.mrr:.2f}")
    for q in rep.misses:
        print(f"  MISS: {q}")
    return 0 if not rep.misses else 1


if __name__ == "__main__":
    raise SystemExit(main())
