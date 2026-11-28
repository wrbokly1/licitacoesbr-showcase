"""Downloads a sample of public tenders from the PNCP open API into rag/data/editais.json.

Usage: python rag/fetch_corpus.py [start YYYYMMDD] [end YYYYMMDD] [pages]
Only public fields are kept: control number, buyer (a public body), place, type, estimated value and the purchase object.
"""
import json
import sys
import time
import urllib.request
from pathlib import Path

API = "https://pncp.gov.br/api/consulta/v1/contratacoes/publicacao"
OUT = Path(__file__).parent / "data" / "editais.json"
PAGE_SIZE = 50


def fetch_page(start: str, end: str, page: int) -> list[dict]:
    url = (f"{API}?dataInicial={start}&dataFinal={end}&codigoModalidadeContratacao=6"
           f"&pagina={page}&tamanhoPagina={PAGE_SIZE}")
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "licitacoesbr-showcase"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        if resp.status == 204:  # PNCP answers 204 with an empty body when a day has no tenders
            return []
        return json.load(resp).get("data", [])


def slim(row: dict) -> dict | None:
    objeto = " ".join((row.get("objetoCompra") or "").split())
    if len(objeto) < 30:
        return None
    unidade = row.get("unidadeOrgao") or {}
    return {
        "id": row["numeroControlePNCP"],
        "orgao": (row.get("orgaoEntidade") or {}).get("razaoSocial"),
        "municipio": unidade.get("municipioNome"),
        "uf": unidade.get("ufSigla"),
        "modalidade": row.get("modalidadeNome"),
        "valor_estimado": row.get("valorTotalEstimado"),
        "publicado_em": (row.get("dataPublicacaoPncp") or "")[:10],
        "objeto": objeto,
        "url": f"https://pncp.gov.br/app/editais/{row['numeroControlePNCP']}",
    }


def collect(start: str, end: str, pages: int) -> list[dict]:
    """Fetches up to `pages` pages, dropping repeated ids and repeated purchase objects."""
    seen, docs = set(), []
    for page in range(1, pages + 1):
        rows = fetch_page(start, end, page)
        for row in rows:
            doc = slim(row)
            if doc and doc["id"] not in seen and doc["objeto"].lower() not in seen:
                seen.update({doc["id"], doc["objeto"].lower()})
                docs.append(doc)
        if len(rows) < PAGE_SIZE:
            break
        time.sleep(1)
    return docs


def main() -> None:
    args = sys.argv[1:]
    start = args[0] if len(args) > 0 else "20261117"
    end = args[1] if len(args) > 1 else "20261121"
    pages = int(args[2]) if len(args) > 2 else 8
    docs = collect(start, end, pages)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(docs, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(docs)} tenders -> {OUT}")


if __name__ == "__main__":
    main()
