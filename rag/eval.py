"""Measures retrieval quality on rag/eval/queries.json and fails if it drops below the floors.

Each query is a paraphrase that avoids the tender's own wording; `relevant` is a regex over the tender object that
marks the ground truth. Needs DATABASE_URL (Postgres with pgvector); ingests the corpus first.
"""
import json
import re
import sys

import rag

# Floors sit one query (~0.07) below the measured hybrid run; hybrid must also never lose to vector-only.
FLOORS = {"hybrid": {"hit@5": 0.79, "mrr": 0.74}}


def metrics(conn, queries: list[dict], docs: list[dict], mode: str) -> dict:
    hit = recall = mrr = 0.0
    for q in queries:
        relevant = {d["id"] for d in docs if re.search(q["relevant"], d["objeto"], re.I)}
        ranks = [r for r, i in enumerate(rag.search_ids(conn, q["query"], mode=mode)) if i in relevant]
        hit += bool(ranks)
        recall += len(ranks) / min(5, len(relevant))
        mrr += 1 / (ranks[0] + 1) if ranks else 0
    n = len(queries)
    return {"hit@5": round(hit / n, 2), "recall@5": round(recall / n, 2), "mrr": round(mrr / n, 2)}


def main() -> None:
    assert rag.rrf(["a", "b"], ["b", "c"])[0] == "b", "RRF must reward a document found by both retrievers"
    docs = json.loads((rag.HERE / "data" / "editais.json").read_text(encoding="utf-8"))
    queries = json.loads((rag.HERE / "eval" / "queries.json").read_text(encoding="utf-8"))
    with rag.connect() as conn:
        rag.ingest(conn, docs)
        results = {mode: metrics(conn, queries, docs, mode) for mode in ("fts", "vector", "hybrid")}
    print(f"{len(queries)} queries over {len(docs)} tenders\n| mode | hit@5 | recall@5 | MRR |\n|---|---|---|---|")
    for mode, m in results.items():
        print(f"| {mode} | {m['hit@5']} | {m['recall@5']} | {m['mrr']} |")
    failed = [f"{mode} {k} {results[mode][k]} < {v}" for mode, f in FLOORS.items() for k, v in f.items()
              if results[mode][k] < v]
    failed += [f"hybrid {k} {results['hybrid'][k]} < vector {results['vector'][k]}" for k in ("hit@5", "mrr")
               if results["hybrid"][k] < results["vector"][k]]
    if failed:
        sys.exit("Below floor: " + "; ".join(failed))


if __name__ == "__main__":
    main()
