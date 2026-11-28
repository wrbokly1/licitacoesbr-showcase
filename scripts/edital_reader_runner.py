import datetime as dt
import json
import os
import re
import sys
import time
import urllib.request

import requests

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from agente_utils import (call_deepseek, get_param, load_config, log, sb_get,
                          sb_patch, sb_post, sb_delete, sistema_pode_operar, telegram, wake_agent,
                          adicionar_descarte_cache, pncp_dt_utc, notificar,
                          piso_categoria)

from categoria_canonica import (objeto_para_categorias, form_para_canonicas,
                                categoria_comum_lote)

MAX_OPPS_POR_RUN = 25
CLAUDE_VISION_MAX_PAGES = 10

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EDITAL_TMP_DIR = os.path.join(PROJECT_ROOT, "tmp", "edital_pdfs")
os.makedirs(EDITAL_TMP_DIR, exist_ok=True)

def fetch_edital_texto(cfg, opp_id, timeout=60):
    webapp_url = get_param(cfg, "webapp_url", "http://localhost:3000")
    url = f"{webapp_url}/api/editais/{opp_id}/texto"
    try:
        r = requests.get(url, timeout=timeout)
        if r.status_code != 200:
            return {"error": f"HTTP {r.status_code}: {r.text[:200]}"}
        return r.json()
    except Exception as e:
        return {"error": f"{type(e).__name__}: {str(e)[:120]}"}

def baixar_pdf_binario(cfg, opp_id, timeout=60, seq=None):
    webapp_url = get_param(cfg, "webapp_url", "http://localhost:3000")
    url = f"{webapp_url}/api/editais/{opp_id}/pdf-binary"
    if seq is not None:
        url += f"?seq={seq}"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            if r.status != 200:
                return None
            data = r.read()

        nome = f"edital_{opp_id}{('_' + str(seq)) if seq is not None else ''}.pdf"
        path = os.path.join(EDITAL_TMP_DIR, nome)
        with open(path, "wb") as f:
            f.write(data)
        return path
    except Exception as e:
        log(f"  [pdf_binario] erro: {type(e).__name__} {str(e)[:120]}")
        return None

def _mesclar_ocr_specs(cfg, opp_id, pncp_id, edital, texto):
    ocr_docs = edital.get("docs_specs_ocr") or []
    if not ocr_docs:
        return texto
    if (get_param(cfg, "ocr_tr_escaneado_ativo", "true") or "true").lower() != "true":
        return texto
    try:
        max_docs = int(get_param(cfg, "ocr_tr_escaneado_max_docs", "2") or "2")
    except (TypeError, ValueError):
        max_docs = 2
    try:
        from claude_vision_pdf import ocr_texto_pdf
    except Exception as e:
        log(f"  {pncp_id}: OCR specs — import falhou: {e}")
        return texto
    partes_ocr = []
    for d in ocr_docs[:max_docs]:
        seq = d.get("seq")
        if seq is None:
            continue
        pages = d.get("pages") or 0

        try:
            teto = int(get_param(cfg, "ocr_tr_escaneado_timeout_teto_s", "600") or "600")
        except (TypeError, ValueError):
            teto = 600
        to = max(300, min(teto, pages * 25 + 60))
        log(f"  {pncp_id}: OCR doc specs escaneado seq={seq} '{str(d.get('titulo'))[:50]}' "
            f"({d.get('motivo')}, {pages}pág, {d.get('len')}ch legibles, timeout={to}s)...")
        pdf_path = baixar_pdf_binario(cfg, opp_id, seq=seq)
        if not pdf_path:
            log(f"  {pncp_id}: OCR — no pude bajar seq={seq}")
            continue
        try:
            ocr_txt = ocr_texto_pdf(pdf_path, timeout=to)
        finally:
            try:
                os.unlink(pdf_path)
            except Exception:
                pass
        if ocr_txt:
            partes_ocr.append(f"\n===== DOCUMENTO OCR: {d.get('titulo')} ({d.get('tipo')}) =====\n{ocr_txt}")
            log(f"  {pncp_id}: OCR seq={seq} → +{len(ocr_txt)} chars transcritos")
        else:
            log(f"  {pncp_id}: OCR seq={seq} → ilegível/vazio")
    if not partes_ocr:
        return texto
    return (texto + "\n" + "\n".join(partes_ocr)).strip()

def _persistir_itens_rejeitados(cfg, opp_id, filas, motivo_opp):
    if not filas:
        return
    _agora = dt.datetime.now(dt.timezone.utc).isoformat()
    prontas = []
    for f in filas:
        g = dict(f)
        g["descartado"] = True
        g.setdefault("descarte_motivo", None)
        if not g.get("descarte_motivo"):
            g["descarte_motivo"] = "opp descartada: nenhum item participável"[:120]
        g["descartado_em"] = g.get("descartado_em") or _agora
        prontas.append(g)

    todas = set()
    for g in prontas:
        todas |= set(g.keys())
    for g in prontas:
        for k in todas:
            g.setdefault(k, None)

    _ja = {}
    try:
        for _i in (sb_get(cfg, "oportunidade_itens?select=numero_item,descartado,descarte_motivo,descartado_em"
                               f"&oportunidade_id=eq.{opp_id}&limit=1000") or []):
            _ja[_i.get("numero_item")] = _i
    except Exception:
        _ja = {}
    for g in prontas:
        _v = _ja.get(g.get("numero_item")) or {}
        if _v.get("descartado") and (_v.get("descarte_motivo") or "").strip():
            g["descarte_motivo"] = _v["descarte_motivo"]
            g["descartado_em"] = _v.get("descartado_em") or g.get("descartado_em")
    try:
        sb_post(cfg, "oportunidade_itens?on_conflict=oportunidade_id,numero_item", prontas)
    except Exception as e:

        log(f"  [evidência] opp {opp_id}: não gravei os ítens rejeitados "
            f"({type(e).__name__} {str(e)[:80]})")
        return
    try:
        sb_patch(cfg, f"oportunidades?id=eq.{opp_id}",
                 {"prazo_validacao_motivo": motivo_opp[:300]})
    except Exception:
        pass

def _categorias_fornecedores_ativos(cfg):
    try:
        sel = form_para_canonicas(json.loads(
            get_param(cfg, "scout_categorias_selecionadas", "[]") or "[]"))
        if sel:
            return sel
    except Exception:
        pass
    cats = set()
    try:
        mc = sb_get(cfg, "marcas_lideres?decisao_operador=eq.aceito&status_canal=eq.aprovado_ativo&select=categorias") or []
        for m in mc:
            cats |= form_para_canonicas(m.get("categorias"))
    except Exception:
        pass
    return cats

def _texto_para_classif(texto, cap_inicio=28000, cap_specs=26000):
    if len(texto) <= cap_inicio:
        return texto
    inicio = texto[:cap_inicio]
    resto = texto[cap_inicio:]
    rl = resto.lower()
    marcadores = ("termo de refer", "especificaç", "especificac", "descrição detalhada",
                  "descricao detalhada", "anexo i", "requisitos técnicos", "requisitos tecnicos",
                  "características mínimas", "caracteristicas minimas")
    janelas, usados = [], []
    for m in marcadores:
        start = 0
        while sum(len(j) for j in janelas) < cap_specs:
            i = rl.find(m, start)
            if i < 0:
                break
            ini, fim = max(0, i - 500), min(len(resto), i + 6000)
            if not any(ini < ufim and fim > uini for uini, ufim in usados):
                janelas.append(resto[ini:fim])
                usados.append((ini, fim))
            start = i + len(m)
        if sum(len(j) for j in janelas) >= cap_specs:
            break
    if not janelas:
        return texto[:cap_inicio + cap_specs]
    return (inicio + "\n\n[... TRECHOS DE ESPECIFICAÇÕES (TR/ANEXOS) DO MESMO EDITAL ...]\n\n"
            + "\n---\n".join(janelas)[:cap_specs])

_DESC_NEGACAO = (
    "não há", "nao há", "não ha", "nao ha",
    "não consta", "nao consta", "não informado", "nao informado",
    "não especificado", "nao especificado", "não detalhado", "nao detalhado",
    "sem especificaç", "sem descriç", "não foi possível", "nao foi possivel",
)

_DESC_REFERENCIA = (
    "conforme edital", "conforme anexo", "conforme termo de referência",
    "conforme o edital", "ver edital", "ver anexo", "remete ao", "remete-se",
)

def _desc_util(txt):
    t = (txt or "").strip().lower()
    if len(t) < 10:
        return False

    if any(0 <= t.find(p) <= 30 for p in _DESC_NEGACAO):
        return False

    for p in _DESC_REFERENCIA:
        i = t.find(p)
        if i >= 0 and len(t[:i].strip(" ,;:.-")) < 12:
            return False
    return True

def _kw_edital_confirma(cfg, opp, produtos_detalhados):
    if (get_param(cfg, "scout_kw_confirma_no_edital", "true") or "true").lower() != "true":
        return True, ""
    try:
        cats_sel = form_para_canonicas(json.loads(
            get_param(cfg, "scout_categorias_selecionadas", "[]") or "[]"))
        kws_por_cat = {}
        for _cf, _ks in (json.loads(get_param(cfg, "scout_keywords_por_categoria", "{}") or "{}")).items():
            for _cn in form_para_canonicas([_cf]):
                kws_por_cat.setdefault(_cn, [])
                kws_por_cat[_cn] += [str(k).strip().lower() for k in _ks if str(k).strip()]
    except Exception:
        return True, ""
    if not cats_sel or not kws_por_cat:
        return True, ""

    partes = [(opp.get("objeto") or "")]
    n_edital = 0
    for p in (produtos_detalhados or []):
        if not isinstance(p, dict):
            continue
        _antes = len(partes)
        for k in ("descricao_completa", "descricao_curta", "query_ml_sugerida", "nome"):
            if p.get(k):
                partes.append(str(p[k]))
        sc = p.get("specs_criticas")
        if isinstance(sc, list):
            partes += [str(s) for s in sc]
        if len(partes) > _antes:
            n_edital += 1

    if n_edital == 0:
        return True, ""
    texto = " ".join(partes).lower()
    if len(texto.strip()) < 25:
        return True, ""
    cats_txt = objeto_para_categorias(texto)
    matched = cats_txt & cats_sel
    if not matched:
        return True, ""
    faltam = []
    for cat in sorted(matched):
        kws = kws_por_cat.get(cat)
        if not kws:
            return True, ""
        if any(re.search(rf"\b{re.escape(kw)}s?\b", texto) for kw in kws):
            return True, ""
        faltam.append(cat)
    return False, (f"sem_keyword_no_edital: categoria(s) {','.join(faltam)} exigem keyword de "
                   f"Operador e o EDITAL não menciona nenhuma")

def _qtd_key(q):
    return round(float(q or 0), 3)

def _backfill_precos_sem_recriar(cfg, opp_id, pncp_id, itens_pncp, tr_texto):
    try:
        itens = sb_get(cfg, f"oportunidade_itens?oportunidade_id=eq.{opp_id}"
                            "&select=id,quantidade,valor_unitario_ref") or []
    except Exception:
        return False
    if not itens or any(i.get("valor_unitario_ref") for i in itens):
        return False
    _edital_lido = bool((tr_texto or "").strip())
    _pncp_consultado = bool(itens_pncp)
    _por_qtd = {}
    if _edital_lido:
        try:
            _rp = call_deepseek("extrair_precos_edital", {
                "tr_texto": (tr_texto or "")[:28000],
                "itens_conhecidos": [{"numero": i, "quantidade": it.get("quantidade")}
                                     for i, it in enumerate(itens, start=1)][:40],
            }, timeout=120) or {}
            _por_qtd = _indexar_por_qtd_global(_rp.get("itens") or [], ("valor_unitario",))
        except Exception as e:
            log(f"  [preço-edital] {pncp_id}: leitura falhou ({type(e).__name__}) — segue")
    n = 0
    for it in itens:
        _c = _por_qtd.get(_qtd_key(it.get("quantidade")))
        if _c is None:
            continue
        try:
            _q = _num_pos(it.get("quantidade"))
            sb_patch(cfg, f"oportunidade_itens?id=eq.{it['id']}",
                     {"valor_unitario_ref": _c,

                      "valor_total_ref": round(_c * _q, 2) if _q else None})
            n += 1
        except Exception:
            pass
    if n:
        log(f"  [preço-edital] {pncp_id}: {n} preço(s) recuperados do EDITAL (PNCP veio a zero)")
        return False
    if (get_param(cfg, "descartar_opp_sem_preco_referencia", "true") or "true").lower() != "true":
        return False

    if _pncp_consultado and _edital_lido:
        log(f"  [preço-edital] {pncp_id}: sem preço no PNCP ({len(itens_pncp)} itens) NEM no edital")
        return True
    log(f"  [preço-edital] {pncp_id}: sem preço, mas NÃO se descarta — "
        f"pncp_consultado={_pncp_consultado} edital_lido={_edital_lido}")
    return False

def _indexar_por_qtd_global(_lista, _campos_valor):
    _por_qtd = {}
    for _pi in (_lista or []):
        if not isinstance(_pi, dict):
            continue
        _v = next((_pi.get(_c) for _c in _campos_valor if _pi.get(_c) is not None), None)
        try:
            _q, _v = float(_pi.get("quantidade")), float(_v)
        except (TypeError, ValueError):
            continue
        if _q > 0 and _v > 0:
            _por_qtd.setdefault(_qtd_key(_q), []).append(_v)
    return {k: v[0] for k, v in _por_qtd.items() if len(v) == 1}

def _num_pos(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f > 0 else None

def _pncp_item_norm(i):
    if not isinstance(i, dict):
        return None

    def _pick(*chaves):
        for c in chaves:
            v = i.get(c)
            if v is not None:
                return v
        return None

    return {
        "numero_item": _pick("numero_item", "numeroItem"),
        "descricao": str(_pick("descricao", "descricaoItem") or "").strip()[:300],
        "quantidade": _pick("quantidade"),
        "valor_unitario_estimado": _pick("valor_unitario_estimado", "valorUnitarioEstimado"),
        "valor_total": _pick("valor_total", "valorTotal"),
        "unidade_medida": _pick("unidade_medida", "unidadeMedida"),
    }

def _fetch_compra_pncp(pncp_id, timeout=20):
    import re as _re
    import requests as _rq

    m = _re.match(r"^(\d{14})-1-(\d+)/(\d{4})(?:#i\d+)?$", (pncp_id or "").strip())
    if not m:
        return None
    cnpj, seq, ano = m.group(1), int(m.group(2)), m.group(3)
    url = f"https://pncp.gov.br/api/consulta/v1/orgaos/{cnpj}/compras/{ano}/{seq}"
    try:
        r = _rq.get(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
                                  "Accept": "application/json"}, timeout=timeout)
        if r.status_code != 200:
            return None
        d = r.json()
        return d if isinstance(d, dict) else None
    except Exception:
        return None

def _fetch_prazo_pncp(pncp_id, timeout=20):
    d = _fetch_compra_pncp(pncp_id, timeout=timeout)

    return pncp_dt_utc(d.get("dataEncerramentoProposta")) if d else None

_PONTUACAO = " 	" + chr(34) + chr(39) + ".,;:-"
_LOTE_NAO_CITACOES = frozenset({
    "lote", "grupo", "sim", "true", "agrupados", "itens agrupados", "lote unico", "lote único",
    "heuristica", "heurística", "n/a", "na", "none", "null", "-", "edital", "objeto",
})

_LOTE_EXPLICITO = (
    "lote unico", "lote único", "grupo unico", "grupo único", "por lote", "por grupo",
    "em lote", "do lote", "no lote", "de lote", "lote 1", "lote 01", "grupo 1", "grupo 01",
    "itens agrupados", "agrupados", "adjudicacao global", "adjudicação global",
    "preco global do lote", "preço global do lote", "valor global do lote",
)

_SO_CRITERIO = ("menor preco global", "menor preço global", "preco global", "preço global",
                "valor global", "global")

def _forca_evidencia_lote(motivo):
    if not _evidencia_de_lote(motivo):
        return None
    m = " ".join(str(motivo).split()).lower()

    if any(k in m for k in ("por item", "por unidade", "cada item", "item a item",
                            "itens separados", "individualmente", "separadamente")):
        return None
    if any(k in m for k in _LOTE_EXPLICITO):
        return "lote"
    if any(k in m for k in _SO_CRITERIO):
        return "duvida"
    return "lote"

def _evidencia_de_lote(motivo) -> bool:
    m = " ".join(str(motivo or "").split()).strip(_PONTUACAO)
    if len(m) < 12 or m.lower() in _LOTE_NAO_CITACOES:
        return False
    return len(m.split()) >= 3

def _compra_ja_adjudicada(compra) -> bool:
    if not isinstance(compra, dict):
        return False
    return compra.get("existeResultado") is True

def _decidir_espera_sem_edital(espera, agora, max_dias):
    esp = dict(espera) if isinstance(espera, dict) else {}
    desde_raw = esp.get("desde")
    desde = None
    if desde_raw:
        try:
            desde = dt.datetime.fromisoformat(str(desde_raw))
            if desde.tzinfo is None:
                desde = desde.replace(tzinfo=dt.timezone.utc)
        except Exception:
            desde = None
    if desde is None:
        return ({"desde": agora.isoformat(), "avisado_em": None}, False)
    if esp.get("avisado_em"):
        return (None, False)
    if (agora - desde).total_seconds() < max_dias * 86400:
        return (None, False)
    return ({**esp, "avisado_em": agora.isoformat()}, True)

def _acompanhar_espera_sem_edital(cfg, opp, disp):
    opp_id, pncp_id = opp["id"], opp.get("pncp_id", "?")
    agora = dt.datetime.now(dt.timezone.utc)
    patch = {}
    compra = _fetch_compra_pncp(pncp_id)
    try:
        cur = sb_get(cfg, f"oportunidades?id=eq.{opp_id}&select=edital_specs,"
                          "link_cadastro_resolvido,url&limit=1") or []
    except Exception:
        cur = []
    row = cur[0] if cur else {}
    specs = row.get("edital_specs") if isinstance(row.get("edital_specs"), dict) else {}

    if _compra_ja_adjudicada(compra):
        _vh = compra.get("valorTotalHomologado")
        log(f"  {pncp_id}: a compra JÁ TEM RESULTADO no PNCP "
            f"(homologado R$ {_vh}, modo '{compra.get('modoDisputaNome')}') → contratação direta "
            "já consumada, não há edital por que esperar → descartada")

        _sp = {k: v for k, v in specs.items() if k != "espera_sem_edital"}
        _sp["compra_adjudicada"] = {"verificado_em": agora.isoformat(),
                                    "valor_homologado": _vh,
                                    "modo_disputa": compra.get("modoDisputaNome")}
        try:
            sb_patch(cfg, f"oportunidades?id=eq.{opp_id}", {
                "status": "descartada",
                "edital_lido_em": agora.isoformat(),
                "edital_specs": _sp,
                "prazo_validacao_motivo": (
                    f"compra_ja_adjudicada_pncp: o PNCP já publicou resultado "
                    f"(valorTotalHomologado={_vh}, modoDisputa='{compra.get('modoDisputaNome')}') "
                    "— contratação direta fechada, sem disputa em que participar"),
            })
        except Exception as e:
            log(f"  [warn] {pncp_id}: PATCH do descarte por adjudicação falhou: {str(e)[:100]}")
        return "descartada"

    if not opp.get("prazo"):
        _iso = pncp_dt_utc(compra.get("dataEncerramentoProposta")) if compra else None
        if _iso:
            try:
                if dt.datetime.fromisoformat(_iso) > agora:
                    patch["prazo"] = _iso
                    log(f"  {pncp_id}: prazo recuperado do PNCP → {_iso[:16]} "
                        "(o gate de vencidas já pode fechá-la)")
                else:
                    log(f"  {pncp_id}: prazo do PNCP ({_iso[:16]}) está no passado → ignorado")
            except Exception:
                pass
        else:
            log(f"  {pncp_id}: PNCP não devolveu data de encerramento (mudo/caído) — segue sem prazo")

    max_dias = float(get_param(cfg, "edital_reader_espera_sem_edital_dias", "3") or 3)
    novo, avisar = _decidir_espera_sem_edital(specs.get("espera_sem_edital"), agora, max_dias)

    if novo and not avisar:
        patch["edital_specs"] = {**specs, "espera_sem_edital": novo}
    if patch:
        try:
            sb_patch(cfg, f"oportunidades?id=eq.{opp_id}", patch)
        except Exception as e:
            log(f"  [warn] {pncp_id}: PATCH da espera falhou: {str(e)[:100]}")
    if avisar:
        link = row.get("link_cadastro_resolvido") or row.get("url") or ""

        _dias = max_dias
        try:
            _d0 = dt.datetime.fromisoformat(str((novo or {}).get("desde")))
            if _d0.tzinfo is None:
                _d0 = _d0.replace(tzinfo=dt.timezone.utc)
            _dias = (agora - _d0).total_seconds() / 86400
        except Exception:
            pass
        _txt = (f"⏳ <b>Edital ainda não publicado</b> ({_dias:.0f} dias à espera)\n"
                f"Opp: <code>{pncp_id}</code>\n{(opp.get('objeto') or '')[:150]}\n\n"
                f"O órgão só pôs {len(disp)} trâmite(s) no PNCP, sem edital/TR. Os ítens já "
                "dizem o produto, por isso a opp segue <b>VIVA</b> — mas sem edital não há specs "
                "nem prazo para verificar.\n"
                + (f"\n🔗 {link}\n" if link else "")
                + "Revisá no portal e decidí se vale a pena seguir.")

        enviado = False
        try:
            enviado = bool(telegram(cfg, _txt, nivel="critico"))
        except Exception as e:
            log(f"  [warn] {pncp_id}: telegram rebentou: {type(e).__name__} {str(e)[:80]}")

        try:
            notificar(cfg, "informativo", "Edital ainda não publicado",
                      f"{pncp_id} — {(opp.get('objeto') or '')[:120]}. "
                      f"{_dias:.0f} dias à espera; o órgão só publicou trâmites no PNCP.",
                      nivel="alerta", requer_acao=True, oportunidade_id=opp_id,
                      action_url=f"/opp/{opp_id}")
        except Exception:
            pass
        if enviado:
            try:
                sb_patch(cfg, f"oportunidades?id=eq.{opp_id}",
                         {"edital_specs": {**specs, "espera_sem_edital": novo}})
            except Exception as e:
                log(f"  [warn] {pncp_id}: PATCH do avisado_em falhou: {str(e)[:100]}")
        log(f"  {pncp_id}: {_dias:.0f} dias sem edital publicado (teto {max_dias:.0f}) → "
            + ("Telegram ENVIADO a Operador (aviso único)" if enviado
               else "⚠️ Telegram NÃO enviado — reintenta na próxima corrida"))
    return "aguarda"

def _itens_pncp_desta_compra(cfg, opp_id, pncp_id, cache=None):

    itens = [n for n in (_pncp_item_norm(i) for i in (cache or [])) if n]
    if itens:
        return itens, "cache itens_json"
    if not pncp_id:
        return [], "sem pncp_id"
    try:
        from ml_prefetch_runner import _fetch_itens_pncp_compra
        crus = _fetch_itens_pncp_compra(pncp_id) or []
    except Exception as e:
        log(f"  [itens PNCP] opp {opp_id}: fetch ao vivo falhou ({type(e).__name__}) — segue sem")
        return [], "erro"
    itens = [n for n in (_pncp_item_norm(i) for i in crus) if n]
    if not itens:
        return [], "PNCP sem itens"
    try:
        sb_patch(cfg, f"oportunidades?id=eq.{opp_id}", {"itens_json": itens})
    except Exception:
        pass
    return itens, "PNCP ao vivo"

def _roster_tem_estado_vivo(cfg, itens_atuais):
    for it in (itens_atuais or []):
        if it.get("fornecedor_id") or it.get("proposta_registrada") or it.get("preco_fornecedor"):
            return True
    try:
        from ml_prefetch_runner import _item_cotacao_aberta_db
    except Exception:
        return False
    for it in (itens_atuais or []):
        if it.get("ml_melhor_oferta") and it.get("id") and _item_cotacao_aberta_db(cfg, it["id"]):
            return True
    return False

def _roster_casa_com_pncp(itens_atuais, itens_pncp, minimo=0.45):
    for it in (itens_atuais or []):
        b = _tokens_match(it.get("descricao"))
        if not b:
            continue
        for p in (itens_pncp or []):
            a = _tokens_match(p.get("descricao"))
            if a and len(a & b) / min(len(a), len(b)) >= minimo:
                return True
    return False

def _roster_pobre(itens_atuais, opp, itens_pncp):
    if not itens_atuais:
        return "sem_itens"
    if len(itens_atuais) == 1:
        try:
            from ml_prefetch_runner import _eh_item_placeholder
            if _eh_item_placeholder(itens_atuais[0], opp):
                return "placeholder"
        except Exception:
            pass
    pncp_tem_qtd_real = any((_num_pos(i.get("quantidade")) or 0) > 1 for i in (itens_pncp or []))
    nossas_todas_1 = all((_num_pos(it.get("quantidade")) or 1) == 1 for it in itens_atuais)
    if not (pncp_tem_qtd_real and nossas_todas_1):
        return None
    return None if _roster_casa_com_pncp(itens_atuais, itens_pncp) else "qtd_todas_1"

_MOTIVOS_NOSSOS = ("item_fora_categoria", "abaixo_valor_minimo")

def _redecidir_itens_do_sistema(cfg, opp_id, forn_cats, eh_lote=False) -> int:
    if (get_param(cfg, "edital_reader_redecidir_itens_sistema", "true") or "true").lower() != "true":
        return 0
    try:
        itens = sb_get(cfg, f"oportunidade_itens?oportunidade_id=eq.{opp_id}&descartado=eq.true"
                            "&select=id,numero_item,descricao,valor_total_ref,descarte_motivo,"
                            "fornecedor_id,preco_fornecedor,calc_preco_minimo,ficha_tecnica_path"
                            "&limit=500") or []
    except Exception:
        return 0
    n = 0
    for it in itens:
        mot = str(it.get("descarte_motivo") or "")
        if not mot.startswith(_MOTIVOS_NOSSOS):
            continue
        if any(it.get(k) for k in ("fornecedor_id", "preco_fornecedor", "calc_preco_minimo",
                                   "ficha_tecnica_path")):
            continue
        cats = objeto_para_categorias(it.get("descricao") or "")
        participa = (not forn_cats) or (not cats) or bool(cats & forn_cats)
        vt = it.get("valor_total_ref")

        _piso = 0.0 if eh_lote else piso_categoria(cfg, cats, fallback=0.0)
        abaixo = bool(_piso > 0 and vt is not None and float(vt) < _piso)
        if not participa or abaixo:
            continue
        try:
            sb_patch(cfg, f"oportunidade_itens?id=eq.{it['id']}",
                     {"descartado": False, "descarte_motivo": None, "descartado_em": None})
            n += 1
            log(f"  [re-julga] ítem #{it.get('numero_item')} volta a participar "
                f"(motivo velho: {mot[:46]}) — a config de hoje aceita-o")
        except Exception as e:
            log(f"  [re-julga] ítem #{it.get('numero_item')}: patch falhou {type(e).__name__}")
    return n

def _lote_veredicto_conjunto(cfg, opp_id, filas, piso_fallback=0.0):
    motivo = None
    if (get_param(cfg, "lote_exige_categoria_unica", "true") or "true").lower() == "true":
        _cat = categoria_comum_lote([f.get("descricao") for f in filas])
        if _cat == set():
            _vistas = sorted({c for f in filas
                              for c in objeto_para_categorias(f.get("descricao") or "")})
            motivo = (f"lote_categorias_mistas: os {len(filas)} ítens são de categorias "
                      f"diferentes ({', '.join(_vistas[:6])}) — um lote todo-o-nada exige um só "
                      f"fornecedor para o conjunto")
    else:
        _cat = None
    if not motivo and (get_param(cfg, "lote_piso_pela_soma", "true") or "true").lower() == "true":
        _tot = [f.get("valor_total_ref") for f in filas if f.get("valor_total_ref") is not None]
        if _tot:
            _soma = sum(float(t) for t in _tot)
            _piso = piso_categoria(cfg, _cat or set(), fallback=piso_fallback)
            if _piso > 0 and _soma < _piso:
                motivo = (f"lote_abaixo_piso: o conjunto vale R$ {_soma:,.2f} e o menor pedido "
                          f"mínimo da categoria é R$ {_piso:,.2f} — num lote compra-se tudo de "
                          f"uma vez, o piso é da SOMA")
    if motivo:
        log(f"  [lote] opp {opp_id}: {motivo}")
        try:
            sb_patch(cfg, f"oportunidades?id=eq.{opp_id}", {"lote_decisao_motivo": motivo[:500]})
        except Exception:
            pass
    return motivo

def _motivo_lote_real(cfg, opp_id, fallback="lote_com_item_fora_categoria"):
    try:
        r = sb_get(cfg, f"oportunidades?id=eq.{opp_id}&select=lote_decisao_motivo&limit=1") or []
        m = (r[0].get("lote_decisao_motivo") or "") if r else ""
    except Exception:
        m = ""
    return m[:200] if m.startswith(("lote_categorias_mistas", "lote_abaixo_piso")) else fallback

def _garantir_roster_pncp(cfg, opp_id, opp, itens_pncp, forn_cats, eh_lote, completar=False):
    if not itens_pncp:
        return 0
    if (get_param(cfg, "edital_reader_roster_pncp_manda", "true") or "true").lower() != "true":
        return 0
    try:
        itens_atuais = sb_get(cfg, f"oportunidade_itens?oportunidade_id=eq.{opp_id}"
                                   "&select=id,numero_item,descricao,quantidade,valor_unitario_ref,"
                                   "valor_total_ref,fornecedor_id,proposta_registrada,"
                                   "preco_fornecedor,ml_melhor_oferta,descartado") or []
    except Exception:
        return 0

    if _redecidir_itens_do_sistema(cfg, opp_id, forn_cats, eh_lote=eh_lote):
        try:
            itens_atuais = sb_get(cfg, f"oportunidade_itens?oportunidade_id=eq.{opp_id}"
                                       "&select=id,numero_item,descricao,quantidade,"
                                       "valor_unitario_ref,valor_total_ref,fornecedor_id,"
                                       "proposta_registrada,preco_fornecedor,ml_melhor_oferta,"
                                       "descartado") or itens_atuais
        except Exception:
            pass
    if _roster_tem_estado_vivo(cfg, itens_atuais):
        log(f"  [roster PNCP] opp {opp_id}: itens já têm fornecedor/cotação/proposta — NÃO se recria")
        return 0
    if not (completar or _roster_pobre(itens_atuais, opp, itens_pncp)):
        return 0

    _lote_soma_manda = (get_param(cfg, "lote_piso_pela_soma", "true") or "true").lower() == "true"
    piso = 0.0
    if (get_param(cfg, "roster_pncp_aplica_piso", "true") or "true").lower() == "true":
        try:
            from ml_prefetch_runner import _piso_valor_minimo
            piso = float(_piso_valor_minimo(cfg) or 0)
        except Exception:
            piso = 0.0

    filas = []
    algum_fora = False
    _agora = dt.datetime.now(dt.timezone.utc).isoformat()
    for idx, i in enumerate(itens_pncp, start=1):
        desc = (i.get("descricao") or "").strip()
        if not desc:
            continue
        cats_item = objeto_para_categorias(desc)

        participa = (not forn_cats) or (not cats_item) or bool(cats_item & forn_cats)
        if not participa:
            algum_fora = True
        qtd = _num_pos(i.get("quantidade"))

        vu = _num_pos(i.get("valor_unitario_estimado"))
        vt = _num_pos(i.get("valor_total"))
        if vt is None and vu is not None and qtd:
            vt = round(vu * qtd, 2)

        _piso_item = 0.0 if (eh_lote and _lote_soma_manda) else piso_categoria(cfg, cats_item,
                                                                              fallback=piso)
        abaixo_piso = bool(_piso_item > 0 and vt is not None and vt < _piso_item)
        fila = {
            "oportunidade_id": opp_id,
            "numero_item": i.get("numero_item") or idx,
            "descricao": desc[:400],
            "quantidade": qtd,
            "unidade": (str(i.get("unidade_medida"))[:60] if i.get("unidade_medida") else None),
            "valor_unitario_ref": vu,
            "valor_total_ref": vt,
            "descartado": (not participa) or abaixo_piso,
            "descarte_motivo": None,
            "descartado_em": None,
            "negociacao_status": "pendente",
        }
        if not participa:
            fila["descarte_motivo"] = f"item_fora_categoria:{','.join(sorted(cats_item)) or '?'}"[:120]
            fila["descartado_em"] = _agora
        elif abaixo_piso:
            fila["descarte_motivo"] = f"abaixo_valor_minimo: R${vt:,.2f} < piso R${_piso_item:,.2f} (menor pedido mínimo da categoria)"[:120]
            fila["descartado_em"] = _agora
        filas.append(fila)
    if not filas:
        return 0
    if eh_lote:
        _v = _lote_veredicto_conjunto(cfg, opp_id, filas, piso)
        if _v:
            return -1
    if eh_lote and algum_fora:

        _fora = [f for f in filas if (f.get("descarte_motivo") or "").startswith("item_fora_categoria")]
        _amostra = "; ".join(f"#{f['numero_item']} {f['descricao'][:40]}" for f in _fora[:3])
        log(f"  [roster PNCP] opp {opp_id} é LOTE com {len(_fora)} de {len(filas)} itens fora "
            f"das categorias → opp inviável · {_amostra}")
        try:
            sb_patch(cfg, f"oportunidades?id=eq.{opp_id}", {"lote_decisao_motivo": (
                f"{len(_fora)} de {len(filas)} ítens do lote fora das categorias com fornecedor: "
                f"{_amostra}")[:500]})
        except Exception as e:
            log(f"  [roster PNCP] (aviso) não gravei lote_decisao_motivo: {type(e).__name__}")
        return -1
    participables = [f for f in filas if not f.get("descartado")]
    n_cat = sum(1 for f in filas if (f.get("descarte_motivo") or "").startswith("item_fora_categoria"))
    n_piso = sum(1 for f in filas if (f.get("descarte_motivo") or "").startswith("abaixo_valor_minimo"))
    if not participables:

        _det = (f"nenhum_item_participavel: {len(filas)} ítem(ns) do PNCP — {n_cat} fora das "
                f"categorias ativas, {n_piso} abaixo do piso R${piso:,.0f}")
        log(f"  [roster PNCP] opp {opp_id}: {_det} → descartar")
        try:
            _persistir_itens_rejeitados(cfg, opp_id, filas, _det)
        except Exception as e:
            log(f"  [roster PNCP] (aviso) não gravei a evidência: {type(e).__name__}")
        return -1
    try:

        sb_delete(cfg, f"oportunidade_itens?oportunidade_id=eq.{opp_id}"
                       f"&descartado=is.false&fornecedor_id=is.null"
                       f"&preco_fornecedor=is.null&calc_preco_minimo=is.null"
                       f"&ficha_tecnica_path=is.null")
        sb_post(cfg, "oportunidade_itens?on_conflict=oportunidade_id,numero_item", filas,
                prefer="resolution=ignore-duplicates,return=representation")
    except Exception as e:

        log(f"  [roster PNCP] ERRO de escrita {opp_id}: {type(e).__name__} {str(e)[:90]} "
            f"— opp fica para a próxima corrida")
        return -3
    log(f"  [roster PNCP] opp {opp_id}: {len(filas)} itens do PNCP (descrição+qtd+preço da MESMA "
        f"linha) · {len(participables)} participables · {n_cat} fora de categoria · "
        f"{n_piso} abaixo do piso")
    return len(participables)

def _preencher_preco_itens_oficiais(cfg, opp_id, produtos_detalhados) -> int:
    idx = _indexar_por_qtd_global(produtos_detalhados,
                                  ("valor_unitario_estimado", "valor_unitario"))
    if not idx:
        return 0
    try:
        itens = sb_get(cfg, f"oportunidade_itens?oportunidade_id=eq.{opp_id}"
                            f"&descartado=eq.false&valor_unitario_ref=is.null"
                            f"&select=id,quantidade,descricao") or []
    except Exception as e:
        log(f"  [preço-TR] leitura de itens falhou: {type(e).__name__} {str(e)[:70]}")
        return 0
    n = 0
    for it in itens:
        q = _num_pos(it.get("quantidade"))
        vu = idx.get(_qtd_key(q)) if q else None
        if not vu:
            continue
        try:
            sb_patch(cfg, f"oportunidade_itens?id=eq.{it['id']}",
                     {"valor_unitario_ref": vu, "valor_total_ref": round(vu * q, 2)})
            n += 1
            log(f"  [preço-TR] {str(it.get('descricao'))[:45]}: R$ {vu:.2f}/un (qtd {q:g})")
        except Exception as e:
            log(f"  [preço-TR] PATCH falhou: {type(e).__name__} {str(e)[:70]}")
    if n:
        log(f"  [preço-TR] opp {opp_id}: {n} ítem(ns) receberam o preço do Termo de Referência")
    return n

def _recuperar_itens_pdf(cfg, opp_id, opp, produtos_detalhados, forn_cats, eh_lote,
                         valor_ref_gov=None, tr_texto=None):
    if not produtos_detalhados:
        return 0
    try:
        itens = sb_get(cfg, f"oportunidade_itens?oportunidade_id=eq.{opp_id}"
                            f"&select=id,fornecedor_id,proposta_registrada,catmat,unidade_edital,"
                            f"specs_criticas,descartado") or []
    except Exception:

        try:
            itens = sb_get(cfg, f"oportunidade_itens?oportunidade_id=eq.{opp_id}"
                                f"&select=id,fornecedor_id,proposta_registrada") or []
        except Exception:
            return 0
    if any(it.get("fornecedor_id") or it.get("proposta_registrada") for it in itens):
        log(f"  [recuperar itens] opp {opp_id} já tem fornecedor/proposta — NÃO recupera (revisar manual)")
        return 0

    _oficiais = [it for it in itens
                 if it.get("catmat") and (it.get("unidade_edital") or it.get("specs_criticas"))]
    if _oficiais:
        log(f"  [recuperar itens] opp {opp_id}: {len(_oficiais)} item(ns) já vêm do REGISTRO "
            f"OFICIAL do edital (catmat+unidade/specs) — MANTIDOS, não se recria do PDF")

        _preencher_preco_itens_oficiais(cfg, opp_id, produtos_detalhados)
        return len([it for it in _oficiais if not it.get("descartado")]) or len(_oficiais)

    _qtd_unica_pncp = {}

    def _indexar_por_qtd(_lista, _campos_valor):
        _por_qtd = {}
        for _pi in (_lista or []):
            if not isinstance(_pi, dict):
                continue
            _q = _pi.get("quantidade")
            _v = None
            for _c in _campos_valor:
                if _pi.get(_c) is not None:
                    _v = _pi.get(_c); break
            try:
                _q, _v = float(_q), float(_v)
            except (TypeError, ValueError):
                continue
            if _q > 0 and _v > 0:
                _por_qtd.setdefault(_qtd_key(_q), []).append(_v)
        return {k: v[0] for k, v in _por_qtd.items() if len(v) == 1}

    try:
        _rows = sb_get(cfg, f"oportunidades?id=eq.{opp_id}&select=itens_json,pncp_id&limit=1") or []
        _row0 = _rows[0] if _rows else {}

        _itens_pncp, _origem = _itens_pncp_desta_compra(
            cfg, opp_id, _row0.get("pncp_id"), _row0.get("itens_json"))

        _pncp_consultado = bool(_itens_pncp)
        _qtd_unica_pncp = _indexar_por_qtd(
            _itens_pncp, ("valorUnitarioEstimado", "valor_unitario_estimado"))
        if _qtd_unica_pncp:
            log(f"  [recuperar itens] opp {opp_id}: {len(_qtd_unica_pncp)} preço(s) do PNCP "
                f"recuperáveis por quantidade única ({_origem})")
    except Exception as e:
        log(f"  [recuperar itens] índice de preços PNCP indisponível ({type(e).__name__}) — segue sem ele")

    _qtd_unica_edital = {}
    _edital_lido = bool((tr_texto or "").strip())
    if not _qtd_unica_pncp and _edital_lido:
        try:
            _rp = call_deepseek("extrair_precos_edital", {
                "tr_texto": (tr_texto or "")[:28000],
                "itens_conhecidos": [{"numero": p.get("item_numero") or i,
                                      "descricao": (p.get("descricao_curta") or "")[:80],
                                      "quantidade": p.get("quantidade")}
                                     for i, p in enumerate(produtos_detalhados, start=1)][:40],
            }, timeout=120) or {}
            _qtd_unica_edital = _indexar_por_qtd(_rp.get("itens") or [], ("valor_unitario",))
            if _qtd_unica_edital:
                log(f"  [recuperar itens] opp {opp_id}: {len(_qtd_unica_edital)} preço(s) lidos do "
                    f"EDITAL por quantidade única (PNCP veio a zero/vazio)")
            elif _rp.get("tem_tabela") is False:
                log(f"  [recuperar itens] opp {opp_id}: o edital NÃO traz tabela de preços")
        except Exception as _e:
            log(f"  [recuperar itens] leitura de preços do edital falhou ({type(_e).__name__}) — segue")

    _qtd_unica_db = {}
    try:
        _atuais = sb_get(cfg, f"oportunidade_itens?oportunidade_id=eq.{opp_id}"
                              "&select=quantidade,valor_unitario_ref") or []
        _qtd_unica_db = _indexar_por_qtd(_atuais, ("valor_unitario_ref",))
    except Exception:
        pass

    filas = []
    algum_fora = False
    for idx, p in enumerate(produtos_detalhados, start=1):

        desc = (p.get("descricao_completa") or p.get("descricao_curta")
                or p.get("query_ml_sugerida") or "").strip()
        if not desc:
            continue

        if not _desc_util(desc):
            desc = next((c.strip() for c in (p.get("descricao_curta"), p.get("query_ml_sugerida"))
                         if c and _desc_util(c)), "")
            if not desc:
                log(f"  [recuperar itens] opp {opp_id} item {idx}: descrição inútil do PDF "
                    f"(boilerplate 'sem especificação') → item NÃO criado")
                continue
        cats_item = objeto_para_categorias(desc)

        participa = (not forn_cats) or (not cats_item) or bool(cats_item & forn_cats)
        if not participa:
            algum_fora = True
        sc = p.get("specs_criticas")

        qtd = _num_pos(p.get("quantidade"))

        vu = p.get("valor_unitario_estimado")
        try:
            vu = float(vu) if vu is not None else None
            if vu is not None and vu <= 0:
                vu = None
        except (TypeError, ValueError):
            vu = None

        if vu is None and len(produtos_detalhados) == 1 and valor_ref_gov:
            try:
                vu = round(float(valor_ref_gov) / qtd, 2) if qtd else float(valor_ref_gov)
            except (TypeError, ValueError, ZeroDivisionError):
                vu = None

        if vu is None and _qtd_unica_pncp:
            _cand = _qtd_unica_pncp.get(_qtd_key(qtd))
            if _cand is not None:
                vu = _cand
                log(f"  [recuperar itens] opp {opp_id} item {idx}: preço do PNCP por "
                    f"QUANTIDADE ({qtd} un → R${vu})")

        if vu is None and _qtd_unica_edital:
            _cand = _qtd_unica_edital.get(_qtd_key(qtd))
            if _cand is not None:
                vu = _cand
                log(f"  [recuperar itens] opp {opp_id} item {idx}: preço do EDITAL por "
                    f"QUANTIDADE ({qtd} un → R${vu})")

        if vu is None and _qtd_unica_db:
            _cand = _qtd_unica_db.get(_qtd_key(qtd))
            if _cand is not None:
                vu = _cand
                log(f"  [recuperar itens] opp {opp_id} item {idx}: preço PRESERVADO da base "
                    f"({qtd} un → R${vu})")
        fila = {
            "oportunidade_id": opp_id,
            "numero_item": p.get("item_numero") or idx,
            "descricao": desc[:400],
            "quantidade": qtd,
            "specs_criticas": sc if isinstance(sc, (list, dict)) else None,
            "valor_unitario_ref": vu,
            "valor_total_ref": round(vu * qtd, 2) if (vu is not None and qtd) else None,
            "descartado": (not participa),
            "negociacao_status": "pendente",
        }

        gar = p.get("garantia_exigida")
        if gar:
            fila["garantia_exigida"] = str(gar)[:200]
        filas.append(fila)
    if not filas:
        return 0

    if eh_lote and _lote_veredicto_conjunto(cfg, opp_id, filas):
        return -1
    if eh_lote and algum_fora:
        log(f"  [recuperar itens] opp {opp_id} é LOTE com item fora das categorias dos fornecedores → opp inviável")
        return -1
    participables = [f for f in filas if not f.get("descartado")]
    if not participables:

        _cats_vistas = sorted({c for f in filas
                               for c in (f.get("descarte_motivo") or "").split(":")[-1].split(",")
                               if c and c != "?"})
        _det = (f"nenhum_item_participavel: {len(filas)} ítem(ns) lidos do edital, todos fora das "
                f"categorias ativas" + (f" (viram-se: {', '.join(_cats_vistas)})" if _cats_vistas
                                        else " (nenhuma categoria derivável)"))
        log(f"  [recuperar itens] opp {opp_id}: {_det} → descartar")
        try:
            _persistir_itens_rejeitados(cfg, opp_id, filas, _det)
        except Exception as e:
            log(f"  [recuperar itens] (aviso) não gravei a evidência: {type(e).__name__}")
        return -1

    if (get_param(cfg, "descartar_opp_sem_preco_referencia", "true") or "true").lower() == "true":
        _sem_preco = all(f.get("valor_unitario_ref") is None for f in filas)
        if _sem_preco and _pncp_consultado and _edital_lido:
            log(f"  [recuperar itens] opp {opp_id}: SEM preço de referência no PNCP "
                f"({len(_itens_pncp)} itens, todos a zero) NEM no edital → descartar")
            return -2
        if _sem_preco:
            log(f"  [recuperar itens] opp {opp_id}: sem preço, mas NÃO se descarta — "
                f"pncp_consultado={_pncp_consultado} edital_lido={_edital_lido} "
                f"(não dá para afirmar que não existe)")

    todas_chaves = set()
    for f in filas:
        todas_chaves |= set(f.keys())
    for f in filas:
        for ch in todas_chaves:
            f.setdefault(ch, None)
    try:

        sb_delete(cfg, f"oportunidade_itens?oportunidade_id=eq.{opp_id}"
                       f"&descartado=is.false&fornecedor_id=is.null"
                       f"&preco_fornecedor=is.null&calc_preco_minimo=is.null"
                       f"&ficha_tecnica_path=is.null")
        sb_post(cfg, "oportunidade_itens?on_conflict=oportunidade_id,numero_item", filas,
                prefer="resolution=ignore-duplicates,return=representation")
    except Exception as e:

        if "garantia_exigida" in str(e):
            filas_sem = [{k: v for k, v in f.items() if k != "garantia_exigida"} for f in filas]
            try:
                sb_post(cfg, "oportunidade_itens?on_conflict=oportunidade_id,numero_item",
                        filas_sem, prefer="resolution=ignore-duplicates,return=representation")
                log(f"  [recuperar itens] opp {opp_id}: gravado SEM garantia_exigida (aplicar v119)")
            except Exception as e2:
                log(f"  [recuperar itens] erro {opp_id}: {type(e2).__name__} {str(e2)[:90]}")
                return 0
        else:
            log(f"  [recuperar itens] erro {opp_id}: {type(e).__name__} {str(e)[:90]}")
            return 0
    log(f"  [recuperar itens] opp {opp_id}: {len(filas)} itens do PDF · {len(participables)} participables · "
        f"{len(filas) - len(participables)} fora de categoria (descartado)")
    return len(participables)

def _casar_produto_com_item(item, produtos_detalhados):
    return (_casar_produto_com_item_detalhe(item, produtos_detalhados) or (None, None))[0]

def _casar_produto_com_item_detalhe(item, produtos_detalhados):
    if not produtos_detalhados:
        return None
    q = _num_pos(item.get("quantidade"))
    vu = _num_pos(item.get("valor_unitario_ref"))
    if q and vu:
        exatos = [p for p in produtos_detalhados
                  if isinstance(p, dict)
                  and _num_pos(p.get("quantidade")) == q
                  and _qtd_key(_num_pos(p.get("valor_unitario_estimado"))
                               or _num_pos(p.get("valor_unitario")) or 0) == _qtd_key(vu)]
        if len(exatos) == 1:
            return (exatos[0], "qtd_valor")
    if q:
        mesma_qtd = [p for p in produtos_detalhados
                     if isinstance(p, dict) and _num_pos(p.get("quantidade")) == q]
        if len(mesma_qtd) == 1:
            return (mesma_qtd[0], "qtd")
    _p = _casar_produto_por_texto(item.get("descricao") or "", produtos_detalhados)
    return (_p, "texto") if _p else None

def _enriquecer_itens_specs_garantia(cfg, opp_id, produtos_detalhados):
    if not produtos_detalhados:
        return 0
    try:
        itens = sb_get(cfg, f"oportunidade_itens?oportunidade_id=eq.{opp_id}"
                            f"&select=id,numero_item,descricao,specs_criticas,garantia_exigida,catmat,unidade,quantidade,valor_unitario_ref") or []
    except Exception:

        try:
            itens = sb_get(cfg, f"oportunidade_itens?oportunidade_id=eq.{opp_id}"
                                f"&select=id,numero_item,descricao,specs_criticas,catmat,unidade,quantidade,valor_unitario_ref") or []
        except Exception:
            return 0
    n_enriq = 0
    for it in itens:
        p = _casar_produto_com_item(it, produtos_detalhados)
        if not p:
            continue
        patch = {}
        sc = p.get("specs_criticas")
        if (it.get("specs_criticas") in (None, [], {})) and isinstance(sc, (list, dict)) and sc:
            patch["specs_criticas"] = sc
        gar = p.get("garantia_exigida")
        if gar and not it.get("garantia_exigida"):
            patch["garantia_exigida"] = str(gar)[:200]

        dc = (p.get("descricao_completa") or "").strip()
        atual = (it.get("descricao") or "").strip()

        if dc and len(dc) >= 30 and len(dc) > len(atual) and _desc_util(dc):
            patch["descricao"] = dc[:400]

        ue = (p.get("unidade_edital") or "").strip()
        if ue and ue.lower() != (it.get("unidade") or "").strip().lower():
            patch["unidade_edital"] = ue[:120]
            patch["unidade_origem"] = "edital"

        _cm = str(p.get("catmat") or "").strip()
        if _cm.isdigit() and not it.get("catmat"):
            patch["catmat"] = _cm[:20]
        if not patch:
            continue
        try:
            sb_patch(cfg, f"oportunidade_itens?id=eq.{it['id']}", patch)
            n_enriq += 1
        except Exception:

            for _c in ("unidade_edital", "unidade_origem"):
                patch.pop(_c, None)
            if "garantia_exigida" in patch:
                patch.pop("garantia_exigida", None)
                if patch:
                    try:
                        sb_patch(cfg, f"oportunidade_itens?id=eq.{it['id']}", patch); n_enriq += 1
                    except Exception:
                        pass
    if n_enriq:
        log(f"  [enriquecer itens] opp {opp_id}: {n_enriq} item(s) backfilled (specs/garantia)")
    return n_enriq

_MATCH_STOP = {"para", "tipo", "material", "materiais", "conforme", "especificacoes",
               "especificações", "aviso", "objeto", "unidade", "adicional", "adicionais",
               "caracteristicas", "características", "aplicacao", "aplicação", "geral",
               "cor", "com", "sem", "das", "dos", "uso"}

def _tokens_match(texto):
    import unicodedata
    t = unicodedata.normalize("NFD", str(texto or "").lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    out = set()
    for w in t.split():
        wl = "".join(c for c in w if c.isalnum())
        if len(wl) >= 3 and wl not in _MATCH_STOP:
            out.add(wl)
    return out

def _casar_produto_por_texto(descricao_item, produtos_detalhados):
    if not produtos_detalhados or not isinstance(produtos_detalhados, list):
        return None
    toks_item = _tokens_match(descricao_item)
    if not toks_item:
        return None
    scores = []
    for p in produtos_detalhados:
        if not isinstance(p, dict):
            continue

        blob = " ".join(str(x) for x in [
            p.get("descricao_curta") or "", p.get("nome") or "",
            p.get("descricao_completa") or "", p.get("query_ml_sugerida") or "",
            " ".join(str(s) for s in (p.get("specs_criticas") or p.get("specs") or []) if s),
        ])
        toks_p = _tokens_match(blob)
        if not toks_p:
            continue
        scores.append((len(toks_item & toks_p) / len(toks_item), p))
    if not scores:
        return None
    scores.sort(key=lambda x: -x[0])
    melhor, prod = scores[0]
    segundo = scores[1][0] if len(scores) > 1 else 0.0
    if melhor >= 0.45 and (melhor - segundo) >= 0.15:
        return prod
    return None

def _trecho_produto(prod):
    if not prod:
        return None

    partes = []
    nome = prod.get("descricao_curta") or prod.get("nome")
    if nome:
        partes.append(str(nome))
    if prod.get("descricao_completa"):
        partes.append(str(prod["descricao_completa"]))
    specs = [str(s) for s in (prod.get("specs_criticas") or prod.get("specs") or []) if s]
    if specs:
        partes.append("Specs do TR: " + "; ".join(specs))
    gar = prod.get("garantia_exigida") or prod.get("garantia")
    if gar:
        partes.append(f"Garantia: {gar}")
    return "\n".join(partes)[:2500] or None

def _reescrever_itens_fanout(cfg, opp_id, tr_texto, produtos_detalhados=None, apenas_sem_specs=False):
    if (get_param(cfg, "edital_reader_reescrever_itens", "true") or "true").lower() != "true":
        return 0
    try:

        itens = sb_get(cfg, f"oportunidade_itens?oportunidade_id=eq.{opp_id}"
                            f"&descartado=eq.false&select=id,numero_item,descricao,specs_criticas,"
                            f"quantidade,valor_unitario_ref") or []
    except Exception:
        return 0
    if apenas_sem_specs:
        itens = [i for i in itens if not i.get("specs_criticas")]
    if not itens:
        return 0

    try:
        _cap_re = int(float(get_param(cfg, "edital_reescrever_itens_max", "30") or 30))
    except (TypeError, ValueError):
        _cap_re = 30
    if _cap_re > 0 and len(itens) > _cap_re:
        log(f"  [reescrever] {len(itens)} ítens > cap {_cap_re} → reescrevem-se os {_cap_re} "
            f"primeiros (os demais ficam com a descrição do PNCP)")
        itens = itens[:_cap_re]

    tr = (tr_texto or "")[:28000]

    forn_cats = _categorias_fornecedores_ativos(cfg)
    descartar_fora = (get_param(cfg, "edital_reader_descartar_item_fora_categoria", "true") or "true").lower() == "true"
    n = 0
    _n_trecho = _n_tr_full = 0
    fora = []
    for it in itens:
        crua = (it.get("descricao") or "").strip()
        if len(crua) < 10:
            continue

        prod = _casar_produto_com_item(it, produtos_detalhados)
        trecho = _trecho_produto(prod)
        payload = {"descricao_pncp": crua}
        if trecho:
            payload["tr_trecho_produto"] = trecho
            _n_trecho += 1
        else:
            payload["tr_texto"] = tr
            _n_tr_full += 1
        try:
            r = call_deepseek("reescrever_item", payload, timeout=90)
        except Exception:
            continue
        rica = (r.get("descricao_rica") or "").strip()
        if not rica:
            continue

        _STOP_VERBO = {"fornecimento", "aquisicao", "aquisição", "contratacao", "contratação",
                       "prestacao", "prestação", "locacao", "locação", "registro", "servico",
                       "serviço", "servicos", "serviços", "para", "material", "materiais", "diversos"}
        ancoras = []
        for w in crua.split():
            wl = "".join(c for c in w.lower() if c.isalnum())
            if len(wl) >= 4 and wl not in _STOP_VERBO:
                ancoras.append(wl)
            if len(ancoras) >= 3:
                break
        rica_flat = "".join(c for c in rica.lower() if c.isalnum() or c == " ")
        if ancoras and not any(a in rica_flat for a in ancoras):
            log(f"  [reescrever] item {it['numero_item']} descartado (rica não casa com {ancoras}) — mantém crua")
            continue
        patch = {"descricao": rica[:600]}
        gar = r.get("garantia_exigida")
        if gar:
            patch["garantia_exigida"] = str(gar)[:200]
        sc = r.get("specs_criticas")
        if isinstance(sc, list) and sc:
            patch["specs_criticas"] = sc
        try:
            sb_patch(cfg, f"oportunidade_itens?id=eq.{it['id']}", patch)
            n += 1
        except Exception as e:
            log(f"  [reescrever] patch item {it['numero_item']} falhou: {type(e).__name__}")

        _cat_ds = form_para_canonicas([(r.get("categoria") or "").strip().lower()])
        _cat_det = objeto_para_categorias(it.get("descricao") or "")
        _cats = _cat_ds | _cat_det
        cat = ",".join(sorted(_cat_ds)) or (r.get("categoria") or "").strip().lower()
        if forn_cats and _cats and not (_cats & forn_cats):
            fora.append((it["id"], it.get("numero_item"), cat))
    if n or _n_trecho or _n_tr_full:
        _poupado = _n_trecho * len(tr)
        log(f"  [reescrever] opp {opp_id}: {n} item(s) com descrição rica (1:1 seguro) · "
            f"{_n_trecho} com trecho localizado (não levam o TR: ~{_poupado:,} chars poupados) · "
            f"{_n_tr_full} com TR completo (fallback)")

    if apenas_sem_specs:
        fora = []
    if descartar_fora and fora:
        try:
            vivos = sb_get(cfg, f"oportunidade_itens?oportunidade_id=eq.{opp_id}"
                                f"&descartado=eq.false&select=id") or []
        except Exception:
            vivos = []
        n_vivos = len(vivos)
        n_fora = len(fora)
        if n_fora >= n_vivos:

            log(f"  [reescrever] opp {opp_id}: TODOS os {n_fora} itens fora das categorias — NÃO esvazia, mantém visíveis")
            telegram(cfg, f"⚠️ Opp {opp_id[:8]} — todos os itens parecem fora das tuas categorias "
                          f"({', '.join(sorted(set(c for _,_,c in fora)))}). Revisa manual.", nivel="info")
        else:
            for iid, num, cat in fora:
                try:
                    sb_patch(cfg, f"oportunidade_itens?id=eq.{iid}",
                             {"descartado": True, "descarte_motivo": f"item_fora_categoria:{cat}",
                              "descartado_em": dt.datetime.now(dt.timezone.utc).isoformat()})
                    log(f"  [reescrever] item {num} OCULTADO (categoria {cat} fora das tuas)")
                except Exception:
                    pass
    return n

_SUBCONTRATACAO_VEDADA_PAT = re.compile(
    r'(?:'
    r'(?:vedad[ao]|proibid[ao]|veda-se)\s+(?:a\s+|de\s+|qualquer\s+)?subcontrata'
    r'|n[ãa]o\s+(?:ser[áa]\s+|é\s+|for\s+|est[áa]\s+)?(?:admitid[ao]|permitid[ao]|autorizad[ao])\s+(?:a\s+|de\s+)?subcontrata'
    r'|n[ãa]o\s+(?:se\s+)?admit\w*\s+(?:a\s+)?subcontrata'
    r'|n[ãa]o\s+poder[áa]\s+subcontrat'
    r'|subcontrata\w*\s+(?:é\s+|est[áa]\s+|fica\s+)?(?:vedad[ao]|proibid[ao])'
    r'|subcontrata\w*\s+n[ãa]o\s+(?:é\s+|ser[áa]\s+|for\s+)?(?:admitid[ao]|permitid[ao]|autorizad[ao])'
    r')', re.IGNORECASE)

def _subcontratacao_vedada(texto):
    if not texto:
        return None
    m = _SUBCONTRATACAO_VEDADA_PAT.search(texto)
    if not m:
        return None
    ini = max(0, m.start() - 20)
    return texto[ini:m.end() + 50].strip().replace("\n", " ")

def _persistir_contrato(cfg, opp_id, alertas, resumen, titulo):
    payload = {
        "contrato_alertas": alertas if isinstance(alertas, list) else [],
        "contrato_analisado_em": dt.datetime.now(dt.timezone.utc).isoformat(),
    }

    tit = str(titulo or "")[:120]
    if isinstance(resumen, str) and resumen.strip():
        tit = (tit + " — " + resumen.strip()) if tit else resumen.strip()
    if tit:
        payload["contrato_titulo"] = tit[:280]
    try:
        sb_patch(cfg, f"oportunidades?id=eq.{opp_id}", payload)
        return True
    except Exception as e:
        log(f"  [contrato] persist falhou (migração v119 pendente?): {type(e).__name__} {str(e)[:60]}")
        return False

def _avisar_contrato(cfg, pncp_id, opp, alertas):
    if (get_param(cfg, "edital_alerta_contrato_telegram_ativo", "true") or "true").lower() != "true":
        return False
    relevantes = [a for a in (alertas or [])
                  if isinstance(a, dict)
                  and str(a.get("severidade") or "").lower() in ("alta", "media")]
    if not relevantes:
        return False
    relevantes.sort(key=lambda a: 0 if str(a.get("severidade")).lower() == "alta" else 1)
    _n_alta = sum(1 for a in relevantes if str(a.get("severidade")).lower() == "alta")
    linhas = [f"📄 <b>Contrato com {len(relevantes)} ponto(s) a rever</b>"
              f"{f' · {_n_alta} ALTA' if _n_alta else ''}",
              f"PNCP: <code>{pncp_id}</code>",
              f"<i>{str(opp.get('objeto') or '')[:110]}</i>", ""]
    for a in relevantes[:6]:
        sev = str(a.get("severidade") or "").upper()
        cl = f" (cláusula {a['clausula']})" if a.get("clausula") else ""
        linhas.append(f"{'🔴' if sev == 'ALTA' else '🟡'} <b>{str(a.get('titulo') or a.get('categoria') or 'alerta')[:70]}</b>{cl}")
        if a.get("motivo"):
            linhas.append(f"   {str(a['motivo'])[:180]}")
    if len(relevantes) > 6:
        linhas.append(f"… e mais {len(relevantes) - 6} na aba Contrato da opp.")
    enviado = False
    try:
        enviado = bool(telegram(cfg, "\n".join(linhas), nivel="critico", acao=True))
    except Exception as e:
        log(f"  [warn] {pncp_id}: alerta de contrato rebentou: {type(e).__name__}")
    log(f"  {pncp_id}: alerta de contrato ({len(relevantes)} ponto(s)) — Telegram "
        f"{'ENVIADO' if enviado else '❌ NÃO SAIU'}")
    return enviado

def dois_tempos_ativo(cfg) -> bool:
    return (get_param(cfg, "edital_leitura_dois_tempos_ativo", "false")
            or "false").lower() == "true"

def _pncp_basta(opp, itens) -> tuple:
    if not itens_dizem_o_produto(itens):
        return (False, "produto")
    if not (opp.get("prazo") or opp.get("data_abertura_proposta")):
        return (False, "data")

    vivos = [i for i in (itens or []) if not i.get("descartado")]
    com_preco = [i for i in vivos
                 if _num_pos(i.get("valor_unitario_ref")) or _num_pos(i.get("valor_total_ref"))]
    if len(vivos) == 1:
        if com_preco or _num_pos(opp.get("valor_referencia_gov")):
            return (True, None)
        return (False, "preco")
    if vivos and len(com_preco) == len(vivos):
        return (True, None)
    return (False, "preco")

def _tentar_light_pass(cfg, opp):
    opp_id = opp["id"]
    pncp_id = opp.get("pncp_id", "?")
    try:
        _row = (sb_get(cfg, f"oportunidades?id=eq.{opp_id}&select=prazo,data_abertura_proposta,"
                            "valor_referencia_gov,itens_json,edital_specs,edital_lido_full_em"
                            "&limit=1") or [{}])[0]
    except Exception as e:
        log(f"  [light] {pncp_id}: leitura da opp falhou ({type(e).__name__}) — vai ao PDF")
        return None

    if _row.get("edital_lido_full_em"):
        log(f"  [light] {pncp_id}: já tem leitura COMPLETA — não se faz downgrade")
        return None
    itens_pncp, _origem = _itens_pncp_desta_compra(cfg, opp_id, pncp_id, _row.get("itens_json"))
    if not itens_pncp:
        log(f"  [light] {pncp_id}: PNCP não publica itens → lê o PDF")
        return None
    n_ros = _garantir_roster_pncp(cfg, opp_id, opp, itens_pncp,
                                  _categorias_fornecedores_ativos(cfg), eh_lote=False)
    if n_ros == -3:
        log(f"  [light] {pncp_id}: roster do PNCP não gravou — fica para a próxima corrida")
        return "erro"
    if n_ros == -1:

        try:
            sb_patch(cfg, f"oportunidades?id=eq.{opp_id}", {
                "status": "descartada",
                "edital_lido_em": dt.datetime.now(dt.timezone.utc).isoformat(),
                "edital_specs": {"leitura": "pncp_roster", "fonte_leitura": "pncp_roster"},
                "prazo_validacao_motivo": "nenhum_item_participavel",
            })
        except Exception as e:
            log(f"  [warn] {pncp_id}: PATCH descarte (light) falhou — {e}")
        log(f"  [light] {pncp_id}: DESCARTADA — nenhum_item_participavel (sem ler o PDF)")
        return "descartada"
    try:
        _its = sb_get(cfg, f"oportunidade_itens?oportunidade_id=eq.{opp_id}"
                           "&select=descricao,descartado,valor_unitario_ref,valor_total_ref") or []
    except Exception:
        return None
    basta, falta = _pncp_basta({**opp, **_row}, _its)
    if not basta:
        log(f"  [light] {pncp_id}: PNCP não diz {falta} → lê o PDF (leitura completa)")
        return None
    try:

        _specs = dict(_row.get("edital_specs") or {})
        _specs.update({"leitura": "pncp_roster", "fonte_leitura": "pncp_roster",
                       "itens_pncp_n": len(itens_pncp), "origem_itens": _origem})
        sb_patch(cfg, f"oportunidades?id=eq.{opp_id}", {
            "edital_lido_em": dt.datetime.now(dt.timezone.utc).isoformat(),
            "edital_specs": _specs,
        })
    except Exception as e:
        log(f"  [warn] {pncp_id}: PATCH light pass falhou — {e}")
        return "erro"
    log(f"  ⚡ {pncp_id}: LIGHT PASS — o PNCP diz produto+data+preço ({len(itens_pncp)} itens) "
        f"→ PDF/DeepSeek adiados para a fase 'analisada'")
    return "light_ok"

def processar_opp(cfg, opp, full=False):
    opp_id = opp["id"]
    pncp_id = opp.get("pncp_id", "?")

    if not full and dois_tempos_ativo(cfg):
        _r = _tentar_light_pass(cfg, opp)
        if _r:
            return _r

    edital = fetch_edital_texto(cfg, opp_id)
    if edital.get("error"):
        log(f"  {pncp_id}: erro baixando edital — {edital['error']}")
        return "erro"

    if edital.get("sem_edital_specs"):
        disp = edital.get("docs_disponiveis") or []
        descartar = (get_param(cfg, "edital_reader_descartar_sem_edital", "true")
                     or "true").lower() == "true"

        if descartar:
            try:
                _its = sb_get(cfg, f"oportunidade_itens?oportunidade_id=eq.{opp_id}"
                                   "&select=descricao,descartado&limit=300") or []
                if itens_dizem_o_produto(_its):
                    log(f"  {pncp_id}: edital ainda não publicado ({len(disp)} trâmite(s)), mas "
                        f"os ítens do PNCP já dizem o que o órgão quer → NÃO descarta, "
                        f"relê na próxima corrida")

                    if _acompanhar_espera_sem_edital(cfg, opp, disp) == "descartada":
                        return "descartada"
                    return "sem_edital_aguarda"
            except Exception as _e:
                log(f"  [warn] {pncp_id}: check de ítens antes do descarte falhou: {_e}")
        if descartar:
            log(f"  {pncp_id}: edital indisponível no PNCP (só {len(disp)} trâmite(s), sem TR/Edital) "
                "→ descartada")
            try:
                sb_patch(cfg, f"oportunidades?id=eq.{opp_id}", {
                    "status": "descartada",
                    "edital_lido_em": dt.datetime.now(dt.timezone.utc).isoformat(),
                    "edital_specs": {"sem_edital_specs": True, "docs_disponiveis": disp,
                                     "fonte_leitura": "sem_edital"},
                    "prazo_validacao_motivo": "edital_indisponivel_pncp: órgão só publicou "
                                              "trâmites (Ato/Aviso), sem edital/TR legível",
                })
            except Exception as e:
                log(f"  [warn] {pncp_id}: PATCH descartada (sem edital) falhou: {e}")
            return "descartada"

    texto = edital.get("texto") or ""

    texto = _mesclar_ocr_specs(cfg, opp_id, pncp_id, edital, texto)

    escaneado = len(texto.strip()) < 100

    result = None
    fonte_leitura = None

    if not escaneado and texto:

        docs_lidos = edital.get("docs_lidos") or []
        texto_llm = _texto_para_classif(texto)
        log(f"  {pncp_id}: chamando classif_pdf ({len(texto)} chars → {len(texto_llm)} na janela, "
            f"{len(docs_lidos)} doc(s): "
            f"{', '.join(d.get('tipo','?') for d in docs_lidos)}) [DeepSeek]...")
        try:
            result = call_deepseek("classif_pdf", {"texto_edital": texto_llm}, timeout=120)
            fonte_leitura = "deepseek_classif_pdf"
        except Exception as e:
            log(f"  {pncp_id}: classif_pdf erro — {e}")
            result = None

        if isinstance(result, dict) and (result.get("error") or "result_raw" in result):
            warn = (result.get("_meta") or {}).get("warning") or result.get("error")
            log(f"  {pncp_id}: classif_pdf sem JSON estruturado ({str(warn)[:120]}) → fallback/retry")
            result = None

    if not result:

        log(f"  {pncp_id}: {'PDF escaneado' if escaneado else 'DeepSeek falhou'}, tentando Claude vision...")
        try:
            from claude_vision_pdf import classif_pdf_vision
            pdf_path = baixar_pdf_binario(cfg, opp_id)
            if pdf_path:
                try:
                    result = classif_pdf_vision(pdf_path, timeout=240)
                    fonte_leitura = "claude_vision"
                finally:
                    try: os.unlink(pdf_path)
                    except Exception: pass
        except Exception as e:
            log(f"  {pncp_id}: claude_vision erro — {e}")

    if not result:

        tentativas = 1
        try:
            cur = sb_get(cfg, f"oportunidades?id=eq.{opp_id}&select=edital_specs&limit=1") or []
            specs_cur = (cur[0].get("edital_specs") or {}) if cur else {}
            if isinstance(specs_cur, dict):
                tentativas = int(specs_cur.get("error_tentativas") or 0) + 1
        except Exception:
            pass
        max_tent = int(float(get_param(cfg, "edital_reader_max_tentativas", "3") or 3))
        erro_specs = {"error": "PDF não lido (DeepSeek e claude_vision falharam)",
                      "fonte_leitura": "failed", "error_tentativas": tentativas}
        if tentativas < max_tent:
            log(f"  {pncp_id}: leitura falhou (tentativa {tentativas}/{max_tent}) — "
                "SEM marcar edital_lido_em, reintenta no próximo run")
            try:
                sb_patch(cfg, f"oportunidades?id=eq.{opp_id}", {"edital_specs": erro_specs})
            except Exception:
                pass
            return "erro_retry"
        log(f"  {pncp_id}: leitura falhou {tentativas}x — marcando lido sem specs + alerta Telegram")
        try:
            sb_patch(cfg, f"oportunidades?id=eq.{opp_id}", {
                "edital_lido_em": dt.datetime.now(dt.timezone.utc).isoformat(),
                "edital_specs": erro_specs,
            })
        except Exception:
            pass
        try:
            telegram(cfg,
                "⚠️ <b>Edital não pôde ser lido</b> (nem DeepSeek nem visão, "
                f"{tentativas} tentativas)\n"
                f"Opp: {pncp_id}\n{(opp.get('objeto') or '')[:150]}\n"
                "A opp segue SEM specs → o analyzer NÃO vai avançá-la. "
                "Revisá o edital manual em /opp.")
        except Exception:
            pass
        return "alertado"

    result["fonte_leitura"] = fonte_leitura

    result["docs_lidos"] = edital.get("docs_lidos") or []
    result["docs_disponiveis"] = edital.get("docs_disponiveis") or []
    now_iso = dt.datetime.now(dt.timezone.utc).isoformat()

    contrato_texto = edital.get("contrato_texto")
    if contrato_texto:
        try:
            ca = call_deepseek("analisar_contrato", {"contrato_texto": contrato_texto[:20000]}, timeout=120)
            alertas = ca.get("alertas") or []
            _persistir_contrato(cfg, opp_id, alertas, ca.get("resumen"), edital.get("contrato_titulo"))
            log(f"  {pncp_id}: contrato analisado — {len(alertas)} alerta(s)")
            _avisar_contrato(cfg, pncp_id, opp, alertas)
        except Exception as e:
            log(f"  [warn] {pncp_id}: análise contrato falhou — {type(e).__name__}")

    if (get_param(cfg, "edital_reader_subcontratacao_hard", "false") or "false").lower() == "true":
        _trecho_sub = _subcontratacao_vedada(texto)
        if _trecho_sub:
            log(f"  {pncp_id}: SUBCONTRATAÇÃO VEDADA (determinístico) — {_trecho_sub[:70]} → descartada")
            try:
                sb_patch(cfg, f"oportunidades?id=eq.{opp_id}", {
                    "status": "descartada", "edital_specs": result, "edital_lido_em": now_iso,
                    "prazo_validacao_motivo": f"subcontratacao_vedada: {_trecho_sub[:120]}",
                })
            except Exception as e:
                log(f"  [warn] {pncp_id}: PATCH descartada falhou: {e}")
            adicionar_descarte_cache(cfg, pncp_id, "subcontratacao_vedada", "descartada", "edital_reader")
            return "descartada_subcontratacao"

    eh_ratificacao = bool(result.get("eh_ratificacao"))
    produto_facil = result.get("produto_facil_encontrar")
    edital_claro = result.get("edital_claro")

    descartar_genericos = (get_param(cfg, "edital_reader_descartar_genericos", "false") or "false").lower() == "true"

    if eh_ratificacao:
        motivo = result.get("motivo_ratificacao") or "ratificação detectada (fornecedor único)"
        log(f"  {pncp_id}: RATIFICAÇÃO detectada — {motivo[:80]} → status=descartada")
        try:
            sb_patch(cfg, f"oportunidades?id=eq.{opp_id}", {
                "status": "descartada", "edital_specs": result, "edital_lido_em": now_iso,
                "prazo_validacao_motivo": f"ratificacao_inexigibilidade: {motivo[:120]}",
            })
        except Exception as e:
            log(f"  [warn] {pncp_id}: PATCH descartada falhou: {e}")
        adicionar_descarte_cache(cfg, pncp_id, "ratificacao", "descartada", "edital_reader")
        return "descartada_ratificacao"

    if produto_facil is False:
        motivo = result.get("motivo_dificuldade") or "produto nicho industrial / difícil de encontrar"
        if descartar_genericos:
            log(f"  {pncp_id}: PRODUTO DIFÍCIL — {motivo[:80]} → status=descartada")
            try:
                sb_patch(cfg, f"oportunidades?id=eq.{opp_id}", {
                    "status": "descartada", "edital_specs": result, "edital_lido_em": now_iso,
                    "prazo_validacao_motivo": f"produto_dificil: {motivo[:120]}",
                })
            except Exception as e:
                log(f"  [warn] {pncp_id}: PATCH descartada falhou: {e}")
            adicionar_descarte_cache(cfg, pncp_id, "produto_dificil", "descartada", "edital_reader")
            return "descartada_produto_dificil"

        result["alerta_produto_dificil"] = motivo[:200]
        log(f"  {pncp_id}: produto_dificil MARCADO (não descarta, segue ao hunter) — {motivo[:60]}")

    if edital_claro is False:
        motivo = result.get("motivo_ambiguidade") or "edital ambíguo / sem specs claras"
        if descartar_genericos:
            log(f"  {pncp_id}: EDITAL AMBÍGUO — {motivo[:80]} → status=descartada")
            try:
                sb_patch(cfg, f"oportunidades?id=eq.{opp_id}", {
                    "status": "descartada", "edital_specs": result, "edital_lido_em": now_iso,
                    "prazo_validacao_motivo": f"edital_ambiguo: {motivo[:120]}",
                })
            except Exception as e:
                log(f"  [warn] {pncp_id}: PATCH descartada falhou: {e}")
            adicionar_descarte_cache(cfg, pncp_id, "edital_ambiguo", "descartada", "edital_reader")
            return "descartada_edital_ambiguo"

        result["alerta_edital_ambiguo"] = motivo[:200]
        log(f"  {pncp_id}: edital_ambiguo MARCADO (não descarta, segue ao hunter) — {motivo[:60]}")

    cond = result.get("condicoes_proibitivas") or {}
    if cond.get("tem"):
        sev = (cond.get("severidade") or "media").lower()
        motivo = cond.get("motivo") or "condição proibitiva detectada"
        trecho = (cond.get("trecho_edital") or "")[:200]

        if sev not in ("alta", "media") and _cond_quebra_triangulacao(motivo, trecho):
            log(f"  {pncp_id}: '{motivo[:60]}' QUEBRA a triangulação → escalado {sev}→alta "
                f"(regra dura de Operador: descarta automaticamente)")
            sev = "alta"

        _exige_inst = _cond_exige_instalacao(motivo, trecho)
        if _exige_inst and sev != "alta":
            log(f"  {pncp_id}: exige INSTALAÇÃO pela contratada → escalado {sev}→alta")
            sev = "alta"
        if sev in ("alta", "media") and not _exige_inst \
                and _cond_triangulacao_cumpre(motivo, trecho):
            log(f"  {pncp_id}: condição '{motivo[:60]}' é das que a triangulação CUMPRE "
                f"(subcontratação / só fabricante / entrega directa) → rebaixada {sev}→baixa, "
                f"opp mantida com alerta")
            sev = "baixa"

        if _exige_inst:
            _alerta_instalacao(cfg, opp_id, pncp_id, motivo, trecho)
            try:
                sb_patch(cfg, f"oportunidades?id=eq.{opp_id}", {
                    "edital_specs": result, "edital_lido_em": now_iso,
                    "prazo_validacao_motivo": f"condicoes_proibitivas_alta_instalacao: {motivo[:110]}",
                })
            except Exception as e:
                log(f"  [warn] {pncp_id}: PATCH instalação falhou: {e}")
            return "alerta_instalacao_aguarda_operador"
        if sev in ("alta", "media"):
            log(f"  {pncp_id}: CONDIÇÕES PROIBITIVAS ({sev}) — {motivo[:80]} → status=descartada")
            try:
                sb_patch(cfg, f"oportunidades?id=eq.{opp_id}", {
                    "status": "descartada", "edital_specs": result, "edital_lido_em": now_iso,
                    "prazo_validacao_motivo": f"condicoes_proibitivas_{sev}: {motivo[:120]}",
                })
            except Exception as e:
                log(f"  [warn] {pncp_id}: PATCH descartada falhou: {e}")
            adicionar_descarte_cache(cfg, pncp_id, "condicoes_proibitivas", "descartada", "edital_reader")
            return "descartada_condicoes_proibitivas"
        else:

            _env = False
            try:
                _env = bool(telegram(cfg, (
                    f"⚠️ <b>Condição proibitiva (baixa)</b>\n"
                    f"PNCP: <code>{pncp_id}</code>\n"
                    f"<b>Motivo:</b> {motivo}\n"
                    f"<i>Trecho: {trecho}</i>\n"
                    f"<b>Avalie manualmente antes de aprovar lance.</b>"
                ), nivel="critico"))
            except Exception as e:
                log(f"  [warn] {pncp_id}: alerta Telegram falhou: {e}")

            log(f"  {pncp_id}: CONDIÇÃO PROIBITIVA (baixa) — opp mantida · aviso "
                f"{'aceite pelo dispatcher (Telegram ou inbox /notificacoes)' if _env else '❌ FALHOU (ver logs)'}")

    produtos_detalhados = result.get("produtos_detalhados") or []

    if not produtos_detalhados:
        query_fallback = (result.get("marca_modelo_referencia") or "").strip() or \
                         (result.get("especificacoes_tecnicas") or "").strip()[:200]
        if query_fallback:
            produtos_detalhados = [{
                "item_numero": 1,
                "descricao_curta": query_fallback[:60],
                "quantidade": 1,
                "query_ml_sugerida": query_fallback,
                "specs_criticas": [],

                "valor_unitario_estimado": result.get("valor_referencia"),
            }]

    opp_full = {}
    try:
        rows = sb_get(cfg, f"oportunidades?id=eq.{opp_id}&select=valor_referencia_gov,valor_total_edital,itens_json&limit=1") or []
        opp_full = rows[0] if rows else {}
    except Exception:
        pass

    itens_pncp, _origem_itens = _itens_pncp_desta_compra(
        cfg, opp_id, pncp_id, opp_full.get("itens_json"))
    if itens_pncp:
        log(f"  {pncp_id}: {len(itens_pncp)} itens do PNCP ({_origem_itens})")

    valor_ref_total = float(opp_full.get("valor_referencia_gov") or 0)
    _ = valor_ref_total

    patch = {
        "edital_specs": {**result, "fonte_leitura": fonte_leitura, "leitura": "completa"},
        "edital_lido_em": now_iso,

        "edital_lido_full_em": now_iso,
    }

    if not opp.get("prazo") and result.get("data_encerramento_proposta"):
        try:
            _iso = pncp_dt_utc(str(result["data_encerramento_proposta"]).strip())
            if _iso:
                _dt = dt.datetime.fromisoformat(_iso)
                if _dt > dt.datetime.now(dt.timezone.utc):
                    patch["prazo"] = _iso
                    log(f"  {pncp_id}: prazo AUSENTE no PNCP → lido do edital: {_iso[:16]}")
                else:
                    log(f"  {pncp_id}: prazo do edital ({_iso[:16]}) está no passado → ignorado")
        except Exception as e:
            log(f"  {pncp_id}: data_encerramento_proposta inválida ({str(e)[:60]}) — ignorada")

    if not opp_full.get("valor_referencia_gov") and result.get("valor_referencia"):
        try:
            _vref = float(result["valor_referencia"])
        except (TypeError, ValueError):
            _vref = 0.0
        if _vref > 0:
            patch["valor_referencia_gov"] = _vref
            log(f"  {pncp_id}: valor de referência AUSENTE no PNCP → lido do edital: R$ {_vref:,.2f}")

            try:
                _its_sp = sb_get(cfg, f"oportunidade_itens?oportunidade_id=eq.{opp_id}"
                                      "&descartado=eq.false"
                                      "&or=(valor_unitario_ref.is.null,valor_unitario_ref.lte.0)"
                                      "&select=id,quantidade&limit=5") or []
                if len(_its_sp) == 1 and (_its_sp[0].get("quantidade") or 0) > 0:
                    _q = float(_its_sp[0]["quantidade"])
                    sb_patch(cfg, f"oportunidade_itens?id=eq.{_its_sp[0]['id']}",
                             {"valor_unitario_ref": round(_vref / _q, 4),
                              "valor_total_ref": round(_vref, 2)})
                    log(f"  {pncp_id}: ítem único → unitário derivado R$ {_vref / _q:,.4f} "
                        f"({_q:.0f} un)")
                elif len(_its_sp) > 1:
                    log(f"  {pncp_id}: {len(_its_sp)} ítens sem preço e só o TOTAL do edital — "
                        "não se reparte (proporção desconhecida)")
            except Exception as _e_it:
                log(f"  [warn] {pncp_id}: derivar unitário falhou: {str(_e_it)[:80]}")

    prazo = result.get("prazo_entrega_dias")
    if prazo and isinstance(prazo, (int, float)) and prazo > 0:
        patch["prazo_entrega_dias"] = int(prazo)

        try:
            prazo_min = int(float(get_param(cfg, "prazo_entrega_minimo_dias", "10") or 10))
        except Exception:
            prazo_min = 10
        if int(prazo) < prazo_min:
            patch["status"] = "descartada"

            patch["prazo_validacao_motivo"] = f"prazo_entrega_curto: {int(prazo)}d < minimo {prazo_min}d"
            log(f"  {pncp_id}: prazo_entrega_dias={int(prazo)} < min={prazo_min} → descartada (prazo curto)")
            sb_patch(cfg, f"oportunidades?id=eq.{opp_id}", patch)
            return "descartada"
    else:

        docs_lidos = edital.get("docs_lidos") or []
        truncado = bool(edital.get("truncado"))
        descartar_sem_prazo = (get_param(cfg, "edital_reader_descartar_sem_prazo", "true")
                               or "true").lower() == "true"

        if docs_lidos and truncado and not prazo:
            log(f"  {pncp_id}: sem prazo MAS leitura truncada ({len(docs_lidos)} doc(s)) → NÃO "
                "descarta (bias a manter; prazo pode estar além do lido)")
        elif docs_lidos and not truncado and descartar_sem_prazo:
            patch["status"] = "descartada"
            patch["prazo_validacao_motivo"] = (
                f"sem_prazo_entrega: edital lido COMPLETO ({len(docs_lidos)} doc(s)) não traz "
                "data de entrega")
            log(f"  {pncp_id}: sem prazo após ler completo {len(docs_lidos)} doc(s) → descartada")
            sb_patch(cfg, f"oportunidades?id=eq.{opp_id}", patch)
            return "descartada"

    try:
        from agente_utils import calcular_encerramento_disputa
        _eh_disp = "DISPENSA" in str(opp.get("modalidade") or "").upper()
        _fim, _origem, _dur = calcular_encerramento_disputa(
            opp.get("prazo"), result.get("disputa_duracao_horas"),
            result.get("disputa_horario_fim")) if _eh_disp else (None, None, None)
        if _fim:
            patch["disputa_encerramento_previsto"] = _fim
            patch["disputa_encerramento_origem"] = _origem
            if _dur is not None:
                patch["disputa_duracao_horas"] = _dur
            log(f"  {pncp_id}: disputa encerra ~{_fim} ({_origem}"
                f"{f', {_dur}h' if _dur else ''})")
        _iv = result.get("intervalo_minimo_lances")
        if isinstance(_iv, (int, float)) and _iv > 0:
            patch["intervalo_minimo_lances"] = float(_iv)
            _ivt = str(result.get("intervalo_minimo_tipo") or "reais").lower()
            patch["intervalo_minimo_tipo"] = "percentual" if "perc" in _ivt else "reais"
    except Exception as e:

        log(f"  {pncp_id}: janela de disputa não gravada ({str(e)[:60]})")

    endereco = result.get("endereco_entrega")
    if endereco and isinstance(endereco, str):
        patch["endereco_entrega"] = endereco[:500]

        try:
            from endereco_entrega_parser import parse_endereco_entrega
            _pe = parse_endereco_entrega(endereco)
            if _pe.get("uf"):
                patch["endereco_entrega_uf"] = _pe["uf"]
                patch["endereco_entrega_origem"] = f"edital_{_pe.get('uf_origem') or 'texto'}"
                patch["endereco_entrega_obtido_em"] = dt.datetime.now(dt.timezone.utc).isoformat()
                if _pe.get("cep"):
                    patch["endereco_entrega_cep"] = _pe["cep"]
                if _pe.get("cidade"):
                    patch["endereco_entrega_cidade"] = _pe["cidade"]
        except Exception as e:
            log(f"  [warn] {pncp_id}: parse endereço entrega falhou: {e}")
    if result.get("catmat") and not opp.get("catmat"):
        patch["catmat"] = result["catmat"][:50]
    if result.get("part_number") and not opp.get("part_number"):
        patch["part_number"] = result["part_number"][:80]
    if result.get("marca_modelo_referencia") and not opp.get("marca_modelo"):
        patch["marca_modelo"] = result["marca_modelo_referencia"][:120]

    texto_edital_lower = ((result.get("descricao_completa") or "") + " " +
                          (opp.get("objeto") or "")).lower()
    keywords_lote = ["lote único", "lote unico", "grupo único", "grupo unico",
                     "agrupados em lote", "itens agrupados", "lote 1 contendo",
                     "lote contendo todos", "preço global", "preco global do lote"]
    _kw_hit = next((k for k in keywords_lote if k in texto_edital_lower), None)
    eh_lote = _kw_hit is not None
    _lote_motivo = f"keyword no texto: {_kw_hit!r}" if _kw_hit else None

    _duvida_lote = None
    if result.get("itens_agrupados") is True:
        _forca = _forca_evidencia_lote(result.get("motivo_agrupamento"))
        _cit = " ".join(str(result.get("motivo_agrupamento") or "").split())[:200]
        if _forca == "lote":
            eh_lote = True
            _lote_motivo = f"deepseek: {_cit}"
        elif _forca == "duvida":
            _duvida_lote = (f"conferir_no_portal: o edital diz «{_cit}», que é o CRITÉRIO e não "
                            f"prova agrupamento; o PNCP publica os ítens separados. Confirmar "
                            f"antes de disputar.")
            log(f"  {pncp_id}: «{_cit[:60]}» fala do critério, não do agrupamento → NÃO marca "
                f"lote, grava dúvida (regra de 25/08)")
        else:
            log(f"  {pncp_id}: DeepSeek diz itens_agrupados=True mas SEM evidência literal "
                f"({result.get('motivo_agrupamento')!r}) → NÃO é lote (o próprio prompt manda "
                f"'na dúvida, false')")

    if not eh_lote and len(itens_pncp) >= 5 and len(produtos_detalhados) >= 5:
        if result.get("eh_lote_unico") is True:
            eh_lote = True

    if _duvida_lote and not eh_lote and not opp.get("eh_lote_unico"):
        patch["lote_decisao_motivo"] = _duvida_lote[:300]
    _n_itens_reais = max(len(itens_pncp), len(produtos_detalhados))
    if eh_lote and result.get("itens_agrupados") is False:
        log(f"  {pncp_id}: keyword de lote no texto, mas DeepSeek diz itens_agrupados=False "
            f"→ NÃO é lote (evita descarte falso)")
        eh_lote = False
    if eh_lote and _n_itens_reais <= 1:
        log(f"  {pncp_id}: keyword de lote no texto, mas a opp tem {_n_itens_reais} item "
            f"→ NÃO é lote todo-o-nada (evita descarte falso)")
        eh_lote = False

    if not eh_lote and opp.get("eh_lote_unico"):
        if _forca_evidencia_lote(opp.get("lote_decisao_motivo")) == "lote":
            log(f"  {pncp_id}: releitura não vê lote, mas a marca antiga TEM citação explícita "
                f"→ mantém-se (a evidência escrita ganha da ausência)")
        else:
            patch["eh_lote_unico"] = False
            patch["lote_decisao_motivo"] = _duvida_lote or (
                "reavaliado: sem evidência de agrupamento (nem keyword no texto nem citação do "
                "edital) — os ítens disputam-se separados")
            log(f"  {pncp_id}: DESMARCADA como lote — a marca não tinha evidência nenhuma")

    if eh_lote and (get_param(cfg, "descartar_lote_todo_o_nada_ativo", "true") or "true").lower() == "true":
        patch["status"] = "descartada"
        patch["eh_lote_unico"] = True
        patch["lote_decisao_motivo"] = (_lote_motivo or "")[:300] or None
        patch["lote_itens_n"] = max(len(itens_pncp), len(produtos_detalhados), 1)
        patch["prazo_validacao_motivo"] = ("lote_todo_o_nada: exige cotar todos os itens em conjunto "
                                           "para ganhar — Operador não participa de lotes")
        log(f"  {pncp_id}: DESCARTADA — lote todo-o-nada ({patch['lote_itens_n']} itens, "
            f"motivo={result.get('motivo_agrupamento') or 'heurística'!r})")
        try:
            sb_patch(cfg, f"oportunidades?id=eq.{opp_id}", patch)
        except Exception as e:
            log(f"  [warn] {pncp_id}: PATCH descarte lote falhou — {e}")
        return "descartada"

    _kw_ok, _kw_motivo = _kw_edital_confirma(cfg, opp, produtos_detalhados)
    if not _kw_ok:
        patch["status"] = "descartada"
        patch["prazo_validacao_motivo"] = _kw_motivo[:300]
        log(f"  {pncp_id}: DESCARTADA — {_kw_motivo}")
        try:
            sb_patch(cfg, f"oportunidades?id=eq.{opp_id}", patch)
        except Exception as e:
            log(f"  [warn] {pncp_id}: PATCH descarte keyword falhou — {e}")
        return "descartada"

    if not itens_pncp:

        if eh_lote:
            patch["eh_lote_unico"] = True
            patch["lote_decisao_motivo"] = (_lote_motivo or "")[:300] or None
            patch["lote_itens_n"] = len(produtos_detalhados) or 1
        forn_cats = _categorias_fornecedores_ativos(cfg)
        n_rec = _recuperar_itens_pdf(cfg, opp_id, opp, produtos_detalhados, forn_cats, eh_lote,
                                     valor_ref_total, tr_texto=texto)
        if n_rec < 0:
            patch["status"] = "descartada"
            patch["prazo_validacao_motivo"] = (

                "sem_preco_referencia" if n_rec == -2
                else (_motivo_lote_real(cfg, opp_id) if eh_lote else "nenhum_item_participavel"))
            log(f"  {pncp_id}: DESCARTADA — {patch['prazo_validacao_motivo']}")
            sb_patch(cfg, f"oportunidades?id=eq.{opp_id}", patch)
            return "descartada"
        elif n_rec > 0:
            log(f"  {pncp_id}: RECUPERADOS {n_rec} itens participables do PDF (PNCP sem itens)")
        elif (get_param(cfg, "edital_reader_descartar_sem_itens", "true") or "true").lower() == "true":
            patch["status"] = "descartada"
            patch["prazo_validacao_motivo"] = "edital_sem_itens_recuperaveis"
            log(f"  {pncp_id}: DESCARTADA — sem itens recuperáveis do PDF")
            sb_patch(cfg, f"oportunidades?id=eq.{opp_id}", patch)
            return "descartada"
    else:

        if eh_lote:
            patch["eh_lote_unico"] = True
            patch["lote_decisao_motivo"] = (_lote_motivo or "")[:300] or None
            patch["lote_itens_n"] = max(len(itens_pncp), len(produtos_detalhados), 1)
            motivo_agr = _lote_motivo or "heurística"
            log(f"  {pncp_id}: detectado LOTE/GRUPO ({patch['lote_itens_n']} itens, "
                f"motivo={motivo_agr!r}) — itens POR PRODUTO mantidos (puja global)")

        _eh_lote_efetivo = bool(eh_lote or opp.get("eh_lote_unico"))
        n_ros = _garantir_roster_pncp(cfg, opp_id, opp, itens_pncp,
                                      _categorias_fornecedores_ativos(cfg), _eh_lote_efetivo,
                                      completar=_eh_lote_efetivo)
        if n_ros == -3:

            log(f"  {pncp_id}: roster do PNCP não gravou — opp fica pendente para a próxima corrida")
            return "erro"
        if n_ros < 0:
            patch["status"] = "descartada"
            patch["prazo_validacao_motivo"] = (_motivo_lote_real(cfg, opp_id) if eh_lote
                                               else "nenhum_item_participavel")
            log(f"  {pncp_id}: DESCARTADA — {patch['prazo_validacao_motivo']}")
            sb_patch(cfg, f"oportunidades?id=eq.{opp_id}", patch)
            return "descartada"
        elif n_ros > 0:
            log(f"  {pncp_id}: roster reconstruído do PNCP → {n_ros} itens participables")

        if _backfill_precos_sem_recriar(cfg, opp_id, pncp_id, itens_pncp, texto):
            patch["status"] = "descartada"

            _tot = _num_pos(patch.get("valor_referencia_gov")) \
                or _num_pos(opp_full.get("valor_referencia_gov")) \
                or _num_pos(result.get("valor_referencia"))
            if _tot:
                _mot = (f"sem_preco_por_item: o edital publica só o TOTAL (R$ {_tot:,.2f}), "
                        f"não o preço de cada ítem — sem isso não há cálculo de margem")
            else:
                _mot = "sem_preco_referencia: nem o PNCP nem o edital publicam preço"
            patch["prazo_validacao_motivo"] = _mot[:300]
            log(f"  {pncp_id}: DESCARTADA — {_mot[:80]}")
            sb_patch(cfg, f"oportunidades?id=eq.{opp_id}", patch)
            return "descartada"

    if (get_param(cfg, "descartar_opp_sem_dados_minimos", "true") or "true").lower() == "true":
        try:
            _row = (sb_get(cfg, f"oportunidades?id=eq.{opp_id}"
                                "&select=prazo,data_abertura_proposta&limit=1") or [{}])[0]
            _row = {**_row, **{k: v for k, v in patch.items()
                               if k in ("prazo", "data_abertura_proposta")}}
            _its = sb_get(cfg, f"oportunidade_itens?oportunidade_id=eq.{opp_id}"
                               "&select=descricao,descartado") or []
            _mot, _det = opp_sem_dados_minimos(_row, _its)
        except Exception:
            _mot = _det = None
        if _mot:
            patch["status"] = "descartada"
            patch["prazo_validacao_motivo"] = f"{_mot}: {_det}"[:300]
            log(f"  {pncp_id}: DESCARTADA — {_mot} ({_det})")
            try:
                sb_patch(cfg, f"oportunidades?id=eq.{opp_id}", patch)
            except Exception as e:
                log(f"  [warn] {pncp_id}: PATCH descarte dados mínimos falhou — {e}")
            return "descartada"

    try:
        sb_patch(cfg, f"oportunidades?id=eq.{opp_id}", patch)
        log(f"  {pncp_id}: specs OK (fonte={fonte_leitura}, prazo={prazo}d, modelo_ref={result.get('marca_modelo_referencia')!r}, ratio_real={result.get('ratio_real')})")
    except Exception as e:
        log(f"  [warn] {pncp_id}: PATCH falhou — {e}")
        return "erro"

    if itens_pncp:
        try:
            _reescrever_itens_fanout(cfg, opp_id, texto,
                                     produtos_detalhados=result.get("produtos_detalhados"))
        except Exception as e:
            log(f"  [warn] {pncp_id}: reescrever itens falhou — {type(e).__name__}")

    try:
        _detectar_variacoes_aceitas(cfg, opp_id, opp, result)
    except Exception as e:
        log(f"  [warn] {pncp_id}: detector variações falhou — {e}")

    try:
        _extrair_contatos_edital(cfg, opp, result)
    except Exception as e:
        log(f"  [warn] {pncp_id}: extração de contatos do órgão falhou — {e}")

    return "deepseek_ok" if fonte_leitura == "deepseek_classif_pdf" else "vision_ok"

def _extrair_contatos_edital(cfg, opp, edital_specs):
    orgao_id = opp.get("orgao_id")
    if not orgao_id:
        return

    txt_parts = []
    if edital_specs.get("descricao_completa"):
        txt_parts.append(str(edital_specs["descricao_completa"]))
    if edital_specs.get("disposicoes_gerais"):
        txt_parts.append(str(edital_specs["disposicoes_gerais"]))
    if edital_specs.get("contatos_orgao"):
        txt_parts.append(str(edital_specs["contatos_orgao"]))
    texto = "\n".join(txt_parts).strip()
    if len(texto) < 100:

        return

    orgao = {}
    try:
        rows = sb_get(cfg, f"orgaos?id=eq.{orgao_id}&select=nome,uf&limit=1") or []
        orgao = rows[0] if rows else {}
    except Exception:
        pass

    payload = {
        "orgao_nome": orgao.get("nome") or "",
        "orgao_uf": orgao.get("uf") or "",
        "texto_edital": texto[:30000],
    }
    resp = call_deepseek("extract_contatos_edital", payload)
    if not resp or resp.get("error"):
        return
    contatos = resp.get("contatos") or []
    if not contatos:
        return

    pncp_id = opp.get("pncp_id") or opp.get("id")
    inseridos, deduped = 0, 0
    for c in contatos:
        try:
            papel = (c.get("papel") or "outro").strip()
            email = (c.get("email") or "").strip().lower() or None
            telefone = (c.get("telefone") or "").strip() or None
            if not email and not telefone:
                continue
            confianca = float(c.get("confianca") or 0)
            if confianca < 0.60:
                continue

            if email:
                ex = sb_get(cfg,
                    f"orgaos_contatos?orgao_id=eq.{orgao_id}&papel=eq.{papel}"
                    f"&email=eq.{email}&select=id&limit=1") or []
                if ex:
                    deduped += 1
                    continue

            row = {
                "orgao_id": orgao_id,
                "papel": papel,
                "nome": (c.get("nome") or "").strip() or None,
                "email": email,
                "telefone": telefone,
                "cargo": (c.get("cargo") or "").strip() or None,
                "fonte": "edital",
                "fonte_referencia": str(pncp_id)[:120],
                "ativo": True,
            }
            sb_post(cfg, "orgaos_contatos", [row], prefer="return=minimal")
            inseridos += 1
        except Exception as e:
            log(f"  [warn] insert orgaos_contatos falhou ({c.get('email') or c.get('nome')}): {e}")

    if inseridos > 0 or deduped > 0:
        log(f"  contatos órgão: +{inseridos} novos · {deduped} já existentes")

def _rows_variacoes(cfg, opp_id, texto, spec_extraidas, item_id=None):
    texto = (texto or "").strip()
    if len(texto) < 20:
        return []
    payload = {"item_descricao": texto[:3000], "spec_extraidas": spec_extraidas}
    resp = call_deepseek("detectar_variacoes_aceitas_edital", payload)
    if not resp or resp.get("error") or not resp.get("tem_variacoes"):
        return []
    rows = []
    for v in (resp.get("variacoes") or []):
        row = {
            "oportunidade_id": opp_id,
            "item_descricao": texto[:500],
            "spec_dimensao": v.get("dimensao") or "outros",
            "variacoes": {
                "opcoes": v.get("opcoes") or [],
                "tipo": v.get("tipo"),
                "literal_edital": v.get("literal_edital"),
                "confianca": v.get("confianca"),
            },
        }
        if item_id:
            row["item_id"] = item_id
        rows.append(row)
    return rows

def _inserir_variacoes(cfg, rows):
    if not rows:
        return
    try:
        sb_post(cfg, "edital_variacoes_aceitas", rows, prefer="return=minimal")
        return
    except Exception as e:
        if "item_id" not in str(e):
            log(f"  [warn] insert edital_variacoes_aceitas falhou: {e}")
            return
    rows_sem = [{k: v for k, v in r.items() if k != "item_id"} for r in rows]
    try:
        sb_post(cfg, "edital_variacoes_aceitas", rows_sem, prefer="return=minimal")
        log("  [warn] variações gravadas SEM item_id — aplicar schema-v127-variacoes-por-item.sql")
    except Exception as e:
        log(f"  [warn] insert edital_variacoes_aceitas falhou: {e}")

def _detectar_variacoes_aceitas(cfg, opp_id, opp, edital_specs):
    try:
        itens = sb_get(cfg, f"oportunidade_itens?oportunidade_id=eq.{opp_id}"
                            f"&descartado=eq.false&select=id,descricao,specs_criticas") or []
    except Exception:
        itens = []

    if not itens:
        rows = _rows_variacoes(
            cfg, opp_id,
            (opp.get("objeto") or "") + " " + ((edital_specs or {}).get("descricao_completa") or ""),
            edital_specs)
        if rows:
            log(f"  variações aceitas detectadas (opp-level): {len(rows)} dimensões → persistindo")
            _inserir_variacoes(cfg, rows)
        return

    try:
        ja = sb_get(cfg, f"edital_variacoes_aceitas?oportunidade_id=eq.{opp_id}&select=id&limit=1") or []
    except Exception:
        ja = []
    if ja:
        return

    total = 0
    for it in itens:
        specs = it.get("specs_criticas")
        texto = (it.get("descricao") or "")
        if specs:
            try:
                texto += " " + json.dumps(specs, ensure_ascii=False)[:800]
            except Exception:
                pass
        rows = _rows_variacoes(cfg, opp_id, texto, specs, item_id=it["id"])
        if rows:
            _inserir_variacoes(cfg, rows)
            total += len(rows)
    if total:
        log(f"  variações aceitas detectadas: {total} dimensões em {len(itens)} itens → persistidas")

def _sanear_itens_crus(cfg):
    if (get_param(cfg, "sanear_itens_crus_ativo", "true") or "true").lower() != "true":
        return 0
    cap = int(float(get_param(cfg, "sanear_itens_crus_max_opps", "2") or 2))
    try:

        rows = sb_get(cfg,
            "oportunidade_itens?select=oportunidade_id,"
            "oportunidades!fk_item_opp!inner(id,status,edital_lido_em,"
            "produtos_detalhados:edital_specs->produtos_detalhados)"
            "&descartado=eq.false&specs_criticas=is.null"
            "&oportunidades.edital_lido_em=not.is.null"
            "&oportunidades.status=in.(analisada,fornecedor_ok,buscando_fornecedor,lance)"
            "&limit=60") or []
    except Exception as e:
        log(f"[sanear-crus] query falhou: {str(e)[:100]}")
        return 0
    opps = {}
    for r in rows:
        o = r.get("oportunidades") or {}
        if o.get("id"):
            opps[o["id"]] = o
    if not opps:
        return 0
    log(f"[sanear-crus] {len(opps)} opp(s) vivas com itens crus (cap {cap}/corrida)")
    n_tot = 0

    _sanear_deadline = time.monotonic() + 10 * 60
    for opp_id, o in list(opps.items())[:cap]:
        if time.monotonic() >= _sanear_deadline:
            log(f"[sanear-crus] budget 10 min atingido — abortando saneamento")
            break
        try:
            ed = fetch_edital_texto(cfg, opp_id)
        except Exception as e:
            log(f"[sanear-crus] opp {opp_id[:8]}: fetch texto falhou ({type(e).__name__}) — skip")
            continue
        texto = (ed or {}).get("texto") or ""
        if len(texto.strip()) < 200:
            log(f"[sanear-crus] opp {opp_id[:8]}: sem texto de edital legível — skip")
            continue
        pd = o.get("produtos_detalhados")
        try:
            n = _reescrever_itens_fanout(cfg, opp_id, texto, produtos_detalhados=pd,
                                         apenas_sem_specs=True)
            n_tot += n
            if n:
                log(f"[sanear-crus] opp {opp_id[:8]}: {n} item(ns) cru(s) → descrição do TR")
        except Exception as e:
            log(f"[sanear-crus] opp {opp_id[:8]}: {type(e).__name__} {str(e)[:80]}")
    return n_tot

_STATUS_TERMINAIS = ("descartada", "sem_fornecedor", "perdeu", "desclassificado", "cancelado")

_RE_COND_SUBCONTRAT = re.compile(r"subcontrat|terceiriz", re.I)

_RE_COND_BLOQUEIO_REAL = re.compile(
    r"vedad\w*\s+(a\s+)?intermedia|sem\s+intermedi|proib\w*\s+(a\s+)?intermedia|"

    r"n[ãa]o\s+\w*\s*(aceit|admit|permit)\w*[^.;]{0,40}intermedi|"
    r"pessoalment|somente\s+pel[ao]\s+(empresa\s+)?vencedor(a)?\s+pessoal", re.I)

_RE_COND_TRIANGULACAO_CUMPRE = re.compile(
    r"subcontrat|terceiriz|apenas\s+(o\s+)?fabricante|fabricante\s+direto|"
    r"representante\s+oficial|distribuidor\s+autorizado|"
    r"entrega\s+diret|diretamente\s+pel[ao]\s+contratad|entregue\s+diretamente", re.I)

_RE_COND_INSTALACAO = re.compile(
    r"(instala[çc][ãa]o|montagem|assist[êe]ncia\s+t[ée]cnica)\s+(ser[áa]\s+)?"
    r"(feita\s+|realizada\s+|executada\s+)?pel[ao]\s+(empresa\s+)?contratad"
    r"|(exig\w+|inclui\w*|dever[áa]\s+\w*\s*|com|contempla\w*)\s+"
    r"(a\s+)?(servi[çc]os?\s+de\s+)?(instala[çc][ãa]o|montagem)", re.I)

def _cond_exige_instalacao(motivo: str, trecho: str) -> bool:
    return bool(_RE_COND_INSTALACAO.search(f"{motivo or ''} {trecho or ''}"))

def _alerta_instalacao(cfg, opp_id, pncp_id, motivo, trecho):
    itens = []
    try:
        itens = sb_get(cfg, f"oportunidade_itens?select=id,numero_item,descricao"
                            f"&oportunidade_id=eq.{opp_id}&descartado=is.false"
                            f"&order=numero_item&limit=5") or []
    except Exception as e:
        log(f"  [warn] {pncp_id}: não consegui ler os itens para o alerta: {type(e).__name__}")

    linhas = "\n".join(f"· <b>#{i.get('numero_item')}</b> {str(i.get('descricao') or '')[:110]}"
                       for i in itens) or "<i>(itens ainda não extraídos)</i>"
    botones = [[{"text": "❌ Não participar desta licitação",
                 "callback_data": f"rechazar_opp:{opp_id}"}]]
    for i in itens:
        botones.append([{"text": f"🚫 Descartar item #{i.get('numero_item')}",
                         "callback_data": f"descartar_item:{i['id']}"}])

    _env = False
    try:
        _env = bool(telegram(cfg, (
            f"⛔ <b>Condição proibitiva (ALTA) — recomendamos NÃO participar</b>\n"
            f"PNCP: <code>{pncp_id}</code>\n\n"
            f"<b>Motivo:</b> {motivo}\n"
            f"<i>Trecho: {trecho}</i>\n\n"
            f"<b>O que o órgão está a comprar:</b>\n{linhas}\n\n"
            f"O edital exige <b>instalação/montagem pela contratada</b>. Na triangulação quem "
            f"despacha é o fornecedor e ninguém nosso entra no local — instalar é serviço, e o "
            f"CNAE é de comércio. <b>Recomendação: não participar.</b>"
        ), botones=botones, nivel="critico"))
    except Exception as e:
        log(f"  [warn] {pncp_id}: alerta de instalação falhou: {type(e).__name__} {e}")
    log(f"  {pncp_id}: INSTALAÇÃO EXIGIDA → alerta ALTA com {len(itens)} item(s) · Telegram "
        f"{'ENVIADO' if _env else '❌ NÃO SAIU (ver logs)'} · opp mantida à espera de Operador")
    return _env

def _cond_quebra_triangulacao(motivo: str, trecho: str) -> bool:
    return bool(_RE_COND_BLOQUEIO_REAL.search(f"{motivo or ''} {trecho or ''}"))

def _cond_triangulacao_cumpre(motivo: str, trecho: str) -> bool:
    txt = f"{motivo or ''} {trecho or ''}"
    if not _RE_COND_TRIANGULACAO_CUMPRE.search(txt):
        return False
    return not _cond_quebra_triangulacao(motivo, trecho)

_cond_so_subcontratacao = _cond_triangulacao_cumpre

def opp_sem_dados_minimos(opp, itens):

    if not (opp.get("data_abertura_proposta") or opp.get("prazo")):
        return ("sem_data_recepcao_proposta",
                "o edital/PNCP não publica quando começa (nem quando fecha) a recepção de propostas")

    if itens_dizem_o_produto(itens):
        return (None, None)
    return ("sem_tipo_produto",
            "nenhum item vivo diz QUE produto o órgão quer (descrição vazia/genérica/boilerplate)")

def itens_dizem_o_produto(itens) -> bool:
    for it in (itens or []):
        if it.get("descartado"):
            continue
        d = (it.get("descricao") or "").strip()
        if len(d) < 12 or d.lower().startswith("(item"):
            continue
        if _desc_util(d):
            return True
    return False

def reparar_roster_pncp_em_lote(cfg, dry_run=True, limite=200, incluir_descartadas=False,
                                opp_ids=None):
    if opp_ids:
        filtro = "&id=in.(" + ",".join(f'"{x}"' for x in opp_ids) + ")"
    else:
        filtro = "" if incluir_descartadas else f"&status=not.in.({','.join(_STATUS_TERMINAIS)})"
    try:
        opps = sb_get(cfg, f"oportunidades?select=id,pncp_id,objeto,status,itens_json,"
                           f"prazo_validacao_motivo"
                           f"{filtro}&order=created_at.desc&limit={limite}") or []
    except Exception as e:
        log(f"[reparo-roster] query falhou: {str(e)[:120]}")
        return {}
    log(f"[reparo-roster] {len(opps)} opp(s) a inspecionar · dry_run={dry_run}")
    r = {"inspecionadas": 0, "sem_itens_pncp": 0, "roster_ok": 0,
         "com_estado_vivo": 0, "candidatas": 0, "reparadas": 0, "inviaveis": 0}
    forn_cats = _categorias_fornecedores_ativos(cfg)
    for o in opps:
        r["inspecionadas"] += 1
        oid, pid = o["id"], o.get("pncp_id")
        try:
            itens_atuais = sb_get(cfg, f"oportunidade_itens?oportunidade_id=eq.{oid}"
                                       "&select=id,quantidade,valor_unitario_ref,descricao,"
                                       "fornecedor_id,proposta_registrada,preco_fornecedor,"
                                       "ml_melhor_oferta,descartado") or []
        except Exception:
            continue
        if not itens_atuais:
            continue
        itens_pncp, origem = _itens_pncp_desta_compra(cfg, oid, pid, o.get("itens_json"))
        time.sleep(0.4)
        if not itens_pncp:
            r["sem_itens_pncp"] += 1
            continue
        _pobre = _roster_pobre(itens_atuais, o, itens_pncp)
        if not _pobre:
            r["roster_ok"] += 1
            continue
        r["candidatas"] += 1
        r[f"motivo_{_pobre}"] = r.get(f"motivo_{_pobre}", 0) + 1
        _mot = (o.get("prazo_validacao_motivo") or "")[:40]
        _qtds = "/".join(str(_num_pos(i.get("quantidade")) or "?").rstrip("0").rstrip(".")
                         for i in itens_pncp[:8])
        log(f"[reparo-roster] 🔴 {pid} ({o.get('status')}{'/' + _mot if _mot else ''}) "
            f"[{_pobre}] — {len(itens_atuais)} item(ns) na base · PNCP tem {len(itens_pncp)} "
            f"com qtd {_qtds}… ({origem})")
        if _roster_tem_estado_vivo(cfg, itens_atuais):
            r["com_estado_vivo"] += 1
            log(f"[reparo-roster]    ⏸ NÃO se toca: já tem fornecedor/cotação/proposta — rever à mão")
            continue
        if dry_run:
            continue
        n = _garantir_roster_pncp(cfg, oid, o, itens_pncp, forn_cats, eh_lote=False)
        if n > 0:
            r["reparadas"] += 1
        elif n < 0:
            r["inviaveis"] += 1
    log(f"[reparo-roster] FIN — {r}")
    return r

def main():

    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--opp-id", action="append", default=[],
                        help="UUID da opp para forçar reprocessamento (pode repetir). Bypass status filter.")
    parser.add_argument("--reparar-roster-pncp", action="store_true",
                        help="Repara opps cujos itens vieram do PDF com qtd=1 (bug 01/08) usando o /itens do PNCP.")
    parser.add_argument("--dry-run", action="store_true",
                        help="Com --reparar-roster-pncp: só mede, não escreve.")
    parser.add_argument("--limite", type=int, default=200,
                        help="Com --reparar-roster-pncp: quantas opps inspecionar (default 200).")
    parser.add_argument("--incluir-descartadas", action="store_true",
                        help="Com --reparar-roster-pncp: inclui opps em status terminal (default: só vivas).")
    args = parser.parse_args()

    if args.reparar_roster_pncp:
        _cfg = load_config()
        log(f"=== reparo roster PNCP — {dt.datetime.now():%Y-%m-%d %H:%M} ===")
        reparar_roster_pncp_em_lote(_cfg, dry_run=args.dry_run, limite=args.limite,
                                    incluir_descartadas=args.incluir_descartadas,
                                    opp_ids=args.opp_id or None)
        return 0

    cfg = load_config()
    log(f"=== edital_reader — {dt.datetime.now():%Y-%m-%d %H:%M} ===")

    if (get_param(cfg, "edital_reader_ativo", "true") or "true").lower() != "true":
        log("ABORT: edital_reader_ativo=false"); return 0

    ok, motivo = sistema_pode_operar(cfg)
    if not ok:
        log(f"ABORT silencioso: {motivo}"); return 0

    _max_min = int(float(get_param(cfg, "edital_reader_max_minutos", "40") or 40))
    DEADLINE = time.monotonic() + _max_min * 60
    log(f"Budget: {_max_min} min (deadline às {dt.datetime.now() + dt.timedelta(minutes=_max_min):%H:%M})")

    if not args.opp_id:
        if time.monotonic() < DEADLINE:
            try:
                _sanear_itens_crus(cfg)
            except Exception as e:
                log(f"[sanear-crus] falhou (segue o fluxo normal): {type(e).__name__} {str(e)[:80]}")
        else:
            log("[sanear-crus] pulado — deadline atingido antes de iniciar")

    try:
        if args.opp_id:

            ids_q = ",".join(f'"{x}"' for x in args.opp_id)
            opps = sb_get(
                cfg,
                f"oportunidades?select=id,pncp_id,objeto,catmat,part_number,marca_modelo"
                f",prazo,modalidade,eh_lote_unico,lote_decisao_motivo"
                f"&id=in.({ids_q})",
            ) or []
            log(f"Modo --opp-id: forçando {len(opps)} opp(s) (ignorando filtro status)")
        else:

            _SEL_OPP = ("id,pncp_id,objeto,catmat,part_number,marca_modelo,prazo,modalidade,"
                        "eh_lote_unico,lote_decisao_motivo")

            _full = []
            if dois_tempos_ativo(cfg):
                try:
                    _full = sb_get(
                        cfg,
                        f"oportunidades?select={_SEL_OPP}"
                        f"&status=eq.analisada&edital_lido_full_em=is.null"
                        f"&order=score.desc.nullslast&limit={max(MAX_OPPS_POR_RUN // 2, 1)}",
                    ) or []
                except Exception as e:
                    log(f"[full-pass] seleção falhou ({type(e).__name__}) — só light nesta corrida")
                if _full:
                    log(f"[full-pass] {len(_full)} opp(s) em 'analisada' pendentes de leitura completa")
                    for _o in _full:
                        _o["_full_pass"] = True
            opps = sb_get(
                cfg,
                f"oportunidades?select={_SEL_OPP}"
                f"&status=eq.detectada&edital_lido_em=is.null"
                f"&order=created_at.desc&limit={max(MAX_OPPS_POR_RUN - len(_full), 1)}",
            ) or []
            opps = _full + opps
    except Exception as e:
        log(f"[abort] leitura falhou: {e}"); return 1

    if not opps:
        log("Sem opps detectadas pendentes de leitura de edital."); return 0

    log(f"Lendo edital de {len(opps)} opps...")

    stats = {"deepseek_ok": 0, "vision_ok": 0, "descartada_ratificacao": 0,
             "descartada_produto_dificil": 0, "descartada_edital_ambiguo": 0,
             "descartada_ratio_real": 0, "descartada_produto_sem_match": 0,
             "descartada_condicoes_proibitivas": 0, "light_ok": 0, "full_ok": 0,
             "alertado": 0, "erro": 0, "erro_retry": 0}
    for opp in opps:
        if time.monotonic() >= DEADLINE:
            log(f"[deadline] budget de {_max_min} min atingido — abortando loop ({len(opps)} opps pendentes)")
            break
        try:
            _eh_full = bool(opp.pop("_full_pass", False))
            r = processar_opp(cfg, opp, full=_eh_full)
            if _eh_full and r in ("deepseek_ok", "vision_ok"):
                r = "full_ok"
            stats[r] = stats.get(r, 0) + 1
        except Exception as e:
            log(f"  [erro] {opp.get('pncp_id')}: {type(e).__name__} {str(e)[:120]}")
            stats["erro"] += 1

    log(f"FIN — DeepSeek: {stats['deepseek_ok']} | Claude vision: {stats['vision_ok']} | "
        f"⚡ light (só PNCP, sem PDF): {stats['light_ok']} | 📖 full pass: {stats['full_ok']} | "
        f"Descartadas: ratif={stats['descartada_ratificacao']} dificil={stats['descartada_produto_dificil']} "
        f"ambiguo={stats['descartada_edital_ambiguo']} ratio={stats['descartada_ratio_real']} "
        f"sem_match={stats['descartada_produto_sem_match']} "
        f"proibitivas={stats['descartada_condicoes_proibitivas']} | "
        f"Alertados: {stats['alertado']} | Erros: {stats['erro']}")

    viaveis = stats["deepseek_ok"] + stats["vision_ok"] + stats["light_ok"]
    if viaveis > 0:
        wake_agent(cfg, "analyzer")

    if stats["full_ok"] > 0:
        wake_agent(cfg, "fornecedor_hunter")
    return 0

if __name__ == "__main__":
    sys.exit(main())
