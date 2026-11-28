from __future__ import annotations

import io
import re
import unicodedata

import requests

PNCP_INTEGRACAO = "https://pncp.gov.br/api/pncp/v1"

UA = {
    "User-Agent": "Mozilla/5.0 (compatible; LicitacoesBR/2.0)",
    "Accept": "application/json",
}

CAP_BYTES_PDF = 8 * 1024 * 1024
MIN_CHARS_TEXTO = 200

PDF_RELEVANCIA = [

    (r"proposta[_\s]+(readequada|vencedora|comercial|final)", 100, "proposta_vencedora"),
    (r"homolog",                              95, "termo_homologacao"),
    (r"adjudic",                              90, "termo_adjudicacao"),
    (r"\bproposta\b",                         90, "proposta"),
    (r"ata[_\s]+de[_\s]+(sess|realiz)",       85, "ata_sessao"),
    (r"\bata\b",                              60, "ata_outros"),
    (r"resultado",                            55, "resultado"),
    (r"mapa[_\s]+de[_\s]+pre",                40, "mapa_preco"),
    (r"habilita",                             30, "habilitacao"),
]

def norm(s: str) -> str:
    if not s:
        return ""
    n = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii").lower()
    return n.replace("_", " ")

def listar_arquivos(cnpj_orgao: str, ano: int, seq: int, timeout: int = 25) -> list[dict]:
    url = f"{PNCP_INTEGRACAO}/orgaos/{cnpj_orgao}/compras/{ano}/{seq}/arquivos"
    try:
        r = requests.get(url, headers=UA, timeout=timeout)
        if r.status_code != 200:
            return []
        return r.json() or []
    except Exception:
        return []

def rankear_pdfs(arquivos: list[dict], apenas: str | None = None) -> list[tuple[int, str, dict]]:
    rank = []
    for a in arquivos:
        nome = norm(f"{a.get('titulo', '')} {a.get('tipoDocumentoNome', '')}")
        best_score, best_label = 0, ""
        for pat, sc, lbl in PDF_RELEVANCIA:
            if re.search(pat, nome) and sc > best_score:
                best_score, best_label = sc, lbl
        if best_score > 0 and (apenas is None or best_label == apenas):
            rank.append((best_score, best_label, a))
    rank.sort(key=lambda x: -x[0])
    return rank

def baixar_pdf(arquivo: dict, timeout: int = 60, cap_bytes: int = CAP_BYTES_PDF) -> bytes | None:
    url = arquivo.get("url") or arquivo.get("uri")
    if not url:
        return None
    try:
        r = requests.get(url, headers={"User-Agent": UA["User-Agent"]}, timeout=timeout,
                         stream=True)
        if r.status_code != 200:
            return None
        buf = bytearray()
        for chunk in r.iter_content(8192):
            buf.extend(chunk)
            if len(buf) > cap_bytes:
                break
        return bytes(buf)
    except Exception:
        return None

def _texto_de_pdf(pdf_bytes: bytes, max_paginas: int) -> str:
    try:
        import pdfplumber
    except ImportError:
        return ""
    out = []
    try:
        with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
            for i, page in enumerate(pdf.pages):
                if i >= max_paginas:
                    break
                txt = page.extract_text() or ""
                if txt:
                    out.append(txt)
    except Exception:
        return ""
    return "\n".join(out).strip()

def extrair_texto_pdf(dados: bytes, max_paginas: int = 15) -> str:
    if not dados:
        return ""
    if dados[:2] == b"PK":
        import zipfile
        partes = []
        try:
            with zipfile.ZipFile(io.BytesIO(dados)) as z:
                nomes = [n for n in z.namelist() if n.lower().endswith(".pdf")]
                for n in nomes[:5]:
                    try:
                        t = _texto_de_pdf(z.read(n), max_paginas)
                    except Exception:
                        continue
                    if t:
                        partes.append(t)
        except Exception:
            return ""
        full = "\n".join(partes).strip()
    else:
        full = _texto_de_pdf(dados, max_paginas)
    return full if len(full) >= MIN_CHARS_TEXTO else ""

_RE_PNCP_ID = re.compile(r"^(\d{14})-\d+-(\d+)/(\d{4})(?:#i(\d+))?$")

def partes_pncp_id(pncp_id: str) -> tuple[str, int, int] | None:
    m = _RE_PNCP_ID.match((pncp_id or "").strip())
    if not m:
        return None
    return m.group(1), int(m.group(3)), int(m.group(2))

def item_do_pncp_id(pncp_id: str) -> int | None:
    m = _RE_PNCP_ID.match((pncp_id or "").strip())
    return int(m.group(4)) if (m and m.group(4)) else None
