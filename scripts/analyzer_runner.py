import datetime as dt
import json as _json
import os
import re
import sys

from agente_utils import (aplicar_diretivas, call_deepseek, get_param, load_config,
                          log, sb_get, sb_patch, sb_post, sistema_pode_operar,
                          telegram, fmt_modalidade, fmt_prazo, wake_agent,
                          filtro_empresa_propria, empresa_propria_id, tenant_pronto)
from orgao_runner import verificar_orgao
from cnae_match import verificar_compatibilidade_cnae
from orgao_classifier import eh_orgao_interessante

DESCARTES_LOG = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "data", "analyzer_descartes_log.jsonl")

def log_descarte_analyzer(opp, etapa, motivo, score=None, extra=None):
    try:
        os.makedirs(os.path.dirname(DESCARTES_LOG), exist_ok=True)
        linha = {
            "ts": dt.datetime.now(dt.timezone.utc).isoformat(),
            "pncp_id": opp.get("pncp_id"),
            "opp_id": opp.get("id"),
            "etapa": etapa,
            "motivo": (motivo or "")[:300],
            "score": score,
        }
        if extra:
            linha["extra"] = extra
        with open(DESCARTES_LOG, "a", encoding="utf-8") as f:
            f.write(_json.dumps(linha, ensure_ascii=False) + "\n")
    except Exception:
        pass

def horas_restantes_prazo(prazo_str, agora=None):
    if not prazo_str:
        return None
    if agora is None:
        agora = dt.datetime.now(dt.timezone.utc)
    try:
        p = dt.datetime.fromisoformat(str(prazo_str).replace("Z", "+00:00"))
        if p.tzinfo is None:
            p = p.replace(tzinfo=dt.timezone.utc)
        return (p - agora).total_seconds() / 3600.0
    except (ValueError, TypeError):
        return None

def calcular_boost_modalidade(opp, dispensa_pts, prazo_curto_pts, prazo_curto_h, agora=None):
    modalidade = (opp.get("modalidade") or "").upper()
    if not modalidade.startswith("DISPENSA"):
        return 0.0, None
    pts = float(dispensa_pts)
    detalhe = {"motivo": "modalidade_dispensa", "pts": pts}
    h = horas_restantes_prazo(opp.get("prazo"), agora=agora)
    if h is not None and h < float(prazo_curto_h):
        extra = float(prazo_curto_pts)
        pts += extra
        detalhe = {
            "motivo": "dispensa_prazo_curto",
            "pts": pts,
            "dispensa_pts": float(dispensa_pts),
            "prazo_curto_pts": extra,
            "horas_restantes": round(h, 1),
            "threshold_h": float(prazo_curto_h),
        }
    return pts, detalhe

CONCORRENCIA_PTS_SEM_DADO = 0.75

def medir_concorrencia_orgao(cfg, orgao_info):
    cnpj = re.sub(r"\D", "", str((orgao_info or {}).get("cnpj") or ""))
    if len(cnpj) != 14:
        return None
    try:
        filas = sb_get(cfg, "mercado_participantes?select=pncp_numero_controle,numero_item,cnpj"
                            f"&pncp_numero_controle=like.{cnpj}-*&limit=1000") or []
    except Exception as e:
        log(f"  [concorrência] consulta falhou: {str(e)[:120]}")
        return None
    por_item = {}
    for f in filas:
        chave = (f.get("pncp_numero_controle"), f.get("numero_item"))
        por_item.setdefault(chave, set()).add(f.get("cnpj"))
    if not por_item:
        return None
    contagens = sorted(len(v) for v in por_item.values())
    return {
        "mediana_licitantes": contagens[len(contagens) // 2],
        "min": contagens[0], "max": contagens[-1],
        "n_itens_lidos": len(contagens),
        "fonte": "atas lidas deste órgão (mercado_participantes)",
    }

def pts_concorrencia(medicao):
    if not medicao:
        return CONCORRENCIA_PTS_SEM_DADO, "não medido — nenhuma ata deste órgão lida ainda"
    m = int(medicao["mediana_licitantes"])
    pts = 1.5 if m <= 2 else 1.0 if m <= 5 else 0.5 if m <= 9 else 0.0
    return pts, (f"{m} licitantes por ítem (mediana de {medicao['n_itens_lidos']} ítens "
                 f"lidos em atas deste órgão)")

def avaliar_prazo(opp, prazo_min_propos_h, prazo_min_entrega_d, agora=None):
    if agora is None:
        agora = dt.datetime.now(dt.timezone.utc)

    prazo_str = opp.get("prazo")
    if prazo_str:
        try:
            p = dt.datetime.fromisoformat(prazo_str.replace("Z", "+00:00"))
            if p.tzinfo is None:
                p = p.replace(tzinfo=dt.timezone.utc)
            horas_restantes = (p - agora).total_seconds() / 3600.0
            if horas_restantes < prazo_min_propos_h:
                return (f"prazo proposição {horas_restantes:.1f}h < mínimo {prazo_min_propos_h:.0f}h",
                        f"prazo_proposicao_curto:{horas_restantes:.1f}h")
        except (ValueError, TypeError):
            pass

    pe = opp.get("prazo_entrega_dias")
    if pe is not None:
        try:
            pe_int = int(pe)
            if pe_int < prazo_min_entrega_d:
                return (f"prazo entrega edital {pe_int}d < mínimo {prazo_min_entrega_d}d",
                        f"prazo_entrega_curto:{pe_int}d")
        except (ValueError, TypeError):
            pass

    return (None, None)

def status_pos_analise(cfg, opp, rec, orgao_info=None):
    if rec == "descartar":
        return "descartada"

    if not opp.get("orgao_id"):
        return "analisada"
    modalidade_key = (opp.get("modalidade") or "").upper()
    if orgao_info is None:
        try:
            rows = sb_get(cfg, f"orgaos?id=eq.{opp['orgao_id']}"
                               f"&select=categoria_dispensa,categoria_pregao&limit=1")
            orgao_info = rows[0] if rows else None
        except Exception:
            orgao_info = None
    cat_orgao = None
    if orgao_info:
        cat_orgao = (orgao_info.get("categoria_dispensa") if modalidade_key == "DISPENSA_ELETRONICA"
                     else orgao_info.get("categoria_pregao"))
    orgao_avaliado = cat_orgao and cat_orgao not in ("pendente", "?", "")
    return "analisada" if orgao_avaliado else "pendente_avaliacao_orgao"

def reconciliar_orfas(cfg):
    try:
        orfas = sb_get(cfg, "oportunidades?select=id,pncp_id,modalidade,orgao_id"
                            "&status=eq.detectada&limit=100") or []
    except Exception as e:
        log(f"[reconcile] leitura opps falhou: {e}"); return 0
    if not orfas:
        return 0
    ids = [o["id"] for o in orfas]
    try:
        analises = sb_get(cfg,
            "analises?select=oportunidade_id,recomendacao,score_total,created_at,"
            "hunter_motivo_descarte"
            f"&oportunidade_id=in.({','.join(ids)})&order=created_at.desc") or []
    except Exception as e:
        log(f"[reconcile] leitura analises falhou: {e}"); return 0

    ana_by_opp = {}
    for a in analises:
        ana_by_opp.setdefault(a["oportunidade_id"], a)
    curadas = 0
    for o in orfas:
        a = ana_by_opp.get(o["id"])
        if not a:
            continue
        rec = (a.get("recomendacao") or "").lower()
        if rec not in ("descartar", "participar", "aguardar_aprovacao"):
            log(f"[reconcile] {o.get('pncp_id')}: análise sem recomendação clara "
                f"(rec={rec!r}) — deixo pro humano decidir")
            continue

        if rec == "descartar" and a.get("hunter_motivo_descarte"):
            log(f"[reconcile] {o.get('pncp_id')}: descarte era do HUNTER "
                f"({str(a.get('hunter_motivo_descarte'))[:40]}) — NÃO re-mato; "
                f"o hunter re-avalia (score={a.get('score_total')})")
            continue
        novo = status_pos_analise(cfg, o, rec)
        patch = {"status": novo}
        if a.get("score_total") is not None:
            patch["score"] = a["score_total"]

        if novo == "descartada":
            patch["prazo_validacao_motivo"] = "reconcile: análise prévia recomendou descartar"
            log_descarte_analyzer(o, "reconcile", "análise prévia recomendou descartar",
                                  score=a.get("score_total"))
        try:
            sb_patch(cfg, f"oportunidades?id=eq.{o['id']}", patch)
            curadas += 1
            log(f"[reconcile] {o.get('pncp_id')}: ÓRFÃ (detectada+análise rec={rec}) "
                f"→ status={novo} [transição que falhou no run original]")
        except Exception as e:
            log(f"[reconcile] PATCH falhou {o.get('pncp_id')}: {e}")
    if curadas:
        log(f"[reconcile] {curadas} opp(s) órfã(s) curada(s) — stranding 'detectada' fechado")
    return curadas

def main():
    cfg = load_config()
    log(f"=== Analyzer — {dt.datetime.now():%Y-%m-%d %H:%M} ===")

    ok, motivo = sistema_pode_operar(cfg)
    if not ok:
        log(f"ABORT silencioso: sistema parado ({motivo})"); return 0

    reconciliar_orfas(cfg)

    try:

        opps = sb_get(cfg, "oportunidades?select=id,pncp_id,objeto,orgao_id,valor_referencia_gov,prazo,prazo_entrega_dias,modalidade,score,orgao_categoria,me_epp_categoria,preco_mercado_referencia,margem_teorica_pct,url,preco_pncp_hist,margem_real_esperada_pct,catmat,part_number,marca_modelo,empresa_id&status=eq.detectada&edital_lido_em=not.is.null&edital_specs->>error=is.null&order=prazo.asc.nullslast&limit=10")
    except Exception as e:
        log(f"[abort] no pude leer oportunidades: {e}"); return 1
    if not opps:
        log("Sin oportunidades nuevas para analizar."); return 0

    try:
        ids = [o["id"] for o in opps]
        ya = sb_get(cfg, f"analises?select=oportunidade_id&oportunidade_id=in.({','.join(ids)})")
        ya_ids = {a["oportunidade_id"] for a in (ya or [])}
    except Exception:
        ya_ids = set()
    opps = [o for o in opps if o["id"] not in ya_ids]
    if not opps:
        log("Todas las oportunidades pendientes ya tienen análisis."); return 0

    log(f"Analizando {len(opps)} oportunidades...")

    analizadas = 0
    descartadas = 0
    descartadas_pre = 0

    score_alerta = float(get_param(cfg, "score_alerta_telegram", "7") or 7)

    score_min_participar = float(get_param(cfg, "score_min_participar", "6") or 6)

    prazo_min_propos_h = float(get_param(cfg, "prazo_minimo_proposicao_horas", "24") or 24)

    prazo_min_entrega_d_dispensa = int(float(get_param(cfg, "prazo_minimo_entrega_dias_dispensa", "3") or 3))
    prazo_min_entrega_d_pregao = int(float(get_param(cfg, "prazo_minimo_entrega_dias_pregao", "5") or 5))

    prazo_min_entrega_d_legado = int(float(get_param(cfg, "prazo_minimo_entrega_dias", "5") or 5))

    competencia_thresh_poca = int(float(get_param(cfg, "competencia_threshold_poca_dispensa", "2") or 2))
    competencia_thresh_mucha = int(float(get_param(cfg, "competencia_threshold_mucha_dispensa", "5") or 5))
    competencia_boost_poca = float(get_param(cfg, "competencia_boost_poca_pts", "1.0") or 1.0)
    competencia_malus_mucha = float(get_param(cfg, "competencia_malus_mucha_pts", "-1.0") or -1.0)

    orgao_boost_pts_dispensa = float(get_param(cfg, "orgao_boost_dispensa_pts", "0.5") or 0.5)
    orgao_tipos_boost = get_param(cfg, "orgao_tipos_boost", "") or ""

    boost_me_epp_exclusiva = float(get_param(cfg, "scout_boost_me_epp_exclusiva", "2") or 2)
    boost_me_epp_cota = float(get_param(cfg, "scout_boost_me_epp_cota", "1") or 1)

    modal_boost_disp = float(get_param(cfg, "modalidade_boost_dispensa_pts", "0.5") or 0.5)
    modal_boost_curto = float(get_param(cfg, "modalidade_boost_prazo_curto_pts", "2.0") or 2.0)
    modal_curto_h = float(get_param(cfg, "modalidade_boost_prazo_curto_h", "48") or 48)

    ratio_descarte = float(get_param(cfg, "asimetria_descarte_ratio", "1.0") or 1.0)
    ratio_mina_oro = float(get_param(cfg, "asimetria_boost_mina_oro_ratio", "2.5") or 2.5)
    asimetria_mina_pts = float(get_param(cfg, "asimetria_boost_mina_oro_pts", "2.0") or 2.0)
    ratio_bom_min = float(get_param(cfg, "asimetria_boost_bom_ratio_min", "1.5") or 1.5)
    asimetria_bom_pts = float(get_param(cfg, "asimetria_boost_bom_pts", "1.0") or 1.0)
    geo_mesmo_uf_pts = float(get_param(cfg, "geo_boost_mesmo_estado_pts", "0.5") or 0.5)
    geo_longa_pts = float(get_param(cfg, "geo_malus_longa_distancia_pts", "-1.0") or -1.0)
    geo_dist_max = float(get_param(cfg, "geo_distancia_max_km", "1500") or 1500)

    try:
        cnaes_empresa = sb_get(cfg, "cnaes_empresa?select=cnae_codigo,cnae_descricao,tipo&ativo=eq.true"
                                    f"&limit=100{filtro_empresa_propria(cfg)}") or []
    except Exception:
        cnaes_empresa = []
    log(f"CNAEs da empresa: {len(cnaes_empresa)} ativos")

    def _registra_descartada_pre(opp, motivo, prazo_motivo=None):
        try:
            sb_post(cfg, "analises", [{
                "oportunidade_id": opp["id"],
                "score_total": 0,
                "score_detalhado_json": {"pre_filtro_descarte": motivo},
                "recomendacao": "descartar",
            }])

            patch_body = {"status": "descartada", "score": 0,
                          "prazo_validacao_motivo": (prazo_motivo or str(motivo))[:200]}
            sb_patch(cfg, f"oportunidades?id=eq.{opp['id']}", patch_body)
        except Exception as e:
            log(f"  [warn] pre-descarte falhou: {e}")
        log_descarte_analyzer(opp, "pre_gate", prazo_motivo or motivo, score=0)

    diretivas = aplicar_diretivas(cfg, "analyzer") or {}
    orgaos_blacklist_ceo = set()
    for _chave, _valor in diretivas.items():
        _p = _valor.get("params", {}) if isinstance(_valor, dict) else {}
        if _p.get("acao") == "blacklist_orgao":
            for _k in ("orgao_id", "cnpj"):
                if _p.get(_k):
                    orgaos_blacklist_ceo.add(str(_p[_k]).strip())
    if orgaos_blacklist_ceo:
        log(f"[diretivas] {len(orgaos_blacklist_ceo)} órgão(s) em blacklist por diretiva CEO")

    _emp_ctx_cache = {}
    _propria_id = empresa_propria_id(cfg) if tenant_pronto(cfg) else None

    def _ctx_empresa(empresa_id):
        eid = empresa_id or _propria_id or "_propria"
        if eid in _emp_ctx_cache:
            return _emp_ctx_cache[eid]
        ctx = {"perfil": "propria", "vende_servicos": False, "matching_perfil": None,
               "limite_anual": None, "razao_social": None, "cnaes": cnaes_empresa}
        if empresa_id and _propria_id and empresa_id != _propria_id:
            try:
                rows = sb_get(cfg, "empresa_config?select=perfil,vende_servicos,matching_perfil,"
                                   f"limite_anual,razao_social&id=eq.{empresa_id}&limit=1") or []
                if rows:
                    e = rows[0]
                    ctx.update(perfil=e.get("perfil") or "propria",
                               vende_servicos=bool(e.get("vende_servicos")),
                               matching_perfil=e.get("matching_perfil"),
                               limite_anual=e.get("limite_anual"),
                               razao_social=e.get("razao_social"))
                ctx["cnaes"] = sb_get(cfg, "cnaes_empresa?select=cnae_codigo,cnae_descricao,tipo"
                                           f"&ativo=eq.true&empresa_id=eq.{empresa_id}&limit=100") or []
            except Exception as e2:
                log(f"[emp-ctx] erro lendo empresa {empresa_id}: {str(e2)[:80]} — contexto próprio")
        _emp_ctx_cache[eid] = ctx
        return ctx

    mei_status = None
    try:
        from fiscal_runner import mei_limite_status
        mei_status = mei_limite_status(cfg)
        log(f"[mei] limite_efetivo=R${mei_status['limite_efetivo']:,.0f} "
            f"faturado=R${mei_status['faturado_ano']:,.0f} "
            f"comprometido=R${mei_status['comprometido']:,.0f} "
            f"disponível=R${mei_status['disponivel']:,.0f} "
            f"({mei_status['pct_usado']:.0f}% usado)")
    except Exception as e:
        log(f"[warn] mei_limite_status falhou (GATE 0.35 desativado nesta run): {e}")

    for opp in opps:
        valor_ref = float(opp.get("valor_referencia_gov") or 0)
        modalidade_opp = (opp.get("modalidade") or "").upper()
        is_dispensa = (modalidade_opp == "DISPENSA_ELETRONICA")

        if orgaos_blacklist_ceo and str(opp.get("orgao_id") or "") in orgaos_blacklist_ceo:
            motivo = "orgao_blacklist_diretiva_ceo"
            log(f"  [pre-skip] {opp.get('pncp_id')}: {motivo}")
            _registra_descartada_pre(opp, motivo)
            descartadas_pre += 1
            continue

        prazo_min_entrega_d_efetivo = (prazo_min_entrega_d_dispensa if is_dispensa
                                       else prazo_min_entrega_d_pregao)
        motivo_prazo, prazo_motivo_curto = avaliar_prazo(opp, prazo_min_propos_h, prazo_min_entrega_d_efetivo)
        if motivo_prazo:
            log(f"  [pre-skip] {opp.get('pncp_id')}: {motivo_prazo}")
            _registra_descartada_pre(opp, motivo_prazo, prazo_motivo=prazo_motivo_curto)
            descartadas_pre += 1
            continue

        _obj_upper = (opp.get("objeto") or "").upper()
        _pnae_kws = ("CHAMADA PUBLICA", "CHAMADA PÚBLICA")
        _pnae_food = ("GENEROS ALIMENTICIOS", "AGRICULTURA FAMILIAR", "PNAE", "FNDE",
                      "DIRETAMENTE DA AGRICULTURA")
        if any(kw in _obj_upper for kw in _pnae_kws) and any(kw in _obj_upper for kw in _pnae_food):
            motivo = "PNAE chamada pública — exclusivo para agricultores familiares"
            log(f"  [pre-skip] {opp.get('pncp_id')}: {motivo}")
            _registra_descartada_pre(opp, motivo)
            descartadas_pre += 1
            continue

        emp_ctx = _ctx_empresa(opp.get("empresa_id"))
        eh_cliente = emp_ctx["perfil"] == "cliente_gestor"
        cnae_check = verificar_compatibilidade_cnae(
            opp.get("objeto") or "", emp_ctx["cnaes"],
            vende_servicos=emp_ctx["vende_servicos"],
            perfil_matching=emp_ctx["matching_perfil"] if eh_cliente else None)
        if not cnae_check["compativel"] and cnae_check["confianca"] >= 0.6:
            motivo = f"CNAE incompatível — {cnae_check['motivo']}"
            log(f"  [pre-skip] {opp.get('pncp_id')}: {motivo}")
            _registra_descartada_pre(opp, motivo)
            descartadas_pre += 1
            continue

        if eh_cliente:
            lim = emp_ctx.get("limite_anual")
            try:
                lim_f = float(lim) if lim is not None else None
            except (TypeError, ValueError):
                lim_f = None
            if lim_f and valor_ref and valor_ref > lim_f:
                motivo = f"acima_limite_cliente (R${valor_ref:,.0f} > R${lim_f:,.0f})"
                log(f"  [pre-skip] {opp.get('pncp_id')}: {motivo}")
                _registra_descartada_pre(opp, motivo)
                descartadas_pre += 1
                continue
            score_gestor = round(min(9.0, 5.0 + 3.0 * float(cnae_check.get("confianca") or 0)), 1)
            try:
                sb_post(cfg, "analises", [{
                    "oportunidade_id": opp["id"],
                    "score_total": score_gestor,
                    "score_detalhado_json": {
                        "gestor": True,
                        "cnae_motivo": cnae_check.get("motivo"),
                        "keywords": cnae_check.get("keywords_encontradas"),
                    },
                    "recomendacao": "avancar",
                }])
                sb_patch(cfg, f"oportunidades?id=eq.{opp['id']}",
                         {"status": "analisada", "score": score_gestor})
                analizadas += 1
                log(f"  [gestor] {opp.get('pncp_id')}: analisada p/ cliente "
                    f"{emp_ctx.get('razao_social') or '?'} (score {score_gestor})")
                if score_gestor >= score_alerta:
                    telegram(cfg, (f"🏢 [CLIENTE {emp_ctx.get('razao_social') or '?'}] "
                                   f"Oportunidade analisada (score {score_gestor}): "
                                   f"{(opp.get('objeto') or '')[:140]} — R${valor_ref:,.0f}"),
                             nivel="info")
            except Exception as e:
                log(f"  [gestor] erro persistindo análise cliente: {e}")
            continue

        ratio = opp.get("ratio_asimetria")
        if ratio is not None:
            try:
                r = float(ratio)
                if r < ratio_descarte:
                    motivo = f"ratio asimetria {r:.2f}x < descarte {ratio_descarte:.2f}x (ML mais caro que gov)"
                    log(f"  [pre-skip] {opp.get('pncp_id')}: {motivo}")
                    _registra_descartada_pre(opp, motivo)
                    descartadas_pre += 1
                    continue
            except (TypeError, ValueError):
                pass

        if mei_status and mei_status.get("limite_efetivo"):
            _disp = mei_status["disponivel"]
            try:
                _itens_mei = sb_get(cfg,
                    f"oportunidade_itens?oportunidade_id=eq.{opp['id']}"
                    f"&descartado=eq.false"
                    f"&select=id,numero_item,valor_total_ref,valor_unitario_ref,quantidade") or []
            except Exception:
                _itens_mei = []
            if _itens_mei:
                _estourados = []
                for _it in _itens_mei:
                    _v = float(_it.get("valor_total_ref") or 0)
                    if _v <= 0:
                        _v = (float(_it.get("valor_unitario_ref") or 0)
                              * float(_it.get("quantidade") or 1))
                    if _v > _disp:
                        _estourados.append((_it, _v))
                if _estourados and len(_estourados) == len(_itens_mei):
                    motivo = (f"mei_limite: todos os {len(_itens_mei)} itens estouram o "
                              f"disponível R${_disp:,.0f} (limite R${mei_status['limite_efetivo']:,.0f})")
                    log(f"  [pre-skip] {opp.get('pncp_id')}: {motivo}")
                    _registra_descartada_pre(opp, motivo)
                    descartadas_pre += 1
                    continue
                for _it, _v in _estourados:
                    try:
                        sb_patch(cfg, f"oportunidade_itens?id=eq.{_it['id']}", {
                            "descartado": True,
                            "descarte_motivo": (f"mei_limite: item R${_v:,.0f} > "
                                                f"disponível R${_disp:,.0f}"),
                        })
                        log(f"  [mei] item #{_it.get('numero_item')} descartado "
                            f"(R${_v:,.0f} > disponível R${_disp:,.0f})")
                    except Exception as e:
                        log(f"  [warn] descarte item mei falhou: {e}")
            elif valor_ref > _disp:
                motivo = (f"mei_limite: valor R${valor_ref:,.0f} > disponível "
                          f"R${_disp:,.0f} (limite R${mei_status['limite_efetivo']:,.0f})")
                log(f"  [pre-skip] {opp.get('pncp_id')}: {motivo}")
                _registra_descartada_pre(opp, motivo)
                descartadas_pre += 1
                continue

        if (get_param(cfg, "analyzer_gate_especializado_ativo", "true") or "true").lower() == "true":
            try:
                _itens_esp = sb_get(cfg,
                    f"oportunidade_itens?oportunidade_id=eq.{opp['id']}"
                    f"&descartado=eq.false"
                    f"&select=id,numero_item,descricao,specs_criticas") or []
            except Exception:
                _itens_esp = []
            if _itens_esp:

                _escopo_txt = ""
                try:
                    from categoria_canonica import form_para_canonicas as _f2c, \
                                                   escopo_texto_compor as _esc_compor
                    _cats_form = _json.loads(
                        get_param(cfg, "scout_categorias_selecionadas", "[]") or "[]")
                    _cats_operador = sorted(_f2c(_cats_form))
                    try:
                        _kw_cat = _json.loads(
                            get_param(cfg, "scout_keywords_por_categoria", "{}") or "{}")
                    except Exception:
                        _kw_cat = {}

                    _escopo_txt = _esc_compor(_cats_form, keywords_por_categoria=_kw_cat)
                except Exception:
                    _cats_operador = []
                payload = {"itens": [{"numero": it.get("numero_item"),
                                       "descricao": (it.get("descricao") or "")[:600],
                                       "specs": it.get("specs_criticas") or {}}
                                      for it in _itens_esp]}
                if _cats_operador:
                    payload["categorias_operador"] = _cats_operador
                if _escopo_txt:
                    payload["escopo_produto_texto"] = _escopo_txt[:1500]
                resp = call_deepseek("classificar_itens_manejaveis", payload, timeout=180) or {}
                vered = {v.get("numero"): v for v in (resp.get("veredictos") or [])}

                _resgate_on = (get_param(cfg, "analyzer_especializado_respeita_categoria_ativa",
                                         "true") or "true").lower() == "true"
                _cats_ativas = set(_cats_operador or [])
                _descartados_esp = []
                _resgatados = []
                for it in _itens_esp:
                    v = vered.get(it.get("numero_item")) or {}
                    if v.get("decision") != "descarta":
                        continue
                    if _resgate_on and _cats_ativas:
                        try:
                            from categoria_canonica import objeto_para_categorias as _o2c
                            if _o2c(it.get("descricao") or "") & _cats_ativas:
                                _resgatados.append(it)
                                continue
                        except Exception:
                            pass
                    _descartados_esp.append((it, v.get("motivo") or "produto especializado"))
                if _resgatados:
                    log(f"  [pre-skip] {opp.get('pncp_id')}: {len(_resgatados)} ítem(ns) NÃO se "
                        f"pré-descartam — a categoria deles está ativa "
                        f"(ex: «{(_resgatados[0].get('descricao') or '')[:50]}»)")
                if _descartados_esp and len(_descartados_esp) == len(_itens_esp):

                    _det = "; ".join(
                        f"«{(it.get('descricao') or '')[:44]}» → {str(mot)[:44]}"
                        for it, mot in _descartados_esp[:3])
                    motivo = (f"todos_itens_especializados: {len(_itens_esp)} item(ns) "
                              f"repuesto/instrumentación/nicho — Operador não maneja · {_det}")[:300]
                    log(f"  [pre-skip] {opp.get('pncp_id')}: {motivo}")
                    _registra_descartada_pre(opp, motivo)
                    descartadas_pre += 1
                    continue
                for _it, _mot in _descartados_esp:
                    try:
                        sb_patch(cfg, f"oportunidade_itens?id=eq.{_it['id']}", {
                            "descartado": True,
                            "descarte_motivo": f"produto_especializado: {_mot}"[:200],
                        })
                        log(f"  [especializado] item #{_it.get('numero_item')} descartado: {_mot[:60]}")
                    except Exception as e:
                        log(f"  [warn] descarte item especializado falhou: {e}")

        if opp.get("exige_atestado_capacidade"):
            try:
                opp_cnaes = opp.get("cnaes_alvo") or []
                if isinstance(opp_cnaes, str):
                    opp_cnaes = [opp_cnaes]

                act_query = "atestados_capacidade_tecnica?select=id,valor_max_validacao&validado_por_operador=eq.true"
                if valor_ref > 0:
                    act_query += f"&valor_max_validacao=gte.{valor_ref}"
                acts = sb_get(cfg, act_query) or []

                act_compativel = None
                for a in acts:
                    a_cnaes = sb_get(cfg, f"atestados_capacidade_tecnica?id=eq.{a['id']}&select=cnaes_cobertos") or []
                    a_cnaes_list = (a_cnaes[0].get("cnaes_cobertos") if a_cnaes else []) or []
                    if not opp_cnaes or any(c in a_cnaes_list for c in opp_cnaes):
                        act_compativel = a
                        break
                if not act_compativel:
                    sb_patch(cfg, f"oportunidades?id=eq.{opp['id']}",
                              {"precisa_act_inexistente": True})
                    descarta_act = (get_param(cfg, "act_descarta_opp_se_inexistente", "false") or "false").lower() == "true"
                    if descarta_act:
                        motivo = f"exige ACT compatible (valor R${valor_ref:.0f}) e não temos"
                        log(f"  [pre-skip] {opp.get('pncp_id')}: {motivo}")
                        _registra_descartada_pre(opp, motivo)
                        descartadas_pre += 1
                        continue
                    log(f"  [warn] {opp.get('pncp_id')}: exige ACT, sin compatible → precisa_act_inexistente=true (continua)")
            except Exception as e:
                log(f"  [warn] GATE 0.5 ACT falhou: {e}")

        if opp.get("exige_carta_autorizacao_fabricante"):
            try:
                marca_exigida = (opp.get("marca_exigida_caf") or "").lower().strip()
                tem_distribuidor_caf = False
                if marca_exigida:

                    marca_rows = sb_get(cfg, f"marcas_lideres?nome=ilike.{marca_exigida}&select=id&limit=1") or []
                    if marca_rows:
                        marca_id = marca_rows[0]["id"]
                        dist_aut = sb_get(cfg,
                            f"distribuidores_autorizados?marca_id=eq.{marca_id}"
                            f"&status_relacionamento=eq.validado"
                            f"&pode_emitir_caf=eq.sim&select=id&limit=1") or []
                        tem_distribuidor_caf = bool(dist_aut)
                if not tem_distribuidor_caf:
                    sb_patch(cfg, f"oportunidades?id=eq.{opp['id']}",
                              {"precisa_caf_inexistente": True})
                    descarta_caf = (get_param(cfg, "caf_descarta_opp_se_inexistente", "false") or "false").lower() == "true"
                    if descarta_caf:
                        motivo = f"exige CAF marca {marca_exigida or '?'} e não temos distribuidor autorizado validado"
                        log(f"  [pre-skip] {opp.get('pncp_id')}: {motivo}")
                        _registra_descartada_pre(opp, motivo)
                        descartadas_pre += 1
                        continue
                    log(f"  [warn] {opp.get('pncp_id')}: exige CAF marca '{marca_exigida}', sin distribuidor → precisa_caf_inexistente=true")
            except Exception as e:
                log(f"  [warn] GATE 0.6 CAF falhou: {e}")

        orgao_info = None
        if opp.get("orgao_id"):
            try:
                rows = sb_get(cfg, f"orgaos?id=eq.{opp['orgao_id']}&select=id,nome,uf,paga_em_dias_avg,categoria_dispensa,categoria_pregao,confiabilidade_score,classificacao_orgao,tipo_orgao,porte&limit=1")
                orgao_info = rows[0] if rows else None
            except Exception:
                pass

            needs_check = orgao_info is None or orgao_info.get("confiabilidade_score") is None
            if needs_check and opp.get("orgao_id"):
                log(f"  {opp.get('pncp_id')}: órgão sem verificação — invocando verificar_orgao síncrono")
                try:
                    res = verificar_orgao(cfg, opp["orgao_id"])
                    if not res.get("ok"):
                        log(f"  [warn] verificar_orgao falhou: {res.get('motivo')}")
                    else:

                        rows = sb_get(cfg, f"orgaos?id=eq.{opp['orgao_id']}&select=id,nome,uf,paga_em_dias_avg,categoria_dispensa,categoria_pregao,confiabilidade_score,classificacao_orgao,tipo_orgao,porte&limit=1")
                        orgao_info = rows[0] if rows else None
                        log(f"  {opp.get('pncp_id')}: verificado → tipo={res.get('tipo_orgao')} porte={res.get('porte')} "
                            f"class={res.get('classificacao')} cat_dispensa={res.get('categoria_dispensa')} cat_pregao={res.get('categoria_pregao')}")
                except Exception as e:
                    log(f"  [warn] verificar_orgao exception: {e}")

        if orgao_info:
            mod_up = (opp.get("modalidade") or "").upper()
            is_disp = mod_up.startswith("DISPENSA")
            cat = (orgao_info.get("categoria_dispensa") if is_disp
                   else orgao_info.get("categoria_pregao"))
            classif = orgao_info.get("classificacao_orgao")
            descarta_ruim_disp = (get_param(cfg, "orgao_descarta_se_ruim_dispensa", "true") or "true").lower() == "true"
            descarta_ruim_preg = (get_param(cfg, "orgao_descarta_se_ruim_pregao", "false") or "false").lower() == "true"
            descarta_classif = classif == "ruim" and ((is_disp and descarta_ruim_disp) or (not is_disp and descarta_ruim_preg))
            if cat == "malo" or descarta_classif:
                motivo = f"órgão {orgao_info.get('nome')}: categoria={cat} classificacao={classif}"
                log(f"  [pre-skip] {opp.get('pncp_id')}: {motivo}")
                _registra_descartada_pre(opp, motivo)
                descartadas_pre += 1
                continue

        fornec_hist = []
        try:
            fornec_hist = sb_get(cfg, f"historico_lances?select=fornecedor_cnpj,valor_lance&pncp_id=eq.{opp['pncp_id']}&limit=20") or []
        except Exception as e:
            log(f"  [fornec_hist] sem histórico de lances ({str(e)[:90]})")

        concorrencia_med = medir_concorrencia_orgao(cfg, orgao_info)

        payload = {
            "pncp_id": opp.get("pncp_id"),
            "objeto": opp.get("objeto"),
            "modalidade": opp.get("modalidade"),
            "valor_referencia_gov": opp.get("valor_referencia_gov"),
            "prazo": opp.get("prazo"),
            "score_preliminar_scout": opp.get("score"),
            "orgao": orgao_info,
            "orgao_categoria_modalidade": opp.get("orgao_categoria"),
            "fornecedores_historicos": fornec_hist,

            "concorrencia_medida": concorrencia_med,
        }

        rag_q_str = None
        try:
            if (get_param(cfg, "rag_analyzer_enabled") or "false").lower() in ("true", "1", "yes"):
                _obj = (opp.get("objeto") or "")[:200]
                _mod = (opp.get("modalidade") or "").lower()
                if _obj:
                    rag_q_str = f"{_obj} {_mod} Lei 14133 jurisprudência TCU"
        except Exception:
            rag_q_str = None

        res = call_deepseek("score_licitacao", payload, rag_query=rag_q_str, timeout=180)
        if not res:
            log(f"  [skip] {opp.get('pncp_id')}: DeepSeek no devolvió resultado"); continue

        score_total = float(res.get("score_total", 0) or 0)
        score_deepseek_raw = score_total
        rec = (res.get("recomendacao") or "").lower()

        _pts_conc, _motivo_conc = pts_concorrencia(concorrencia_med)
        _det_ds = res.get("score_detalhado", {}) or {}
        _conc_ds = _det_ds.get("participantes")
        _conc_ds = float(_conc_ds) if isinstance(_conc_ds, (int, float)) else 0.0
        score_total = max(0.0, min(10.0, score_total - _conc_ds + _pts_conc))
        _det_ds["participantes"] = {
            "pts": _pts_conc, "motivo": _motivo_conc,
            "medicao": concorrencia_med, "deepseek_tinha_posto": _conc_ds,
        }
        res["score_detalhado"] = _det_ds

        orgao_boost_aplicado = None
        modalidade_opp_val = (opp.get("modalidade") or "").upper()
        if orgao_info and modalidade_opp_val == "DISPENSA_ELETRONICA":
            tipo_o = orgao_info.get("tipo_orgao")
            porte_o = orgao_info.get("porte")
            if eh_orgao_interessante(tipo_o, porte_o, orgao_tipos_boost):
                novo = min(10.0, score_total + orgao_boost_pts_dispensa)
                orgao_boost_aplicado = {
                    "tipo": tipo_o, "porte": porte_o,
                    "pts": orgao_boost_pts_dispensa,
                    "modalidade": "DISPENSA_ELETRONICA",
                    "score_antes": round(score_total, 2),
                    "score_depois": round(novo, 2),
                }
                score_total = novo

        modal_pts, modal_detalhe = calcular_boost_modalidade(
            opp, modal_boost_disp, modal_boost_curto, modal_curto_h
        )
        modalidade_boost_aplicado = None
        if modal_pts > 0:
            antes = score_total
            score_total = min(10.0, score_total + modal_pts)
            modalidade_boost_aplicado = {
                **modal_detalhe,
                "score_antes": round(antes, 2),
                "score_depois": round(score_total, 2),
            }

        asimetria_boost_aplicado = None
        ratio_post = opp.get("ratio_asimetria")
        if ratio_post is not None:
            try:
                r = float(ratio_post)
                pts = 0.0
                banda = None
                if r >= ratio_mina_oro:
                    pts = asimetria_mina_pts
                    banda = "mina_de_oro"
                elif r >= ratio_bom_min:
                    pts = asimetria_bom_pts
                    banda = "bom"
                if pts > 0:
                    antes = score_total
                    score_total = min(10.0, score_total + pts)
                    asimetria_boost_aplicado = {
                        "ratio": r, "banda": banda, "pts": pts,
                        "score_antes": round(antes, 2),
                        "score_depois": round(score_total, 2),
                    }
            except (TypeError, ValueError):
                pass

        me_epp_boost_aplicado = None
        _me_cat = (opp.get("me_epp_categoria") or "").lower()
        _me_pts = (boost_me_epp_exclusiva if _me_cat == "exclusiva"
                   else boost_me_epp_cota if _me_cat == "cota" else 0.0)
        if _me_pts > 0:
            antes = score_total
            score_total = min(10.0, score_total + _me_pts)
            me_epp_boost_aplicado = {
                "categoria": _me_cat, "pts": _me_pts,
                "score_antes": round(antes, 2),
                "score_depois": round(score_total, 2),
            }

        competencia_aplicado = None
        n_competidores_orgao = None
        banda_competencia = None
        if is_dispensa and opp.get("orgao_id"):
            desde_competencia = (dt.date.today() - dt.timedelta(days=365)).isoformat()
            try:
                comp_rows = sb_get(cfg, f"historico_lances?select=fornecedor_cnpj"
                                        f"&orgao_id=eq.{opp['orgao_id']}"
                                        f"&registrado_em=gte.{desde_competencia}&limit=500") or []
                n_competidores_orgao = len({r["fornecedor_cnpj"] for r in comp_rows
                                            if r.get("fornecedor_cnpj")})
            except Exception as e:

                log(f"  [GATE 0.7 competência] sem base ({str(e)[:90]}) — não pondera")
                n_competidores_orgao = None
            if n_competidores_orgao is not None:
                if n_competidores_orgao <= competencia_thresh_poca:
                    banda_competencia = "poca"
                    pts = competencia_boost_poca
                elif n_competidores_orgao > competencia_thresh_mucha:
                    banda_competencia = "mucha"
                    pts = competencia_malus_mucha
                else:
                    banda_competencia = "media"
                    pts = 0.0
                if pts != 0.0:
                    antes = score_total
                    score_total = max(0.0, min(10.0, score_total + pts))
                    competencia_aplicado = {
                        "n_competidores": n_competidores_orgao,
                        "banda": banda_competencia,
                        "pts": pts,
                        "score_antes": round(antes, 2),
                        "score_depois": round(score_total, 2),
                    }
                else:
                    competencia_aplicado = {
                        "n_competidores": n_competidores_orgao,
                        "banda": banda_competencia,
                        "pts": 0.0,
                    }

        geo_boost_aplicado = None
        try:
            from anti_bot_utils import distancia_uf_km
            orgao_uf = (orgao_info or {}).get("uf") if orgao_info else None
            seller_uf = None

            if orgao_uf:

                if orgao_uf.upper() == "RS":
                    antes = score_total
                    score_total = min(10.0, score_total + geo_mesmo_uf_pts)
                    geo_boost_aplicado = {
                        "tipo": "mesmo_estado_operador",
                        "orgao_uf": orgao_uf, "pts": geo_mesmo_uf_pts,
                        "score_antes": round(antes, 2),
                        "score_depois": round(score_total, 2),
                    }
        except Exception:
            pass

        guerra_preco = None
        try:
            if str(get_param(cfg, "analyzer_guerra_hist_ativo", "true")).lower() == "true":

                _itens = sb_get(cfg, "oportunidade_itens?select=descricao,valor_unitario_ref,"
                                     f"valor_total_ref&oportunidade_id=eq.{opp['id']}"
                                     "&descartado=is.false&valor_unitario_ref=not.is.null"
                                     "&order=valor_total_ref.desc.nullslast&limit=1") or []
                _it = _itens[0] if _itens else None
                _ref_unit = float(_it.get("valor_unitario_ref") or 0) if _it else 0
                if _it and _ref_unit > 0 and (_it.get("descricao") or "").strip():
                    from mercado_precos_runner import (_kw_tokens, buscar_local,
                                                       resumo_precos)
                    _toks = _kw_tokens(_it["descricao"])[:2]
                    if _toks:
                        _hoje = dt.date.today()
                        _r = buscar_local(cfg, " ".join(_toks),
                                          (_hoje - dt.timedelta(days=730)).isoformat(),
                                          _hoje.isoformat())

                        _res = resumo_precos(_r.get("rows") or [])
                        if _res.get("suficiente"):
                            _p25 = _res["p25"]
                            _lim = float(get_param(cfg, "analyzer_guerra_p25_vs_ref_pct", "0.7"))
                            if _p25 < _ref_unit * _lim:
                                _pts = float(get_param(cfg, "analyzer_guerra_peso", "0.5"))
                                _antes = score_total
                                score_total = max(0.0, score_total - _pts)
                                guerra_preco = {
                                    "p25_historico": _p25,
                                    "mediana_historica": _res.get("mediana"),
                                    "ref_unitario_item": round(_ref_unit, 2),
                                    "n_homologacoes": _res["n"],
                                    "n_fora_banda": _res.get("n_fora_banda"),
                                    "termo": " ".join(_toks),
                                    "pts": -_pts,
                                    "score_antes": round(_antes, 2),
                                    "score_depois": round(score_total, 2),
                                }
        except Exception as _e:

            log(f"  [guerra-preco] sem sinal: {type(_e).__name__} {str(_e)[:70]}")

        art75 = None
        try:
            if str(get_param(cfg, "analyzer_art75_ativo", "true")).lower() == "true":
                _cnpj_org = (orgao_info or {}).get("cnpj") or opp.get("orgao_cnpj")
                if _cnpj_org:
                    from mercado_signals import oportunidade_art75
                    _op = oportunidade_art75(cfg, _cnpj_org, opp.get("objeto"))
                    if _op and _op.get("n"):
                        _pts75 = float(get_param(cfg, "analyzer_art75_peso", "0.5") or 0.5)
                        _antes75 = score_total
                        score_total = min(10.0, score_total + _pts75)
                        _top = _op["itens"][0]
                        art75 = {
                            "n_itens_desertos": _op["n"],
                            "mais_recente": _top.get("descricao"),
                            "situacao": _top.get("situacao"),
                            "dias_desde": _top.get("dias_desde"),
                            "dias_restantes": _top.get("dias_restantes_art75"),
                            "fundamento": _op["fundamento"],
                            "pts": _pts75,
                            "score_antes": round(_antes75, 2),
                            "score_depois": round(score_total, 2),
                        }
        except Exception as _e:
            log(f"  [art75] sem sinal: {type(_e).__name__} {str(_e)[:70]}")

        coerencia_override = None
        if (rec == "descartar"
                and round(score_total, 1) >= score_min_participar
                and cnae_check.get("compativel")):
            coerencia_override = {
                "de": "descartar",
                "para": "participar",
                "score_total_pos_boost": round(score_total, 1),
                "score_deepseek_raw": round(score_deepseek_raw, 1),
                "score_min_participar": score_min_participar,
                "cnae_compativel": True,
                "motivo": ("descartar incoerente: score>=limiar + CNAE compatível + nenhum "
                           "GATE duro disparou. Override autônomo (sem Telegram)."),
                "justificativa_deepseek": (res.get("justificativa") or "")[:300],
            }
            log(f"  [coerencia] {opp.get('pncp_id')}: DeepSeek disse DESCARTAR mas "
                f"score={score_total:.1f}>={score_min_participar:.0f} + CNAE OK + 0 GATEs duros "
                f"→ OVERRIDE autônomo p/ PARTICIPAR")
            rec = "participar"

        score_detalhado = res.get("score_detalhado", {}) or {}

        score_detalhado["cnae_check"] = {
            "compativel": cnae_check["compativel"],
            "cnaes_match": cnae_check["cnaes_match"],
            "keywords_encontradas": cnae_check["keywords_encontradas"][:8],
            "motivo": cnae_check["motivo"],
            "confianca": round(cnae_check["confianca"], 2),
        }
        if orgao_boost_aplicado:
            score_detalhado["orgao_boost"] = orgao_boost_aplicado
        if modalidade_boost_aplicado:
            score_detalhado["modalidade_boost"] = modalidade_boost_aplicado
        if asimetria_boost_aplicado:
            score_detalhado["asimetria_boost"] = asimetria_boost_aplicado
        if me_epp_boost_aplicado:
            score_detalhado["me_epp_boost"] = me_epp_boost_aplicado
        if competencia_aplicado:
            score_detalhado["competencia_orgao"] = competencia_aplicado
        if geo_boost_aplicado:
            score_detalhado["geo_boost"] = geo_boost_aplicado
        if guerra_preco:
            score_detalhado["guerra_preco_hist"] = guerra_preco
        if art75:
            score_detalhado["art75_deserta"] = art75
        if coerencia_override:
            score_detalhado["coerencia_override"] = coerencia_override
        try:
            sb_post(cfg, "analises", [{
                "oportunidade_id": opp["id"],
                "score_total": round(score_total, 1),
                "score_detalhado_json": score_detalhado,
                "vantagem_mei": bool(res.get("vantagem_mei", False)),
                "margem_estimada": res.get("margem_estimada"),
                "margem_com_credito": res.get("margem_com_credito"),
                "custo_credito_estimado": res.get("custo_credito_estimado"),
                "recomendacao": rec if rec in ("participar", "descartar", "aguardar_aprovacao") else None,
            }])
        except Exception as e:
            log(f"  [skip] {opp.get('pncp_id')}: error guardando análisis: {e}"); continue

        novo_status = status_pos_analise(cfg, opp, rec, orgao_info)

        patch_body = {"status": novo_status, "score": round(score_total, 1)}

        if novo_status == "descartada":
            _motivo_ds = (res.get("justificativa") or "recomendação DeepSeek: descartar")[:200]
            patch_body["prazo_validacao_motivo"] = f"deepseek: {_motivo_ds}"[:200]
            log_descarte_analyzer(opp, "deepseek", _motivo_ds, score=round(score_total, 1))
        if is_dispensa and n_competidores_orgao is not None:
            patch_body["n_competidores_orgao_estimado"] = n_competidores_orgao
            patch_body["banda_competencia"] = banda_competencia

        if n_competidores_orgao is not None:
            try:
                t_calda = int(get_param(cfg, "competidores_threshold_calda", "5") or 5)
                t_avent = int(get_param(cfg, "competidores_threshold_aventureiro", "30") or 30)
                if n_competidores_orgao < t_calda:
                    cat_comp = "calda_longa"
                    motivo = f"n={n_competidores_orgao} < {t_calda} (calda larga)"
                elif n_competidores_orgao > t_avent:
                    cat_comp = "aventureiro"
                    motivo = f"n={n_competidores_orgao} > {t_avent} (aventureiro)"
                else:
                    cat_comp = "trivial"
                    motivo = f"n={n_competidores_orgao} entre {t_calda}-{t_avent} (trivial)"
                patch_body["categoria_competicao"] = cat_comp
                patch_body["categoria_competicao_motivo"] = motivo
                patch_body["competidores_historicos_n"] = n_competidores_orgao
            except Exception as e:
                log(f"  [warn] classificação categoria_competicao falhou: {e}")
        try:
            sb_patch(cfg, f"oportunidades?id=eq.{opp['id']}", patch_body)
        except Exception as e:
            log(f"  [warn] {opp.get('pncp_id')}: actualicé análisis pero falló el PATCH de oportunidad: {e}")

        if novo_status == "descartada":
            descartadas += 1
        else:
            analizadas += 1
        log(f"  {opp.get('pncp_id')}: score {score_total:.1f}/10, recomendación={rec or '?'}, status -> {novo_status}")

        if novo_status == "analisada" and score_total >= score_alerta and not coerencia_override:
            try:
                orgao_nome = '?'
                if opp.get('orgao_id'):
                    rows = sb_get(cfg, f"orgaos?id=eq.{opp['orgao_id']}&select=nome,municipio,uf&limit=1") or []
                    if rows:
                        o0 = rows[0]
                        orgao_nome = f"{o0.get('nome', '?')} ({o0.get('municipio') or '?'}/{o0.get('uf') or 'RS'})"
                margem_txt = f"~{res.get('margem_estimada', 0)}%" if res.get('margem_estimada') else "sem dado"

                pe_dias = opp.get("prazo_entrega_dias")
                prazo_entrega_txt = f"{pe_dias} dias após empenho" if pe_dias else "não informado no edital"
                texto = (
                    f"🎯 <b>Nova oportunidade — Score {score_total:.1f}/10</b>\n\n"
                    f"📋 <i>{(opp.get('objeto') or '')[:160]}</i>\n"
                    f"📑 Modalidade: <b>{fmt_modalidade(opp.get('modalidade'))}</b>\n"
                    f"🏛 <b>{orgao_nome}</b>\n"
                    f"⏰ Sessão fecha: <code>{fmt_prazo(opp.get('prazo'))}</code>\n"
                    f"📦 Prazo entrega: <code>{prazo_entrega_txt}</code>\n"
                    f"💰 Valor ref: <b>R$ {float(opp.get('valor_referencia_gov') or 0):,.2f}</b>\n"
                    f"📈 Margem estim.: <b>{margem_txt}</b>\n\n"
                    f"<i>O hunter já vai buscar fornecedor sozinho — nada a fazer.</i>"
                )

                webapp_url = get_param(cfg, "webapp_url", "http://localhost:3000")
                botones = [[{"text": "📄 Ver edital", "url": f"{webapp_url}/edital/{opp['id']}"}]]
                telegram(cfg, texto, botones=botones)
            except Exception as e:
                log(f"  [warn] {opp.get('pncp_id')}: telegram alerta falhou: {e}")

    log(f"FIN — analizadas={analizadas} descartadas_pre={descartadas_pre} descartadas_pos={descartadas}")

    try:
        pendentes_orgao = sb_get(cfg, "oportunidades?select=id&status=eq.pendente_avaliacao_orgao&limit=1") or []
        analisadas_ready = sb_get(cfg, "oportunidades?select=id&status=eq.analisada&limit=1") or []
        if pendentes_orgao:
            wake_agent(cfg, "orgao")
        if analisadas_ready:

            _falta_full = []
            if (get_param(cfg, "edital_leitura_dois_tempos_ativo", "false") or "false").lower() == "true":
                try:
                    _falta_full = sb_get(cfg, "oportunidades?select=id&status=eq.analisada"
                                              "&edital_lido_full_em=is.null&limit=1") or []
                except Exception:
                    _falta_full = []
            if _falta_full:
                wake_agent(cfg, "edital_reader")
            else:
                wake_agent(cfg, "fornecedor_hunter")
    except Exception as e:
        log(f"[cascade] check falhou: {e}")
    return 0

if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        import traceback; traceback.print_exc(); sys.exit(1)
