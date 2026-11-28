"""Runs the Lambda handler with a fake PNCP API and a fake S3 client: no network, no AWS account."""
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "aws" / "function"), str(ROOT / "rag")]

import fetch_corpus  # noqa: E402
import handler  # noqa: E402


def row(n: int, objeto: str) -> dict:
    return {"numeroControlePNCP": f"id-{n}", "objetoCompra": objeto, "orgaoEntidade": {"razaoSocial": "Prefeitura"},
            "unidadeOrgao": {"municipioNome": "Caxias do Sul", "ufSigla": "RS"}, "modalidadeNome": "Pregão",
            "valorTotalEstimado": 100.0, "dataPublicacaoPncp": "2026-11-27T10:00:00"}


class FakeS3:
    def __init__(self):
        self.puts = []

    def put_object(self, **kwargs):
        self.puts.append(kwargs)


calls = []
full_page = [row(i, f"Aquisição de pneus para a frota municipal, lote {i}") for i in range(fetch_corpus.PAGE_SIZE)]
pages = {1: full_page + [row(0, "duplicate id, must be dropped by collect")],
         2: [row(900, "Aquisição de pneus para a frota municipal, lote 0"),  # same object as id-0: dropped
             row(901, "curto"),  # under 30 characters: dropped by slim
             row(902, "Contratação de empresa para coleta de resíduos sólidos urbanos")]}


def fake_fetch(start, end, page):
    calls.append((start, end, page))
    return pages.get(page, [])


fetch_corpus.fetch_page = fake_fetch
fetch_corpus.time.sleep = lambda s: None
os.environ["BUCKET"] = "test-bucket"

s3 = FakeS3()
out = handler.handler({"day": "20261127"}, None, s3=s3)

assert calls == [("20261127", "20261127", 1), ("20261127", "20261127", 2)], f"stops after a short page: {calls}"
assert out == {"day": "20261127", "tenders": 51, "key": "pncp/20261127.json"}, out
put = s3.puts[0]
assert put["Bucket"] == "test-bucket" and put["Key"] == "pncp/20261127.json"
saved = json.loads(put["Body"])
assert len(saved) == 51 and saved[-1]["id"] == "id-902" and saved[0]["uf"] == "RS"

assert len(handler.yesterday()) == 8
try:
    handler.handler({"day": "2026-11-27"}, None, s3=FakeS3())
    raise AssertionError("a malformed day must be rejected")
except ValueError:
    pass

print("aws handler: ok")
