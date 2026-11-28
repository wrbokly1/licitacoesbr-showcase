"""Retrieval-augmented search over public tenders: pgvector + Portuguese full-text search, fused with RRF.

Usage:
  python rag/rag.py ingest                 # loads rag/data/editais.json into DATABASE_URL
  python rag/rag.py ask "question" [--uf SP]
The answer step calls DeepSeek only when DEEPSEEK_API_KEY is set; otherwise it prints the retrieved tenders.
"""
import json
import os
import sys
from pathlib import Path

import psycopg

HERE = Path(__file__).parent
MODEL = "sentence-transformers/paraphrase-multilingual-mpnet-base-v2"
RRF_K = 60
POOL = 50
COMMON_DF = 0.05  # a term in more than 1 of every 20 tenders carries no signal for full-text search

_embedder = None


def embed(texts: list[str]) -> list[list[float]]:
    global _embedder
    if _embedder is None:
        from fastembed import TextEmbedding
        _embedder = TextEmbedding(MODEL, cache_dir=os.environ.get("RAG_MODEL_CACHE", str(HERE / ".models")))
    return [v.tolist() for v in _embedder.embed(texts)]


def vec(v: list[float]) -> str:
    return "[" + ",".join(f"{x:.6f}" for x in v) + "]"


def connect() -> psycopg.Connection:
    conn = psycopg.connect(os.environ["DATABASE_URL"], autocommit=True)
    conn.execute("SET hnsw.ef_search = 100")  # HNSW stops at ef_search rows before the uf filter; default 40 < POOL
    return conn


def ingest(conn: psycopg.Connection, docs: list[dict]) -> int:
    conn.execute((HERE / "schema.sql").read_text(encoding="utf-8"))
    vectors = embed([d["objeto"] for d in docs])
    with conn.cursor() as cur:
        cur.executemany(
            """INSERT INTO editais_rag (id, orgao, municipio, uf, valor_estimado, publicado_em, url, objeto, embedding)
               VALUES (%s, %s, %s, %s, %s, nullif(%s, '')::date, %s, %s, %s::vector)
               ON CONFLICT (id) DO UPDATE SET objeto = excluded.objeto, embedding = excluded.embedding""",
            [(d["id"], d["orgao"], d["municipio"], d["uf"], d["valor_estimado"], d["publicado_em"],
              d["url"], d["objeto"], vec(v)) for d, v in zip(docs, vectors)],
        )
    return len(docs)


def _vector_ids(conn, query: str, uf: str | None) -> list[str]:
    return [r[0] for r in conn.execute(
        """SELECT id FROM editais_rag WHERE (%(uf)s::text IS NULL OR uf = %(uf)s)
           ORDER BY embedding <=> %(v)s::vector LIMIT %(n)s""",
        {"v": vec(embed([query])[0]), "uf": uf, "n": POOL})]


def _fts_ids(conn, query: str, uf: str | None) -> list[str]:
    # OR the query terms (a question rarely has every word of the tender), but drop terms found in more than
    # COMMON_DF of the tenders: words like "compra" or "manutenção" match everything and drown the real hits.
    # ponytail: ts_stat scans the whole table per query; materialize the common lexemes if the corpus grows.
    return [r[0] for r in conn.execute(
        """WITH common AS (SELECT word FROM ts_stat('SELECT fts FROM editais_rag')
                           WHERE ndoc > %(df)s * (SELECT count(*) FROM editais_rag)),
                q AS (SELECT string_agg(quote_literal(lex), ' | ')::tsquery AS t
                      FROM unnest(tsvector_to_array(to_tsvector('portuguese', %(q)s))) AS lex
                      WHERE lex NOT IN (SELECT word FROM common))
           SELECT id FROM editais_rag, q WHERE q.t IS NOT NULL AND fts @@ q.t AND (%(uf)s::text IS NULL OR uf = %(uf)s)
           ORDER BY ts_rank(fts, q.t) DESC LIMIT %(n)s""",
        {"q": query, "uf": uf, "n": POOL, "df": COMMON_DF})]


def rrf(*rankings: list[str]) -> list[str]:
    score: dict[str, float] = {}
    for ranking in rankings:
        for rank, doc_id in enumerate(ranking):
            score[doc_id] = score.get(doc_id, 0) + 1 / (RRF_K + rank + 1)
    return sorted(score, key=score.get, reverse=True)


def search_ids(conn, query: str, mode: str = "hybrid", uf: str | None = None, k: int = 5) -> list[str]:
    if mode == "vector":
        return _vector_ids(conn, query, uf)[:k]
    if mode == "fts":
        return _fts_ids(conn, query, uf)[:k]
    return rrf(_vector_ids(conn, query, uf), _fts_ids(conn, query, uf))[:k]


def fetch(conn, ids: list[str]) -> list[dict]:
    rows = conn.execute(
        "SELECT id, orgao, municipio, uf, valor_estimado, url, objeto FROM editais_rag WHERE id = ANY(%s)", (ids,))
    by_id = {r[0]: dict(zip(("id", "orgao", "municipio", "uf", "valor_estimado", "url", "objeto"), r)) for r in rows}
    return [by_id[i] for i in ids]


def build_prompt(question: str, hits: list[dict]) -> str:
    sources = "\n".join(f"[{n}] {h['orgao']} ({h['municipio']}/{h['uf']}): {h['objeto']}"
                        for n, h in enumerate(hits, 1))
    return ("Responda em português usando apenas as licitações abaixo e cite cada uma como [n]. "
            "Se nenhuma responder à pergunta, diga isso.\n\n"
            f"Licitações:\n{sources}\n\nPergunta: {question}")


def answer(question: str, hits: list[dict]) -> str | None:
    key = os.environ.get("DEEPSEEK_API_KEY")
    if not key:
        return None
    import urllib.request
    body = json.dumps({"model": "deepseek-chat", "temperature": 0,
                       "messages": [{"role": "user", "content": build_prompt(question, hits)}]}).encode()
    req = urllib.request.Request("https://api.deepseek.com/chat/completions", data=body,
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.load(resp)["choices"][0]["message"]["content"]


def main() -> None:
    args = sys.argv[1:]
    with connect() as conn:
        if args[:1] == ["ingest"]:
            docs = json.loads((HERE / "data" / "editais.json").read_text(encoding="utf-8"))
            print(f"{ingest(conn, docs)} tenders indexed")
        elif args[:1] == ["ask"] and len(args) >= 2:
            uf = args[args.index("--uf") + 1] if "--uf" in args else None
            hits = fetch(conn, search_ids(conn, args[1], uf=uf))
            for n, h in enumerate(hits, 1):
                print(f"[{n}] {h['uf']} {h['objeto'][:120]}\n    {h['url']}")
            text = answer(args[1], hits)
            if text:
                print("\n" + text)
        else:
            sys.exit(__doc__)


if __name__ == "__main__":
    main()
