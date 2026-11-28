import re
from statistics import median
from typing import Optional

_STOPWORDS = {
    "a", "o", "as", "os", "um", "uma", "uns", "umas", "de", "do", "da", "dos", "das",
    "em", "no", "na", "nos", "nas", "por", "para", "com", "sem", "sobre", "entre",
    "e", "ou", "que", "se", "ser", "ter", "haver", "este", "esta", "esses", "essas",
    "aquele", "aquela", "isto", "isso", "aquilo", "qual", "quais", "como", "quando",
    "onde", "muito", "muita", "mais", "menos", "também", "tambem", "já", "ja",
    "outro", "outra", "outros", "outras", "todo", "toda", "todos", "todas",
    "aquisicao", "aquisição", "contratacao", "contratação", "fornecimento",
    "prestacao", "prestação", "servicos", "serviços", "objeto", "valor",
    "lote", "item", "unidades", "unidade", "ref", "referencia", "referência",
    "edital", "pregao", "pregão", "dispensa", "eletronica", "eletrônica",
}

_QTD_REGEX = re.compile(
    r'(?<!\d)(\d{1,6})\s*(unidades?|uds?\.?|un\.?|cadernos?|canetas?|pneus?|toners?|'
    r'kg|m[³2]|pe[çc]as?|itens?|caixas?|pacotes?|rolos?|metros?|litros?|'
    r'sacos?|fardos?|pares?|kits?|conjuntos?|resmas?|folhas?|garrafas?|frascos?)\b',
    re.IGNORECASE
)

def extrair_keywords(objeto: Optional[str], max_keywords: int = 6, min_len: int = 4) -> list:
    if not objeto:
        return []
    s = objeto.lower()

    s = re.sub(r"[^a-záàâãéêíóôõúç0-9\s-]", " ", s)
    tokens = [t for t in s.split() if len(t) >= min_len and t not in _STOPWORDS]
    if not tokens:
        return []

    visto = {}
    for tok in tokens:
        visto[tok] = visto.get(tok, 0) + 1

    return sorted(visto.keys(), key=lambda t: (-visto[t], t))[:max_keywords]

def extrair_quantidade(objeto: Optional[str]) -> Optional[int]:
    if not objeto:
        return None
    m = _QTD_REGEX.search(objeto)
    if not m:
        return None
    try:
        q = int(m.group(1))
        return q if 1 <= q <= 1_000_000 else None
    except (ValueError, TypeError):
        return None

def similaridade_objeto(obj_a: Optional[str], obj_b: Optional[str], min_overlap: int = 2) -> float:
    ka = set(extrair_keywords(obj_a, max_keywords=10))
    kb = set(extrair_keywords(obj_b, max_keywords=10))
    if not ka or not kb:
        return 0.0
    inter = len(ka & kb)
    if inter < min_overlap:
        return 0.0

    union = len(ka | kb)
    return inter / union if union else 0.0

def calcular_preco_mediano(precos: list) -> Optional[float]:
    pp = [float(p) for p in precos if p is not None and float(p) > 0]
    if not pp:
        return None
    return float(median(pp))

def _extrair_preco_unitario_contrato(c: dict, qty_alvo: Optional[int]) -> Optional[float]:
    valor_total = (c.get("valorGlobal") or c.get("valorInicial")
                   or c.get("valor_total") or c.get("valor"))
    try:
        v = float(valor_total or 0)
    except (TypeError, ValueError):
        return None
    if v <= 0:
        return None
    obj_c = c.get("objetoContrato") or c.get("objeto") or ""
    qty_c = extrair_quantidade(obj_c)
    qty_usar = qty_alvo or qty_c or 1
    return round(v / qty_usar, 2)

def filtrar_contratos_similares(contratos: list, objeto_alvo: str,
                                min_similaridade: float = 0.15) -> list:
    if not contratos:
        return []
    out = []
    for c in contratos:
        obj_c = c.get("objetoContrato") or c.get("objeto") or ""
        sim = similaridade_objeto(objeto_alvo, obj_c)
        if sim >= min_similaridade:
            out.append((sim, c))

    out.sort(key=lambda x: -x[0])
    return [c for _, c in out]

def buscar_precos_referencia(cfg, opp: dict, fetch_contratos_orgao_fn=None) -> dict:
    from agente_utils import sb_get
    import datetime as dt

    objeto = opp.get("objeto") or ""
    valor_ref_gov = float(opp.get("valor_referencia_gov") or 0)
    qty_alvo = extrair_quantidade(objeto)

    def _result(preco=None, precos=None, fonte=None, margem=None, motivo=None,
                valor_ref_un=None):
        return {
            "preco_referencia": preco,
            "precos_encontrados": precos or [],
            "fonte": fonte,
            "margem_teorica_pct": margem,
            "qty_alvo": qty_alvo,
            "valor_ref_unitario": valor_ref_un,
            "motivo": motivo,
        }

    if not objeto:
        return _result(motivo="objeto_vazio")

    precos_encontrados = []

    try:
        if opp.get("pncp_id"):
            hist = sb_get(cfg, f"historico_lances?pncp_id=eq.{opp['pncp_id']}&select=valor_lance&limit=20") or []
            for h in hist:
                v = h.get("valor_lance")
                if v is None:
                    continue
                preco_un = round(float(v) / (qty_alvo or 1), 2)
                if preco_un > 0:
                    precos_encontrados.append((preco_un, {"fonte": "historico_lances", "valor_total": float(v)}))
    except Exception:
        pass

    if fetch_contratos_orgao_fn is None:
        from orgao_runner import fetch_contratos_orgao
        fetch_contratos_orgao_fn = fetch_contratos_orgao

    try:

        cnpj_orgao = None
        if opp.get("orgao_id"):
            rows = sb_get(cfg, f"orgaos?id=eq.{opp['orgao_id']}&select=cnpj&limit=1") or []
            if rows:
                cnpj_orgao = rows[0].get("cnpj")
        if cnpj_orgao:
            hoy = dt.date.today()
            di = (hoy - dt.timedelta(days=365)).strftime("%Y%m%d")
            df = hoy.strftime("%Y%m%d")
            contratos = fetch_contratos_orgao_fn(cnpj_orgao, di, df) or []
            similares = filtrar_contratos_similares(contratos, objeto)[:20]
            for c in similares:
                preco_un = _extrair_preco_unitario_contrato(c, qty_alvo)
                if preco_un:
                    precos_encontrados.append((preco_un, {
                        "fonte": "historico_pncp",
                        "objeto_contrato": (c.get("objetoContrato") or c.get("objeto") or "")[:200],
                        "valor_total": float(c.get("valorGlobal") or c.get("valorInicial") or 0),
                        "cnpj_fornecedor": (c.get("niFornecedor") or c.get("cnpjFornecedor") or "")[:14],
                        "data": (c.get("dataAssinatura") or c.get("dataPublicacaoPncp") or "")[:10],
                    }))
    except Exception as e:

        precos_encontrados.append((0.0, {"fonte": "erro", "msg": str(e)[:100]}))

    precos_validos = [(p, m) for p, m in precos_encontrados if p and p > 0]

    if not precos_validos:
        return _result(motivo="sem_contratos_similares")

    apenas_precos = [p for p, _ in precos_validos]
    preco_med = calcular_preco_mediano(apenas_precos)

    fonte_principal = "historico_pncp"
    if all(m.get("fonte") == "historico_lances" for _, m in precos_validos):
        fonte_principal = "historico_lances"

    margem_pct = None
    valor_ref_un = None
    if qty_alvo and valor_ref_gov:
        valor_ref_un = round(valor_ref_gov / qty_alvo, 2)
        if preco_med and valor_ref_un > 0:
            margem_pct = round(((valor_ref_un - preco_med) / valor_ref_un) * 100, 2)

    motivo = None if margem_pct is not None else "sem_qty_alvo_para_margem"

    return _result(
        preco=preco_med,
        precos=precos_validos,
        fonte=fonte_principal,
        margem=margem_pct,
        motivo=motivo,
        valor_ref_un=valor_ref_un,
    )
