import calendar
import datetime as dt
import json
import os
import random
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

from agente_utils import (aplicar_diretivas, cancelar_fila, fmt_modalidade,
                          fmt_prazo, meta_batida, metas_periodos,
                          realizado_periodos, sb_patch, calcular_fase_atual,
                          telegram, wake_agent, get_param, documentos_bloqueiam,
                          empresa_propria, empresa_propria_id, filtro_empresa_propria,
                          tenant_pronto, sb_upsert_opps, empresas_operando, get_param_perfil,
                          pncp_dt_utc, runner_lock_adquirir, runner_lock_liberar,
                          runner_lock_info, objeto_eh_srp,
                          deepseek_falhou, avisar_deepseek_indisponivel,
                          indice_oferta_real, oferta_cobre,
                          pedido_minimo_por_categoria, piso_categoria)
from modalidades import modo_disputa_label, modo_disputa_slug

_IDX_OFERTA = [None]

from cnae_match import verificar_compatibilidade_cnae

from categoria_canonica import (objeto_para_categorias, form_para_canonicas,
                                carregar_vocabulario_db, registrar_vocabulario_extra,
                                escopo_texto_compor, nome_produto_do_item,
                                categoria_comum_lote)

from portal_resolver import resolver_link_cadastro, carregar_portais_index

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PNCP_BASE = "https://pncp.gov.br/api/consulta/v1"

def log(msg):
    try:
        print(msg, flush=True)
    except UnicodeEncodeError:
        try:
            sys.stdout.buffer.write((str(msg) + "\n").encode("utf-8", errors="replace"))
            sys.stdout.flush()
        except Exception:
            print(str(msg).encode("ascii", errors="replace").decode("ascii"), flush=True)

def load_config():
    with open(os.path.join(ROOT, "config.json"), encoding="utf-8") as f:
        return json.load(f)

class PncpEmptyResponse(Exception):
    pass

class PncpWafBlocked(Exception):
    pass

def _retry_after_segs(http_error, default_segs, cap=120):
    try:
        ra = http_error.headers.get("Retry-After") if http_error.headers else None
        if ra:
            return min(int(float(ra)), cap)
    except (TypeError, ValueError, AttributeError):
        pass
    return min(default_segs, cap)

def _dom_simples(url) -> str:
    m = re.search(r"https?://([^/]+)", str(url or ""), re.I)
    return re.sub(r"^www\.", "", m.group(1).lower()) if m else ""

def _portal_casa(usuario, link_dom, usuarios_permitidos, familia_rs, portais_extra):
    if usuario and usuario in usuarios_permitidos:
        return True
    if link_dom and link_dom in familia_rs:
        return True
    for _cod, subs, doms in portais_extra or ():
        if usuario and any(s in usuario for s in subs):
            return True
        if link_dom and link_dom in doms:
            return True
    return False

_COMPRASGOV_USUARIOS = {"compras.gov.br"}

def _eh_comprasgov(usuario) -> bool:
    return (usuario or "").strip().lower() in _COMPRASGOV_USUARIOS

def _item_categoria_coberta(descricao, cats_cobertas, idx_oferta=None) -> bool:
    if not cats_cobertas:
        return True
    cats = objeto_para_categorias(descricao or "")
    if not (not cats or set(cats) & set(cats_cobertas)):
        return False

    if idx_oferta and not oferta_cobre(idx_oferta, descricao):
        return False
    return True

def _decisao_valor_sem_fanout(num_itens, itens_raw, val, target_min, target_max, recovery_ativo):
    sem_dados = (num_itens is None) or (not itens_raw)
    if sem_dados and recovery_ativo:
        return "recovery"
    if (val or 0) <= 0 and recovery_ativo:
        return "recovery"
    if val > 81000:
        return "mei"
    if val < target_min:
        return "abaixo_minimo"
    if val > target_max:
        return "acima_teto"
    return "ok"

def http_json(url, headers=None, timeout=25, retries=3):
    h = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) LicitacoesBR-Scout/2.0",
         "Accept": "application/json"}
    if headers:
        h.update(headers)
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers=h)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read()
                status = r.status
                if status == 204 or (status == 200 and not raw):
                    raise PncpEmptyResponse(f"status={status} len=0")
                try:
                    return json.loads(raw)
                except json.JSONDecodeError as je:
                    snippet = raw[:200].decode("utf-8", errors="replace")
                    if "Request Rejected" in snippet or "support ID" in snippet:

                        raise PncpWafBlocked(snippet[:120])
                    log(f"  [http_json] JSONDecodeError em {url[:80]}... | "
                        f"status={status} len={len(raw)} | first200={snippet!r}")
                    last = je
                    time.sleep(1.5 * (i + 1))
                    continue
        except (PncpEmptyResponse, PncpWafBlocked):
            raise
        except urllib.error.HTTPError as e:
            if e.code == 422:
                raise
            if e.code == 204:
                raise PncpEmptyResponse(f"HTTPError 204")
            last = e
            time.sleep(1.5 * (i + 1))
        except Exception as e:
            last = e
            time.sleep(1.5 * (i + 1))
    raise last

def sb_headers(cfg, extra=None):
    h = {
        "apikey": cfg["supabase"]["service_role_key"],
        "Authorization": f"Bearer {cfg['supabase']['service_role_key']}",
        "Content-Type": "application/json",
    }
    if extra:
        h.update(extra)
    return h

def sb_get(cfg, path):
    return http_json(f"{cfg['supabase']['url']}/rest/v1/{path}", headers=sb_headers(cfg))

def deve_avisar_seco(salvas, salvas_clientes, salvas_anteriores):
    return (salvas == 0 and salvas_clientes == 0
            and salvas_anteriores[:1] == [0] and salvas_anteriores[1:2] != [0])

def sb_post(cfg, path, rows, prefer="resolution=merge-duplicates,return=representation"):
    req = urllib.request.Request(
        f"{cfg['supabase']['url']}/rest/v1/{path}",
        data=json.dumps(rows).encode(),
        headers=sb_headers(cfg, {"Prefer": prefer}),
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())

def telegram(cfg, texto, botones=None, nivel="info"):

    if nivel != "critico":
        try:
            rows = sb_get(cfg, "parametros_sistema?select=valor&chave=eq.telegram_solo_critico&limit=1")
            solo_crit = (rows[0]["valor"] if rows else "true").lower() in ("true", "1", "yes")
            if solo_crit:
                log(f"[telegram] suprimido (nivel=info, solo_critico=on)")
                return
        except Exception:
            pass

    tok = cfg.get("telegram", {}).get("bot_token", "")
    chat = cfg.get("telegram", {}).get("chat_id_admin", "")
    if not tok or not chat:
        log("[telegram] no configurado — salto envío")
        return
    payload = {"chat_id": chat, "text": texto, "parse_mode": "HTML"}
    if botones:
        payload["reply_markup"] = json.dumps({"inline_keyboard": botones})
    data = urllib.parse.urlencode(payload).encode()
    try:
        urllib.request.urlopen(urllib.request.Request(
            f"https://api.telegram.org/bot{tok}/sendMessage", data=data), timeout=15)
    except Exception as e:
        log(f"[telegram] error: {e}")

def get_param(cfg, key, default=None):
    try:
        rows = sb_get(cfg, f"parametros_sistema?select=valor&chave=eq.{key}&limit=1")
        return rows[0]["valor"] if rows else default
    except Exception:
        return default

def _ufs_iterar(uf_filtro):
    if not uf_filtro or uf_filtro.upper() == "NACIONAL":
        return [None]
    ufs = [u.strip().upper() for u in str(uf_filtro).split(",") if u.strip()]
    return ufs or [None]

_DEADLINE = None

COBERTURA_PNCP: list[dict] = []

def _iniciar_deadline(cfg):
    global _DEADLINE
    try:
        mins = float(get_param(cfg, "scout_max_minutos", "35") or 35)
    except (TypeError, ValueError):
        mins = 35.0
    _DEADLINE = time.monotonic() + mins * 60 if mins > 0 else None
    return mins

def _tempo_esgotado():
    return _DEADLINE is not None and time.monotonic() > _DEADLINE

def fetch_pncp(cod, di, dfin, uf_filtro="RS", pausa_pag=2.0, cooldown=12.0, id_usuario=None):
    BACKOFFS = [15, 30, 60, 90, 120]
    idu_qs = f"&idUsuario={int(id_usuario)}" if id_usuario else ""
    out = []

    _cob = []
    for idx_uf, uf in enumerate(_ufs_iterar(uf_filtro)):
        _n_antes_uf = len(out)
        _tot_reg_uf = 0
        if _tempo_esgotado():
            log(f"[pncp] BUDGET esgotado — parando fetch (cod {cod}) com {len(out)} escaneadas; "
                f"segue para scoring/salvamento")
            break
        if idx_uf > 0 and cooldown > 0:
            time.sleep(cooldown)
        uf_qs = f"&uf={uf}" if uf else ""
        pag = 1
        timeouts_seguidos = 0
        waf_total = 0
        http429_total = 0
        http5xx_total = 0
        vazio_total = 0
        total_paginas = None
        while True:
            if _tempo_esgotado():
                log(f"[pncp] BUDGET esgotado em uf={uf} pag={pag} — corta UF ({len(out)} escaneadas)")
                break
            url = (f"{PNCP_BASE}/contratacoes/publicacao?dataInicial={di}&dataFinal={dfin}"
                   f"&codigoModalidadeContratacao={cod}{uf_qs}{idu_qs}&pagina={pag}&tamanhoPagina=50")
            try:
                d = http_json(url, timeout=45, retries=3)
                timeouts_seguidos = 0
            except PncpEmptyResponse:

                if not (total_paginas and pag > total_paginas) and vazio_total < len(BACKOFFS):
                    wait = BACKOFFS[vazio_total]; vazio_total += 1
                    log(f"[pncp] cod {cod} uf={uf or 'NAC'} pag {pag}: vazio prematuro "
                        f"({vazio_total}/{len(BACKOFFS)}, total_pag={total_paginas}) — backoff {wait}s, retry")
                    time.sleep(wait); continue
                break
            except PncpWafBlocked:
                if waf_total >= len(BACKOFFS):
                    log(f"[pncp] cod {cod} uf={uf or 'NAC'} pag {pag}: WAF F5 {waf_total+1}x — corta UF")
                    break
                wait = BACKOFFS[waf_total]
                waf_total += 1
                log(f"[pncp] cod {cod} uf={uf or 'NAC'} pag {pag}: WAF F5 ({waf_total}/{len(BACKOFFS)}) — backoff {wait}s, retry")
                time.sleep(wait)
                continue
            except urllib.error.HTTPError as e:
                if e.code in (422, 204):
                    break

                if e.code == 429:
                    if http429_total >= len(BACKOFFS):
                        log(f"[pncp] cod {cod} uf={uf or 'NAC'} pag {pag}: HTTP 429 {http429_total+1}x — corta UF")
                        break
                    wait = _retry_after_segs(e, BACKOFFS[http429_total])
                    http429_total += 1
                    log(f"[pncp] cod {cod} uf={uf or 'NAC'} pag {pag}: HTTP 429 ({http429_total}/{len(BACKOFFS)}) — backoff {wait}s, retry")
                    time.sleep(wait)
                    continue

                if e.code in (500, 502, 503, 504):
                    if http5xx_total >= len(BACKOFFS):
                        log(f"[pncp] cod {cod} uf={uf or 'NAC'} pag {pag}: HTTP {e.code} {http5xx_total+1}x — corta UF")
                        break
                    wait = BACKOFFS[http5xx_total]
                    http5xx_total += 1
                    log(f"[pncp] cod {cod} uf={uf or 'NAC'} pag {pag}: HTTP {e.code} ({http5xx_total}/{len(BACKOFFS)}) — backoff {wait}s, retry")
                    time.sleep(wait)
                    continue
                log(f"[pncp] cod {cod} uf={uf or 'NAC'} pag {pag}: HTTP {e.code} — corto")
                break
            except Exception as e:
                timeouts_seguidos += 1
                if timeouts_seguidos >= 3:
                    log(f"[pncp] cod {cod} uf={uf or 'NAC'} pag {pag}: {type(e).__name__} (3x consecutivo) — corto")
                    break
                log(f"[pncp] cod {cod} uf={uf or 'NAC'} pag {pag}: {type(e).__name__} — tentando proxima pagina")
                pag += 1
                continue
            regs = d.get("data") or []
            total_reg = d.get("totalRegistros") or 0
            _tot_reg_uf = max(_tot_reg_uf, total_reg)
            if total_paginas is None:
                total_paginas = d.get("totalPaginas") or 0
            if pag == 1 and total_paginas == 1 and total_reg <= 5 and vazio_total < 3:

                wait = BACKOFFS[vazio_total]; vazio_total += 1
                log(f"[pncp] cod {cod} uf={uf or 'NAC'} pag1: total suspeito (regs={len(regs)} "
                    f"totalReg={total_reg}) — retry {vazio_total}/{len(BACKOFFS)}, backoff {wait}s")
                total_paginas = None
                time.sleep(wait); continue
            if not regs:

                if not (total_paginas and pag > total_paginas) and vazio_total < len(BACKOFFS):
                    wait = BACKOFFS[vazio_total]; vazio_total += 1
                    log(f"[pncp] cod {cod} uf={uf or 'NAC'} pag {pag}: data vazia prematura "
                        f"({vazio_total}/{len(BACKOFFS)}, total_pag={total_paginas}) — backoff {wait}s, retry")
                    time.sleep(wait); continue
                break
            vazio_total = 0
            out += regs
            if total_paginas and pag >= total_paginas:
                break
            pag += 1
            time.sleep(pausa_pag + random.uniform(0, pausa_pag * 0.5))
        _cob.append((uf or "NAC", len(out) - _n_antes_uf, _tot_reg_uf, pag, total_paginas or 0))

    _falhas = [c for c in _cob if c[2] and c[1] < c[2]]
    _lidos, _ofer = sum(c[1] for c in _cob), sum(c[2] for c in _cob)
    if _falhas:
        log(f"[cobertura-pncp] cod {cod}: ⚠️ INCOMPLETA — {_lidos}/{_ofer} registos · "
            + " · ".join(f"{u}: {n}/{t} (parou na pág {p} de {tp})"
                         for u, n, t, p, tp in _falhas))
    else:
        log(f"[cobertura-pncp] cod {cod}: ✅ COMPLETA — {_lidos}/{_ofer} registos, "
            f"{len(_cob)} UF, todas as páginas de todas as UF")
    COBERTURA_PNCP.append({"cod": cod, "lidos": _lidos, "oferecidos": _ofer,
                           "ufs": len(_cob), "incompletas": [c[0] for c in _falhas]})
    return out

def medir_universo_pncp(cod, di, dfin, ufs, id_usuario=None, pausa=1.5):
    total_com = total_sem = 0
    for uf in (ufs or [None]):
        for idu in (id_usuario, None):

            qs = (f"?dataInicial={di}&dataFinal={dfin}&codigoModalidadeContratacao={cod}"
                  f"{f'&uf={uf}' if uf else ''}{f'&idUsuario={int(idu)}' if idu else ''}"
                  f"&pagina=1&tamanhoPagina=10")
            try:
                d = http_json(f"{PNCP_BASE}/contratacoes/publicacao{qs}", timeout=30, retries=2)
                n = int((d or {}).get("totalRegistros") or 0)
            except Exception:
                n = 0
            if idu:
                total_com += n
            else:
                total_sem += n
            time.sleep(pausa)
    return {"com_filtro_portal": total_com, "sem_filtro_portal": total_sem,
            "pct_visivel": round(total_com * 100.0 / total_sem, 1) if total_sem else None}

def fetch_pncp_proposta(cod, dfin, uf_filtro="RS", pausa_pag=2.0, cooldown=12.0, id_usuario=None):
    BACKOFFS = [15, 30, 60, 90, 120]

    VAZIO_BACKOFFS = [10, 15, 25]
    idu_qs = f"&idUsuario={int(id_usuario)}" if id_usuario else ""
    out = []
    for idx_uf, uf in enumerate(_ufs_iterar(uf_filtro)):
        if _tempo_esgotado():
            log(f"[pncp/proposta] BUDGET esgotado — parando fetch com {len(out)} escaneadas")
            break
        if idx_uf > 0 and cooldown > 0:
            time.sleep(cooldown)
        uf_qs = f"&uf={uf}" if uf else ""
        pag = 1
        timeouts_seguidos = 0
        waf_total = 0
        http429_total = 0
        http5xx_total = 0
        vazio_total = 0
        total_paginas = None
        while True:
            if _tempo_esgotado():
                log(f"[pncp/proposta] BUDGET esgotado em uf={uf} pag={pag} — corta UF")
                break
            url = (f"{PNCP_BASE}/contratacoes/proposta?dataFinal={dfin}"
                   f"&codigoModalidadeContratacao={cod}{uf_qs}{idu_qs}&pagina={pag}&tamanhoPagina=50")
            try:
                d = http_json(url, timeout=45, retries=3)
                timeouts_seguidos = 0
            except PncpEmptyResponse:

                if not (total_paginas and pag > total_paginas) and vazio_total < len(VAZIO_BACKOFFS):
                    wait = VAZIO_BACKOFFS[vazio_total]; vazio_total += 1
                    log(f"[pncp/proposta] uf={uf or 'NAC'} pag {pag}: vazio prematuro "
                        f"({vazio_total}/{len(VAZIO_BACKOFFS)}, total_pag={total_paginas}) — backoff {wait}s, retry")
                    time.sleep(wait); continue
                break
            except PncpWafBlocked:
                if waf_total >= len(BACKOFFS):
                    log(f"[pncp/proposta] uf={uf or 'NAC'} pag {pag}: WAF F5 {waf_total+1}x — corta UF")
                    break
                wait = BACKOFFS[waf_total]
                waf_total += 1
                log(f"[pncp/proposta] uf={uf or 'NAC'} pag {pag}: WAF F5 ({waf_total}/{len(BACKOFFS)}) — backoff {wait}s, retry")
                time.sleep(wait)
                continue
            except urllib.error.HTTPError as e:
                if e.code in (422, 204):
                    break

                if e.code == 429:
                    if http429_total >= len(BACKOFFS):
                        log(f"[pncp/proposta] uf={uf or 'NAC'} pag {pag}: HTTP 429 {http429_total+1}x — corta UF")
                        break
                    wait = _retry_after_segs(e, BACKOFFS[http429_total])
                    http429_total += 1
                    log(f"[pncp/proposta] uf={uf or 'NAC'} pag {pag}: HTTP 429 ({http429_total}/{len(BACKOFFS)}) — backoff {wait}s, retry")
                    time.sleep(wait)
                    continue

                if e.code in (500, 502, 503, 504):
                    if http5xx_total >= len(BACKOFFS):
                        log(f"[pncp/proposta] uf={uf or 'NAC'} pag {pag}: HTTP {e.code} {http5xx_total+1}x — corta UF")
                        break
                    wait = BACKOFFS[http5xx_total]
                    http5xx_total += 1
                    log(f"[pncp/proposta] uf={uf or 'NAC'} pag {pag}: HTTP {e.code} ({http5xx_total}/{len(BACKOFFS)}) — backoff {wait}s, retry")
                    time.sleep(wait)
                    continue
                log(f"[pncp/proposta] uf={uf or 'NAC'} pag {pag}: HTTP {e.code} — corto")
                break
            except Exception as e:
                timeouts_seguidos += 1
                if timeouts_seguidos >= 3:
                    log(f"[pncp/proposta] uf={uf or 'NAC'} pag {pag}: {type(e).__name__} (3x consecutivo) — corto")
                    break
                log(f"[pncp/proposta] uf={uf or 'NAC'} pag {pag}: {type(e).__name__} — tentando proxima pagina")
                pag += 1
                continue
            regs = d.get("data") or []
            total_reg = d.get("totalRegistros") or 0
            if total_paginas is None:
                total_paginas = d.get("totalPaginas") or 0
            if pag == 1 and total_paginas == 1 and total_reg <= 5 and vazio_total < 3:

                wait = BACKOFFS[vazio_total]; vazio_total += 1
                log(f"[pncp/proposta] uf={uf or 'NAC'} pag1: total suspeito (regs={len(regs)} "
                    f"totalReg={total_reg}) — retry {vazio_total}/{len(BACKOFFS)}, backoff {wait}s")
                total_paginas = None
                time.sleep(wait); continue
            if not regs:
                if not (total_paginas and pag > total_paginas) and vazio_total < len(BACKOFFS):
                    wait = BACKOFFS[vazio_total]; vazio_total += 1
                    log(f"[pncp/proposta] uf={uf or 'NAC'} pag {pag}: data vazia prematura "
                        f"({vazio_total}/{len(BACKOFFS)}, total_pag={total_paginas}) — backoff {wait}s, retry")
                    time.sleep(wait); continue
                break
            vazio_total = 0
            out += regs
            if total_paginas and pag >= total_paginas:
                break
            pag += 1
            time.sleep(pausa_pag + random.uniform(0, pausa_pag * 0.5))
    return out

def _parse_ids_usuario(raw):
    out = []
    for tok in str(raw or "").replace(";", ",").split(","):
        tok = tok.strip()
        if tok.isdigit():
            out.append(int(tok))
    return out

def descobrir_id_usuarios(max_id=40, dias=30):
    di = (dt.date.today() - dt.timedelta(days=dias)).strftime("%Y%m%d")
    dfin = dt.date.today().strftime("%Y%m%d")
    achados = {}
    for idu in range(1, max_id + 1):

        url = (f"{PNCP_BASE}/contratacoes/publicacao?dataInicial={di}&dataFinal={dfin}"
               f"&codigoModalidadeContratacao=8&idUsuario={idu}&pagina=1&tamanhoPagina=10")

        for _tent in range(4):
            try:
                d = http_json(url, timeout=25, retries=1)
                regs = d.get("data") or []
                total = d.get("totalRegistros") or 0
                nome = ((regs[0].get("usuarioNome") or "").strip() if regs else "") or "(sem registros)"
                log(f"  idUsuario={idu}: {nome} · {total} dispensas em {dias}d")
                if regs:
                    achados[idu] = {"nome": nome, "dispensas_30d": total}
                break
            except Exception as e:
                _cod = getattr(e, "code", "")
                if _cod == 429 and _tent < 3:
                    _w = 20 * (_tent + 1)
                    log(f"  idUsuario={idu}: 429 — espera {_w}s (tentativa {_tent + 2}/4)")
                    time.sleep(_w)
                    continue
                log(f"  idUsuario={idu}: {type(e).__name__} {_cod}"
                    + (" ⚠️ NÃO SONDADO (429), não é «sem portal»" if _cod == 429 else ""))
                break
        time.sleep(3.0)
    log(f"[descoberta] {len(achados)} IDs com registros: {achados}")
    log('Próximo passo: parametros_sistema.scout_pncp_id_usuarios = "id1,id2" '
        '(ex.: Compras.gov.br + PROCERGS)')
    return achados

def fetch_detalhe_pncp(cnpj, ano, seq, timeout=30, retries=4):
    if not (cnpj and ano and seq):
        return None
    url = f"{PNCP_BASE}/orgaos/{cnpj}/compras/{ano}/{seq}"
    try:
        return http_json(url, timeout=timeout, retries=retries)
    except Exception:
        return None

def fetch_itens(reg):
    cnpj = (reg.get("orgaoEntidade") or {}).get("cnpj")
    ano = reg.get("anoCompra")
    seq = reg.get("sequencialCompra") or reg.get("numeroCompra")
    if not (cnpj and ano and seq):
        return None, reg.get("criterioJulgamentoNome"), [], [], []
    for path in (
        f"https://pncp.gov.br/api/pncp/v1/orgaos/{cnpj}/compras/{ano}/{seq}/itens",
        f"{PNCP_BASE}/orgaos/{cnpj}/compras/{ano}/{seq}/itens",
    ):
        try:

            itens = []
            paginou_ok = False
            for pagina in range(1, 5):
                try:
                    lote = http_json(f"{path}?pagina={pagina}&tamanhoPagina=50",
                                     timeout=15, retries=1)
                except PncpWafBlocked:
                    raise
                except Exception:
                    if pagina == 1:
                        raise
                    break
                if not isinstance(lote, list):
                    break
                paginou_ok = True
                if not lote:
                    break
                itens += lote
                if len(lote) < 50:
                    break
            if paginou_ok:
                crit = (itens[0].get("criterioJulgamentoNome") if itens else None) or reg.get("criterioJulgamentoNome")
                descs = [(i.get("descricao") or "")[:90] for i in itens][:60]
                benefs = sorted({(i.get("tipoBeneficioNome") or "") for i in itens if i.get("tipoBeneficioNome")})

                itens_raw = [{
                    "numero_item": i.get("numeroItem"),
                    "descricao": (i.get("descricao") or "")[:300],
                    "quantidade": i.get("quantidade"),
                    "valor_unitario_estimado": i.get("valorUnitarioEstimado"),
                    "valor_total": i.get("valorTotal"),
                    "unidade_medida": i.get("unidadeMedida"),
                } for i in itens[:100]]
                return len(itens), crit, descs, benefs, itens_raw
        except PncpWafBlocked:

            return None, reg.get("criterioJulgamentoNome"), [], [], []
        except Exception:
            continue
    return None, reg.get("criterioJulgamentoNome"), [], [], []

def _item_valor(it):
    v = it.get("valor_total") or 0
    if not v and it.get("quantidade") and it.get("valor_unitario_estimado"):
        try:
            v = float(it["quantidade"]) * float(it["valor_unitario_estimado"])
        except Exception:
            v = 0
    return v or 0

_COBERTURA_STOP = {"de", "da", "do", "das", "dos", "para", "com", "em", "e", "a", "o", "c", "p"}

def _tokens_familia(familia):
    from categoria_canonica import _norm
    toks = re.findall(r"[a-z0-9]+", _norm(familia or ""))
    return frozenset(t for t in toks if len(t) >= 2 and t not in _COBERTURA_STOP
                     and not (t.isdigit() and len(t) <= 2))

def _indice_cobertura_catalogo(cfg):
    donos = {}
    try:
        for f in (sb_get(cfg, "fornecedores?select=id,estados_frete_gratis,blacklisted"
                              "&limit=500") or []):
            if f.get("blacklisted"):
                continue
            ufs = f.get("estados_frete_gratis") or []
            donos[f["id"]] = frozenset(u.upper() for u in ufs) if ufs else None
    except Exception:
        return []
    familias = {}
    off = 0
    while True:
        try:

            b = sb_get(cfg, "catalogo_fornecedor_produtos?select=familia,fornecedor_id"
                            f"&ativo=eq.true&order=id.asc&limit=1000&offset={off}") or []
        except Exception:
            break
        for r in b:
            fam = (r.get("familia") or "").strip()
            fid = r.get("fornecedor_id")
            if not fam or fid not in donos:
                continue
            familias.setdefault(fam, set()).add(fid)
        if len(b) < 1000:
            break
        off += 1000
    idx = []
    for fam, fids in familias.items():
        toks = _tokens_familia(fam)
        if toks:
            idx.append((toks, [donos[fid] for fid in fids]))
    return idx

_DESCRICAO_HEAD_STOP = _COBERTURA_STOP | {"kit", "conjunto", "jogo", "caixa", "pacote",
                                          "unidade", "peca", "pecas", "material", "tipo"}

def _head_descricao(texto):
    from categoria_canonica import _norm
    for t in re.findall(r"[a-z0-9]+", _norm(texto or "")):
        if len(t) >= 3 and not t.isdigit() and t not in _DESCRICAO_HEAD_STOP:
            return t
    return None

def _avisar_catalogo_sem_contato(cfg, nomes):
    if not nomes:
        return
    marca = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                         "data", "_aviso_catalogo_sem_contato.json")
    hoje = dt.date.today().isoformat()
    try:
        os.makedirs(os.path.dirname(marca), exist_ok=True)
        if os.path.exists(marca):
            if json.load(open(marca, encoding="utf-8")).get("dia") == hoje:
                return
    except Exception:
        pass
    try:
        telegram(cfg, "📇 <b>Catálogo sem contato</b>\n\n"
                      + "\n".join(f"• <b>{n}</b>" for n in sorted(nomes))
                      + "\n\nEstes fornecedores TÊM catálogo e entram nas buscas, mas <b>não têm "
                        "WhatsApp/email/GHL</b> — se um ítem só tiver estes como fonte, a cotação "
                        "não sai. Carregá o contato em /marcas.", nivel="critico")
        json.dump({"dia": hoje}, open(marca, "w", encoding="utf-8"))
    except Exception as e:
        log(f"[cobertura-descricao] aviso 'sem contato' falhou: {type(e).__name__}")

def _indice_cobertura_descricao(cfg):
    donos, cats_dono, sem_contato = {}, {}, []
    try:
        for f in (sb_get(cfg, "fornecedores?select=id,nome,categorias,estados_frete_gratis,"
                              "blacklisted,ghl_contact_id,whatsapp,email&limit=500") or []):
            if f.get("blacklisted"):
                continue
            ufs = f.get("estados_frete_gratis") or []
            donos[f["id"]] = frozenset(u.upper() for u in ufs) if ufs else None
            cats_dono[f["id"]] = set(form_para_canonicas(f.get("categorias") or []))
            if not (f.get("ghl_contact_id") or f.get("whatsapp") or f.get("email")):
                sem_contato.append((f["id"], f.get("nome") or "?"))
    except Exception:
        return {}, 0
    heads = {}
    n_prod = n_fora = n_sem_cat = 0
    donos_com_catalogo = set()
    off = 0
    while True:
        try:

            b = sb_get(cfg, "catalogo_fornecedor_produtos?select=descricao_norm,descricao,"
                            f"fornecedor_id&ativo=eq.true&order=id.asc&limit=1000&offset={off}") or []
        except Exception:
            break
        for r in b:
            fid = r.get("fornecedor_id")
            if fid not in donos:
                continue
            donos_com_catalogo.add(fid)
            txt = r.get("descricao_norm") or r.get("descricao") or ""

            _cats_prod = set(objeto_para_categorias(txt))
            _ativas = cats_dono.get(fid) or set()
            if _cats_prod and _ativas and not (_cats_prod & _ativas):
                n_fora += 1
                continue
            if not _cats_prod:
                n_sem_cat += 1
            h = _head_descricao(txt)
            if h:
                heads.setdefault(h, set()).add(fid)
                n_prod += 1
        if len(b) < 1000:
            break
        off += 1000
    log(f"[cobertura-descricao] indexados {n_prod} · {n_fora} fora das categorias ativas do dono "
        f"(regra Operador 05/08) · {n_sem_cat} sem categoria derivável (fail-open, contam)")
    _nomes_sem_contato = [n for fid, n in sem_contato if fid in donos_com_catalogo]
    if _nomes_sem_contato:
        log(f"[cobertura-descricao] ⚠️ com catálogo mas SEM contato (entram na cobertura, "
            f"mas não se podem cotizar): {', '.join(sorted(_nomes_sem_contato))}")
        _avisar_catalogo_sem_contato(cfg, _nomes_sem_contato)
    return {h: [donos[fid] for fid in fids] for h, fids in heads.items()}, n_prod

def _cobertura_itens_descricao(idx, descs, uf):
    uf = (uf or "").upper()
    uteis = [d for d in (descs or []) if d and len(str(d).strip()) >= 4]
    if not idx or not uteis:
        return 0.0, 0
    cobertos = sem_uf = 0
    for d in uteis:
        h = _head_descricao(str(d))
        donos_ufs = None
        if h:
            donos_ufs = idx.get(h) or idx.get(h[:-1] if h.endswith("s") else h + "s")
        if not donos_ufs:
            continue
        if any(du is None or uf in du for du in donos_ufs):
            cobertos += 1
        else:
            sem_uf += 1
    return cobertos / len(uteis), sem_uf

DEMANDA_SEM_CATALOGO_LOG = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                        "data", "scout_demanda_sem_catalogo.jsonl")
_DEMANDA_LOGGED = 0

def _log_demanda_sem_catalogo(c, descs, cap=40):
    global _DEMANDA_LOGGED
    if _DEMANDA_LOGGED >= cap:
        return
    try:
        os.makedirs(os.path.dirname(DEMANDA_SEM_CATALOGO_LOG), exist_ok=True)
        agora = dt.datetime.now(dt.timezone.utc)
        if _DEMANDA_LOGGED == 0 and os.path.exists(DEMANDA_SEM_CATALOGO_LOG):
            corte = (agora - dt.timedelta(days=30)).isoformat()
            try:
                with open(DEMANDA_SEM_CATALOGO_LOG, encoding="utf-8") as f:
                    vivas = [l for l in f if l.strip() and json.loads(l).get("ts", "") >= corte]
                with open(DEMANDA_SEM_CATALOGO_LOG + ".tmp", "w", encoding="utf-8") as f:
                    f.writelines(vivas)
                os.replace(DEMANDA_SEM_CATALOGO_LOG + ".tmp", DEMANDA_SEM_CATALOGO_LOG)
            except Exception:
                pass
        with open(DEMANDA_SEM_CATALOGO_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps({
                "ts": agora.isoformat(),
                "uf": c.get("uf_orgao"),
                "pncp_id": c.get("pncp_id"),
                "objeto": str(c.get("objeto") or "")[:150],
                "itens": [str(d)[:120] for d in (descs or [])[:8]],
            }, ensure_ascii=False) + "\n")
        _DEMANDA_LOGGED += 1
    except Exception:
        pass

def _cobertura_itens(idx, descs, uf):
    from categoria_canonica import _norm
    uf = (uf or "").upper()
    uteis = [d for d in (descs or []) if d and len(str(d).strip()) >= 4]
    if not idx or not uteis:
        return 0.0, 0
    cobertos = sem_uf = 0
    for d in uteis:
        words = set(re.findall(r"[a-z0-9]+", _norm(str(d))))
        matchou = coberto = False
        for toks, donos_ufs in idx:
            if not all((t in words or t + "s" in words) for t in toks):
                continue
            matchou = True
            if any(du is None or uf in du for du in donos_ufs):
                coberto = True
                break
        if coberto:
            cobertos += 1
        elif matchou:
            sem_uf += 1
    return cobertos / len(uteis), sem_uf

SEM_CATEGORIA_LOG = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                 "data", "scout_sem_categoria_log.jsonl")
_SEM_CAT_LOGGED: dict[str, int] = {}

def _log_sem_categoria(x, objeto, motivo="sem_categoria_reconhecida", cats=None):
    global _SEM_CAT_LOGGED
    if _SEM_CAT_LOGGED.get(motivo, 0) >= 30:
        return
    primeira = not _SEM_CAT_LOGGED
    try:
        os.makedirs(os.path.dirname(SEM_CATEGORIA_LOG), exist_ok=True)
        agora = dt.datetime.now(dt.timezone.utc)
        if primeira and os.path.exists(SEM_CATEGORIA_LOG):
            corte = (agora - dt.timedelta(days=7)).isoformat()
            try:
                with open(SEM_CATEGORIA_LOG, encoding="utf-8") as f:
                    vivas = [l for l in f if l.strip() and json.loads(l).get("ts", "") >= corte]
                with open(SEM_CATEGORIA_LOG + ".tmp", "w", encoding="utf-8") as f:
                    f.writelines(vivas)
                os.replace(SEM_CATEGORIA_LOG + ".tmp", SEM_CATEGORIA_LOG)
            except Exception:
                pass
        with open(SEM_CATEGORIA_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps({
                "ts": agora.isoformat(),
                "uf": ((x.get("unidadeOrgao") or {}).get("ufSigla") or ""),
                "pncp_id": x.get("numeroControlePNCP") or x.get("numeroControlePncp"),
                "objeto": (objeto or "")[:200],
                "motivo": motivo,

                "cats": sorted(cats) if cats else [],
            }, ensure_ascii=False) + "\n")
        _SEM_CAT_LOGGED[motivo] = _SEM_CAT_LOGGED.get(motivo, 0) + 1
    except Exception:
        pass

def _item_match_keyword(it, keywords_empresa):
    if not keywords_empresa:
        return True
    d_low = (it.get("descricao") or "").lower()
    return any(re.search(rf"\b{re.escape(kw)}s?\b", d_low) for kw in keywords_empresa)

def _preco_ou_none(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f > 0 else None

def _criar_itens_opp(cfg, opp_id, c, item_auto_default):
    fanout = c.get("itens_fanout") or []
    filas = []
    if fanout:
        for idx, it in enumerate(fanout, start=1):
            filas.append({
                "oportunidade_id": opp_id,
                "numero_item": it.get("numero_item") or idx,
                "descricao": (it.get("descricao") or "")[:300],
                "quantidade": it.get("quantidade"),
                "unidade": it.get("unidade_medida"),

                "valor_unitario_ref": _preco_ou_none(it.get("valor_unitario_estimado")),
                "valor_total_ref": _preco_ou_none(it.get("_valor") or it.get("valor_total")),
                "negociacao_status": "pendente",
            })

        _ns_usados = {f["numero_item"] for f in filas}
        for it in (c.get("itens_fora_banda") or []):
            _n = it.get("numero_item")

            if not _n or _n in _ns_usados:
                continue
            _ns_usados.add(_n)
            filas.append({
                "oportunidade_id": opp_id,
                "numero_item": _n,
                "descricao": (it.get("descricao") or "")[:300],
                "quantidade": it.get("quantidade"),
                "unidade": it.get("unidade_medida"),
                "valor_unitario_ref": _preco_ou_none(it.get("valor_unitario_estimado")),
                "valor_total_ref": _preco_ou_none(it.get("_valor") or it.get("valor_total")),
                "negociacao_status": "pendente",
                "descartado": True,
                "descarte_motivo": it.get("_descarte_motivo"),
                "descartado_em": dt.datetime.now(dt.timezone.utc).isoformat(),
            })
    elif item_auto_default:

        vref = _preco_ou_none(c.get("valor_referencia_gov"))
        filas.append({
            "oportunidade_id": opp_id,
            "numero_item": 1,
            "descricao": (c.get("objeto") or "(item único)")[:300],
            "quantidade": 1,
            "valor_unitario_ref": vref,
            "valor_total_ref": vref,
            "negociacao_status": "pendente",
        })
    if not filas:
        return 0
    try:

        res = sb_post(cfg, "oportunidade_itens?on_conflict=oportunidade_id,numero_item",
                      filas, prefer="resolution=ignore-duplicates,return=representation")
        return len(res) if isinstance(res, list) else len(filas)
    except Exception as e:
        log(f"[fanout] erro criando itens opp {opp_id}: {type(e).__name__} {str(e)[:90]}")
        return 0

_UFS_BRASIL_GESTOR = ["AC", "AL", "AP", "AM", "BA", "CE", "DF", "ES", "GO", "MA", "MT", "MS",
                      "MG", "PA", "PB", "PR", "PE", "PI", "RJ", "RN", "RS", "RO", "RR", "SC",
                      "SP", "SE", "TO"]

def _norm_simple(s):
    import unicodedata
    s = unicodedata.normalize("NFKD", str(s or ""))
    return "".join(c for c in s if not unicodedata.combining(c)).lower().strip()

def _clientes_gestor(cfg):
    try:
        return [e for e in (empresas_operando(cfg) or []) if e.get("perfil") == "cliente_gestor"]
    except Exception as e:
        log(f"[gestor] erro lendo clientes: {str(e)[:80]}")
        return []

def _ufs_do_cliente(emp):
    radio = (emp.get("radio_operacao") or "nacional").lower()
    if radio == "nacional":
        return set(_UFS_BRASIL_GESTOR)
    if radio == "regional":
        return {str(u).upper() for u in (emp.get("radio_ufs") or []) if str(u).strip()}
    uf = (emp.get("uf_sede") or "").upper().strip()
    return {uf} if uf else set()

def _municipios_do_cliente(emp):
    out = set()
    for m in (emp.get("radio_municipios") or []):
        nome = m.get("nome") if isinstance(m, dict) else m
        if nome:
            out.add(_norm_simple(nome))
    return out

def _orgao_id_light(cfg, cnpj_org, x):
    if not cnpj_org:
        return None
    try:
        orows = sb_get(cfg, f"orgaos?cnpj=eq.{cnpj_org}&select=id&limit=1") or []
        if orows:
            return orows[0]["id"]
        org = x.get("orgaoEntidade") or {}
        u = x.get("unidadeOrgao") or {}
        ins = sb_post(cfg, "orgaos?on_conflict=cnpj", [{
            "cnpj": cnpj_org,
            "nome": org.get("razaoSocial") or cnpj_org,
            "uf": u.get("ufSigla"),
            "municipio": u.get("municipioNome"),
        }], prefer="resolution=ignore-duplicates,return=representation")
        return ins[0]["id"] if ins else None
    except Exception:
        return None

def _match_gestor_clientes(cfg, clientes, crudas):
    from cnae_match import verificar_compatibilidade_cnae
    total_salvas = 0
    cap = int(get_param(cfg, "gestor_radar_max_por_cliente", "20") or 20)
    item_auto = (get_param(cfg, "item_auto_criar_default", "true") or "true").lower() == "true"
    agora = dt.datetime.now(dt.timezone.utc)

    for emp in clientes:
        cid = emp.get("id")
        nome = emp.get("razao_social") or str(cid)[:8]
        perfil = emp.get("matching_perfil")
        if not isinstance(perfil, dict) or not perfil.get("keywords_incluir"):
            log(f"[gestor] {nome}: SEM matching_perfil — completar portafolio em /gestor/clientes")
            continue
        ufs = _ufs_do_cliente(emp)
        if not ufs:
            log(f"[gestor] {nome}: radio de operação sem UFs — pulando")
            continue
        municipios = (_municipios_do_cliente(emp)
                      if (emp.get("radio_operacao") or "").lower() == "municipal" else None)
        modalidades = {m.strip().lower() for m in
                       (get_param_perfil(cfg, emp, "modalidades_ativas", "dispensa") or "dispensa").split(",")
                       if m.strip()}
        try:
            vmin = float(get_param_perfil(cfg, emp, "scout_valor_min", "500") or 0)
        except (TypeError, ValueError):
            vmin = 0.0
        _vmax_raw = get_param_perfil(cfg, emp, "scout_valor_max", "") or ""
        try:
            vmax = float(_vmax_raw) if str(_vmax_raw).strip() else None
        except (TypeError, ValueError):
            vmax = None
        try:
            exist = {o["pncp_id"] for o in sb_get(
                cfg, f"oportunidades?select=pncp_id&empresa_id=eq.{cid}&limit=2000") or []}
        except Exception:
            exist = set()

        rows = []
        st = {"dup": 0, "uf": 0, "mod": 0, "prazo": 0, "valor": 0, "perfil": 0}
        for x in crudas:
            if len(rows) >= cap:
                break
            pncp_id = x.get("numeroControlePNCP")
            if not pncp_id:
                continue
            if pncp_id in exist:
                st["dup"] += 1; continue
            u = x.get("unidadeOrgao") or {}
            if (u.get("ufSigla") or "").upper() not in ufs:
                st["uf"] += 1; continue
            if municipios is not None and _norm_simple(u.get("municipioNome")) not in municipios:
                st["uf"] += 1; continue
            mod_nome = ("dispensa" if x.get("_modalidade") == "DISPENSA_ELETRONICA"
                        else "pregao" if x.get("_modalidade") == "PREGAO_ELETRONICO" else None)
            if mod_nome not in modalidades:
                st["mod"] += 1; continue

            prazo = pncp_dt_utc(x.get("dataEncerramentoProposta"))
            if prazo:
                try:
                    pdt = dt.datetime.fromisoformat(prazo)
                    if pdt <= agora:
                        st["prazo"] += 1; continue
                except Exception:
                    pass
            try:
                val = float(x.get("valorTotalEstimado") or 0)
            except (TypeError, ValueError):
                val = 0.0
            if val and (val < vmin or (vmax and val > vmax)):
                st["valor"] += 1; continue
            objeto = (x.get("objetoCompra") or "").replace("\n", " ").replace("\r", " ").strip()
            if not objeto:
                continue
            chk = verificar_compatibilidade_cnae(objeto, [],
                                                 vende_servicos=bool(emp.get("vende_servicos")),
                                                 perfil_matching=perfil)

            if not chk["compativel"] or float(chk.get("confianca") or 0) < 0.6:
                st["perfil"] += 1; continue
            org = x.get("orgaoEntidade") or {}
            cnpj_org = "".join(ch for ch in str(org.get("cnpj") or "") if ch.isdigit())
            rows.append({
                "empresa_id": cid,
                "pncp_id": pncp_id,
                "objeto": objeto,
                "orgao_id": _orgao_id_light(cfg, cnpj_org, x),
                "valor_referencia_gov": val or None,
                "prazo": prazo,
                "data_abertura_proposta": pncp_dt_utc(x.get("dataAberturaProposta")),
                "modalidade": x.get("_modalidade"),

                "modo_disputa_id": x.get("modoDisputaId"),
                "modo_disputa_label": modo_disputa_label(x.get("modoDisputaId")),
                "modo_disputa": modo_disputa_slug(x.get("modoDisputaId")) or "desconhecido",
                "url": f"https://pncp.gov.br/app/editais/{pncp_id}",
                "link_sistema_origem": x.get("linkSistemaOrigem"),
                "unidade_codigo": u.get("codigoUnidade"),
                "unidade_nome": u.get("nomeUnidade"),
                "status": "detectada",
            })

        if not rows:
            log(f"[gestor] {nome}: 0 novas (dup={st['dup']} uf={st['uf']} mod={st['mod']} "
                f"prazo={st['prazo']} valor={st['valor']} perfil={st['perfil']})")
            continue
        try:
            res = sb_upsert_opps(cfg, rows, prefer="resolution=ignore-duplicates,return=representation")
            salvas = len(res) if isinstance(res, list) else 0
        except Exception as e:
            log(f"[gestor] {nome}: erro salvando ({type(e).__name__} {str(e)[:100]})")
            continue
        if salvas < len(rows):
            log(f"[gestor] {nome}: ⚠️ {len(rows) - salvas} fila(s) ignoradas — provável UNIQUE "
                f"simples pré-v137 (a própria já tem esse pncp_id). Aplicar v137 p/ multi-empresa pleno.")

        for r in (res if isinstance(res, list) else []):
            try:
                _criar_itens_opp(cfg, r["id"], {"objeto": r.get("objeto"),
                                                "valor_referencia_gov": r.get("valor_referencia_gov")},
                                 item_auto)
            except Exception:
                pass
        total_salvas += salvas
        log(f"[gestor] {nome}: {salvas} opps salvas (dup={st['dup']} uf={st['uf']} mod={st['mod']} "
            f"prazo={st['prazo']} valor={st['valor']} perfil={st['perfil']})")
        if salvas > 0:
            try:
                telegram(cfg, (f"🏢 [CLIENTE {nome}] Radar: {salvas} nova(s) oportunidade(s) "
                               f"detectada(s) — ver no workspace do cliente."), nivel="info")
            except Exception:
                pass
    return total_salvas

def _classifica_me_epp(tipos_beneficio):

    _uteis = [s.strip() for s in (tipos_beneficio or []) if (s or "").strip()]
    if not _uteis:
        return "desconhecido"
    txt = " | ".join(s.lower() for s in _uteis)
    if "exclusiv" in txt and ("me/epp" in txt or "me /epp" in txt or "micro" in txt):
        return "exclusiva"
    if "cota" in txt and ("me/epp" in txt or "me /epp" in txt or "reservad" in txt):
        return "cota"
    if "subcontrata" in txt:
        return "subcontratacao"
    return "sem_beneficio"

def _parse_filter_output(resultado):
    if isinstance(resultado, dict) and isinstance(resultado.get("aprovadas"), list):
        return resultado["aprovadas"], float(resultado.get("confianca", 0.7) or 0.7)
    raw = (resultado or {}).get("result_raw") if isinstance(resultado, dict) else None
    if not raw:
        return [], 0.0

    try:
        p = json.loads(raw)
        if isinstance(p.get("aprovadas"), list):
            return p["aprovadas"], float(p.get("confianca", 0.6) or 0.6)
    except Exception:
        pass

    try:
        cut = raw.rfind("},")
        if cut > 0:
            cand = raw[:cut + 1] + "]}"
            p = json.loads(cand)
            if isinstance(p.get("aprovadas"), list):
                return p["aprovadas"], 0.5
    except Exception:
        pass
    return [], 0.3

def carregar_keywords_filtradas(cfg) -> tuple[list[str], list[str], str]:
    filtro_marca = (get_param(cfg, "scout_keywords_por_marca_aceita_ativo", "true") or "true").lower() == "true"
    if not filtro_marca:
        rows = sb_get(cfg, "scout_keywords?ativo=eq.true&select=palavra&order=palavra.asc&limit=2000") or []
        palavras = sorted({(r.get("palavra") or "").strip() for r in rows if r.get("palavra")})
        return list(palavras), [], "legacy_todas"

    marcas = sb_get(cfg, "marcas_lideres?decisao_operador=eq.aceito&status_canal=eq.aprovado_ativo&select=categorias") or []
    cats: set[str] = set()
    for m in marcas:
        for c in (m.get("categorias") or []):
            if c:
                cats.add(str(c))
    cats_ord = sorted(cats)

    if not cats_ord:
        return [], [], "sem_marca_aceita"

    cats_csv = ",".join(cats_ord)
    rows = sb_get(cfg, f"scout_keywords?ativo=eq.true&categoria=in.({cats_csv})&select=palavra&order=palavra.asc&limit=2000") or []
    palavras = sorted({(r.get("palavra") or "").strip() for r in rows if r.get("palavra")})
    return list(palavras), cats_ord, "filtrado_por_marca"

def _filtrar_escopo_operador(cfg, aprovadas, by_id, stats):
    if (get_param(cfg, "scout_gate_escopo_ativo", "true") or "true").lower() != "true":
        return aprovadas
    if not aprovadas:
        return aprovadas
    try:
        cats_form = json.loads(get_param(cfg, "scout_categorias_selecionadas", "[]") or "[]")

        try:
            _kw_cat = json.loads(get_param(cfg, "scout_keywords_por_categoria", "{}") or "{}")
        except Exception:
            _kw_cat = {}

        escopo = escopo_texto_compor(cats_form, keywords_por_categoria=_kw_cat)
        cats_canon = sorted(form_para_canonicas(cats_form))
    except Exception as e:
        log(f"[escopo] WARN ao compor o escopo ({e}) — filtro NÃO aplicado")
        return aprovadas
    if not escopo:
        log("[escopo] sem escopo configurado — filtro NÃO aplicado")
        return aprovadas

    try:
        lote_n = int(float(get_param(cfg, "scout_escopo_lote", "25") or 25))
    except (TypeError, ValueError):
        lote_n = 25
    from agente_utils import call_deepseek

    def _texto(a):
        c = by_id.get(a.get("pncp_id")) or {}
        obj = (c.get("objeto") or a.get("objeto") or "")[:300]
        nomes, vistos = [], set()

        for d in (c.get("_descs_cache") or c.get("itens_descricoes") or [])[:25]:
            n = nome_produto_do_item(d)
            k = n.lower()
            if n and k not in vistos:
                vistos.add(k)
                nomes.append(n)
        if nomes:
            return f"{obj} | PRODUTOS DO EDITAL: {'; '.join(nomes)}"[:900]
        return obj

    fora_idx = set()
    for ini in range(0, len(aprovadas), lote_n):
        bloco = aprovadas[ini:ini + lote_n]
        itens = [{"numero": ini + j, "descricao": _texto(a), "specs": {}}
                 for j, a in enumerate(bloco) if _texto(a).strip()]
        if not itens:
            continue
        try:
            resp = call_deepseek("classificar_itens_manejaveis", {
                "itens": itens, "categorias_operador": cats_canon,
                "escopo_produto_texto": escopo[:1500],

                "apenas_escopo": True,
            }, timeout=240) or {}
        except Exception as e:
            log(f"[escopo] WARN lote {ini // lote_n + 1} falhou ({e}) — lote mantido")
            continue
        for v in (resp.get("veredictos") or []):
            if (v or {}).get("decision") == "descarta":
                try:
                    fora_idx.add(int(v.get("numero")))
                except (TypeError, ValueError):
                    pass

    if not fora_idx:
        log(f"[escopo] {len(aprovadas)} aprovadas — nenhuma fora do escopo de Operador")
        return aprovadas

    mantidas = [a for i, a in enumerate(aprovadas) if i not in fora_idx]
    stats["fora_escopo_operador"] = stats.get("fora_escopo_operador", 0) + len(fora_idx)
    log(f"[escopo] {len(fora_idx)} opp(s) FORA do escopo de Operador removidas ANTES do top-N "
        f"(liberam lugar para as de alta conversão) — restam {len(mantidas)}")
    for i in sorted(fora_idx)[:10]:
        if i < len(aprovadas):
            log(f"    [fora-escopo] {_texto(aprovadas[i])[:76]}")
    return mantidas

VIVOS_PRE_DISPUTA = ("detectada", "analisada", "buscando_produto", "buscando_fornecedor",
                     "fornecedor_ok", "aguardando_validacao_fornecedor",
                     "aguardando_lead_time_fornecedor", "aguardando_triangulacao_fornecedor",
                     "aguardando_entrega_modo_fornecedor", "aguardando_confirmacao_produto_exato",
                     "aguardando_ficha_tecnica", "ficha_aguardando_validacao")

def _refrescar_prazos_pncp(cfg) -> int:
    from edital_reader_runner import _fetch_compra_pncp
    from agente_utils import calcular_encerramento_disputa
    alvos = sb_get(cfg, "oportunidades?select=id,pncp_id,status,prazo,data_abertura_proposta,"
                        "modalidade,disputa_duracao_horas,disputa_encerramento_previsto"
                        f"&status=in.({','.join(VIVOS_PRE_DISPUTA + ('lance',))})"
                        "&limit=1000") or []
    n = 0
    for o in alvos:
        try:
            d = _fetch_compra_pncp(o.get("pncp_id") or "")
        except Exception:
            d = None
        if not d:
            continue
        patch = {}
        for _col, _chave in (("prazo", "dataEncerramentoProposta"),
                             ("data_abertura_proposta", "dataAberturaProposta")):
            novo = pncp_dt_utc(d.get(_chave))
            velho = pncp_dt_utc(o.get(_col))
            if novo and str(novo)[:19] != str(velho or "")[:19]:
                patch[_col] = novo
        if not patch:
            continue

        if "prazo" in patch and "DISPENSA" in str(o.get("modalidade") or "").upper():
            _fim, _orig, _dur = calcular_encerramento_disputa(
                patch["prazo"], o.get("disputa_duracao_horas"))
            if _fim:
                patch["disputa_encerramento_previsto"] = _fim
                patch["disputa_encerramento_origem"] = _orig
        try:
            sb_patch(cfg, f"oportunidades?id=eq.{o['id']}", patch)
            n += 1
            _mud = " · ".join(f"{k}: {str(o.get(k))[:16]} → {str(v)[:16]}"
                              for k, v in patch.items())
            log(f"[prazos] {o.get('pncp_id')} [{o.get('status')}] {_mud}")
        except Exception as e:
            log(f"[prazos] WARN {o.get('pncp_id')}: {e}")
    if n:
        log(f"[prazos] {n} opp(s) com data actualizada no PNCP (prorrogação do órgão)")
    return n

def _limpar_opps_vencidas(cfg) -> int:
    agora = dt.datetime.now(dt.timezone.utc)
    base = ("oportunidades?select=id,pncp_id,status,prazo"
            f"&status=in.({','.join(VIVOS_PRE_DISPUTA)})&limit=500")
    try:
        rows = [(o, f"prazo_registro_vencido: prazo {str(o.get('prazo'))[:16]} passou "
                    f"e a opp seguia em '{o.get('status')}'")
                for o in sb_get(cfg, f"{base}&prazo=not.is.null"
                                     f"&prazo=lt.{agora.strftime('%Y-%m-%dT%H:%M:%SZ')}") or []]

        rows += [(o, "sem_prazo_na_fonte: nem o PNCP nem o edital publicam data de proposta "
                     "(edital já lido) — sem prazo não há como participar")
                 for o in sb_get(cfg, f"{base}&prazo=is.null&edital_lido_em=not.is.null") or []]
    except Exception as e:
        log(f"[vencidas] WARN consulta falhou: {e}")
        return 0
    n = 0
    for o, motivo in rows:
        try:
            sb_patch(cfg, f"oportunidades?id=eq.{o['id']}",
                     {"status": "descartada", "prazo_validacao_motivo": motivo})
            n += 1
        except Exception as e:
            log(f"[vencidas] WARN {o.get('pncp_id')}: {e}")
    if n:
        log(f"[vencidas] {n} opp(s) descartada(s): prazo vencido ou inexistente na fonte")
    return n

_PRE_FORNECEDOR = ("detectada", "analisada", "buscando_produto", "buscando_fornecedor",
                   "pendente_avaliacao_orgao")

def _limpar_opps_fora_categoria(cfg) -> int:
    if (get_param(cfg, "scout_limpar_fora_categoria_ativo", "true") or "true").lower() != "true":
        return 0
    try:
        cats_form = json.loads(get_param(cfg, "scout_categorias_selecionadas", "[]") or "[]")
        canon = set(form_para_canonicas(cats_form))
    except Exception:
        return 0
    if not canon:
        return 0
    try:
        rows = sb_get(cfg, "oportunidades?select=id,pncp_id,objeto,status"
                           f"&status=in.({','.join(_PRE_FORNECEDOR)})&limit=500") or []
    except Exception as e:
        log(f"[fora-categoria] WARN consulta falhou: {e}")
        return 0
    n_cat = n_vazia = 0
    for o in rows:
        try:
            itens = sb_get(cfg, f"oportunidade_itens?oportunidade_id=eq.{o['id']}"
                                "&select=descricao,descartado&limit=200") or []
        except Exception:
            continue
        vivos = [i for i in itens if not i.get("descartado")]
        motivo = None
        if itens and not vivos:
            motivo = ("sem_itens_vivos: todos os ítens foram descartados — não há o que cotizar")
            n_vazia += 1
        else:

            cats = set()
            for i in vivos:
                cats |= set(objeto_para_categorias(i.get("descricao") or ""))
            if not cats:
                cats = set(objeto_para_categorias(o.get("objeto") or ""))
            if cats and not (cats & canon):
                motivo = (f"categoria_desativada: {','.join(sorted(cats))} não está entre as "
                          f"categorias selecionadas ({','.join(sorted(canon))})")
                n_cat += 1
        if not motivo:
            continue
        try:
            sb_patch(cfg, f"oportunidades?id=eq.{o['id']}",
                     {"status": "descartada", "prazo_validacao_motivo": motivo[:300]})
            log(f"  [fora-categoria] ✂️ {o.get('pncp_id')} — {motivo[:70]}")
        except Exception as e:
            log(f"[fora-categoria] WARN {o.get('pncp_id')}: {e}")
    if n_cat or n_vazia:
        log(f"[fora-categoria] {n_cat} opp(s) de categoria desligada + {n_vazia} sem ítens vivos "
            f"→ descartadas (limpam o quadro; nada se apaga)")
    return n_cat + n_vazia

def main():
    cfg = load_config()

    try:
        _nv = carregar_vocabulario_db(cfg)
        log(f"[vocab] {_nv} termos aprendidos carregados no clasificador")
    except Exception as e:
        log(f"[vocab] WARN carregar_vocabulario_db: {e}")
    log(f"=== Scout v2 — {dt.datetime.now():%Y-%m-%d %H:%M} ===")
    if _IDX_OFERTA[0] is None:
        _IDX_OFERTA[0] = indice_oferta_real(cfg)
        _ab = [c for c, e in (_IDX_OFERTA[0] or {}).items() if e.get("aberta")]
        log(f"[oferta] {len(_IDX_OFERTA[0] or {})} categorias com oferta real"
            + (f" · ABERTAS (fornecedor sem keywords nem catálogo): {sorted(_ab)}" if _ab else ""))
    _mins_budget = _iniciar_deadline(cfg)
    log(f"[budget] wall-clock da corrida: {_mins_budget:.0f} min "
        f"(timeout do agente Paperclip = 45 min; ao esgotar, para de paginar e SALVA o que tem)")

    try:
        _kws, _cats_ativas, _kw_origem = carregar_keywords_filtradas(cfg)
    except Exception as e:
        log(f"  WARN carregar_keywords_filtradas: {e}")
        _kws, _cats_ativas, _kw_origem = [], [], "erro"
    _regiao = get_param(cfg, "operador_regiao_foco", "RS,SC,PR") or "RS,SC,PR"
    log("|")
    log("| === FILTRO ATIVO DO SCOUT (Operador) ===")
    log(f"|   Estados:     {_regiao}")
    log(f"|   Origem KWs:  {_kw_origem}" + (f"  cats={','.join(_cats_ativas)}" if _cats_ativas else ""))
    _kw_modo = (get_param(cfg, "scout_keywords_modo", "boost") or "boost").lower()
    if _kw_modo not in ("boost", "estrito"):
        _kw_modo = "boost"
    if _kws:
        if _kw_modo == "estrito":
            log(f"|   Keywords:    {len(_kws)} palavra(s) -- MODO ESTRITO (so opps com match)")
        else:
            log(f"|   Keywords:    {len(_kws)} palavra(s) -- MODO BOOST (boost score, nao descarta)")
        log(f"|     -> {', '.join(_kws[:20])}{' ...' if len(_kws) > 20 else ''}")
    elif _kw_origem == "sem_marca_aceita":
        log(f"|   Keywords:    ZERO -- nenhuma marca aceita. Scout nao busca opps.")
    else:
        log(f"|   Keywords:    nenhuma -- traz tudo que passa filtros basicos")
    _me_epp = (get_param(cfg, "scout_apenas_me_epp", "false") or "false").lower() == "true"
    log(f"|   ME/EPP:      {'SO exclusividade ou cota -- APENAS no ComprasGov' if _me_epp else 'todas (sem filtro)'}")
    log("| =========================================")
    log("|")

    operacoes = (get_param(cfg, "operacoes_ativas", str(cfg.get("operacoes_ativas", "false")).lower()) or "").lower() != "false"
    if not operacoes:
        log("ABORT silencioso: operacoes_ativas=false"); return 0

    _refrescar_prazos_pncp(cfg)
    _limpar_opps_vencidas(cfg)
    _limpar_opps_fora_categoria(cfg)

    clientes = _clientes_gestor(cfg)
    propria_pausada = None

    _doc_bloq, _doc_motivos = documentos_bloqueiam(cfg)
    if _doc_bloq:
        if not clientes:
            log(f"ABORT silencioso: documentos vencidos/faltantes → {', '.join(_doc_motivos)}"); return 0
        propria_pausada = f"documentos: {', '.join(_doc_motivos)}"

    _override_manual = False
    _manual_ate = (get_param(cfg, "scout_run_manual_ate", "") or "").strip()
    if _manual_ate:
        try:
            _ate = dt.datetime.fromisoformat(_manual_ate.replace("Z", "+00:00"))
            if dt.datetime.now(dt.timezone.utc) <= _ate:
                _override_manual = True
        except (ValueError, TypeError):
            pass

    if (get_param(cfg, "scout_apenas_manual", "true") or "true").lower() == "true" \
            and not _override_manual:
        log("ABORT silencioso: scout_apenas_manual=true e esta corrida não veio do botão "
            "'Rodar scout' (Operador 11/08). Para voltar a corridas automáticas, pôr "
            "scout_apenas_manual=false em parametros_sistema.")
        return 0

    if (get_param(cfg, "scout_guard_horario_laboral", "true") or "true").lower() == "true":
        try:
            from zoneinfo import ZoneInfo
            _agora_brt = dt.datetime.now(ZoneInfo("America/Sao_Paulo"))
        except Exception:
            _agora_brt = dt.datetime.now()
        try:
            _h_ini = int(get_param(cfg, "scout_janela_hora_inicio", "12") or "12")
            _h_fim = int(get_param(cfg, "scout_janela_hora_fim", "19") or "19")
        except (TypeError, ValueError):
            _h_ini, _h_fim = 12, 19
        if _override_manual:
            log(f"[manual] corrida disparada da webapp — guard de janela ignorado ({_agora_brt:%a %Hh})")
        elif _agora_brt.weekday() >= 5 or not (_h_ini <= _agora_brt.hour < _h_fim):
            log(f"ABORT silencioso: fora do horário laboral ({_agora_brt:%a %Hh}) — scout só {_h_ini}-{_h_fim}h L-V")
            return 0

    diretivas_ceo = aplicar_diretivas(cfg, "scout") or {}
    orgaos_blacklist_cnpj = set()
    for _chave, _valor in diretivas_ceo.items():
        _p = _valor.get("params", {}) if isinstance(_valor, dict) else {}
        if _p.get("acao") == "blacklist_orgao" and _p.get("cnpj"):
            orgaos_blacklist_cnpj.add("".join(c for c in str(_p["cnpj"]) if c.isdigit()))
    if orgaos_blacklist_cnpj:
        log(f"[diretivas] {len(orgaos_blacklist_cnpj)} órgão(s) blacklist por diretiva CEO")

    try:

        emp = empresa_propria(cfg, select="pregoes_ativo,dispensas_ativo,uf_sede") or {}
    except Exception as e:
        log(f"ABORT: no pude leer empresa_config: {e}"); return 1

    _uf_sede = (emp.get("uf_sede") or "").strip().upper()
    modos = []
    if emp.get("dispensas_ativo"):
        modos.append(("dispensa", cfg["portais"][0]["modalidade_dispensa"], "DISPENSA_ELETRONICA"))
    if emp.get("pregoes_ativo"):
        modos.append(("pregao", cfg["portais"][0].get("modalidade_pregao", 6), "PREGAO_ELETRONICO"))
    if not modos:
        if not clientes:
            log("ABORT silencioso: ninguna modalidad activa (pregoes_ativo=false y dispensas_ativo=false)"); return 0
        propria_pausada = propria_pausada or "nenhuma modalidade própria ativa"

    _modos_nomes = {m[0] for m in modos}
    for _emp_c in clientes:
        for _mn in (get_param_perfil(cfg, _emp_c, "modalidades_ativas", "dispensa") or "").split(","):
            _mn = _mn.strip().lower()
            if _mn == "dispensa" and "dispensa" not in _modos_nomes:
                modos.append(("dispensa", cfg["portais"][0]["modalidade_dispensa"], "DISPENSA_ELETRONICA"))
                _modos_nomes.add("dispensa")
            elif _mn == "pregao" and "pregao" not in _modos_nomes:
                modos.append(("pregao", cfg["portais"][0].get("modalidade_pregao", 6), "PREGAO_ELETRONICO"))
                _modos_nomes.add("pregao")
    if not modos:
        log("ABORT silencioso: nenhuma modalidade ativa (própria nem clientes)"); return 0

    hoy = dt.date.today()

    metas = metas_periodos(cfg)
    real = realizado_periodos(cfg, hoy)
    batida = meta_batida(metas, real)

    if batida in ("mes", "semana"):

        n = cancelar_fila(cfg, motivo=f"meta {batida} cumplida")
        if n > 0:
            per = "semanal" if batida == "semana" else "mensal"
            cuando = "na semana que vem" if batida == "semana" else "no próximo mês"
            telegram(cfg, f"🎯 <b>Meta {per} cumprida — LicitacoesBR</b>\n"
                          f"Fila de {n} licitação(ões) em espera cancelada. As licitações retomam {cuando} "
                          f"(ou antes, se você aumentar a meta). Disputas já em sala continuam normalmente.")
        if not clientes:
            log(f"ABORT: meta {batida} cumplida — fila cancelada ({n})"); return 0
        propria_pausada = propria_pausada or f"meta {batida} cumprida"
    elif batida == "dia":

        if not clientes:
            log(f"ABORT silencioso: meta diaria cumplida ({real['dia']:.0f} >= {metas['meta_diaria']:.0f}) — solo se para el scout"); return 0
        propria_pausada = propria_pausada or "meta diária cumprida"

    meta_diaria = metas["meta_diaria"]
    if not meta_diaria:
        dias_uteis = sum(1 for d in range(1, calendar.monthrange(hoy.year, hoy.month)[1] + 1)
                         if dt.date(hoy.year, hoy.month, d).weekday() < 5)
        meta_mensal = float(get_param(cfg, "meta_mensal", cfg.get("meta_mensal", 20000)) or 20000)
        meta_diaria = meta_mensal / max(dias_uteis, 1)
    saldo = float(get_param(cfg, "saldo_disponivel", "999999") or 999999)
    if saldo < meta_diaria:

        hoje_str = hoy.isoformat()
        ultimo_aviso = get_param(cfg, "scout_aviso_saldo_data", "")
        if ultimo_aviso != hoje_str:
            telegram(cfg,
                f"⚠️ <b>Scout em PAUSA</b>\n"
                f"Capital R$ {saldo:,.0f} &lt; meta_diária R$ {meta_diaria:,.0f}.\n"
                f"Fila intacta — re-carregue o saldo em /financeiro ou ajuste meta_diária.",
                nivel="critico", acao=True)
            try:
                sb_post(cfg, "parametros_sistema?on_conflict=chave",
                        [{"chave": "scout_aviso_saldo_data", "valor": hoje_str,
                          "descricao": "Data último aviso saldo insuficiente (anti-spam)"}],
                        prefer="resolution=merge-duplicates,return=minimal")
            except Exception:
                pass
        if not clientes:
            log(f"ABORT: capital {saldo:.0f} < meta_diaria {meta_diaria:.0f} — pausa (fila intacta)"); return 0
        propria_pausada = propria_pausada or f"saldo R${saldo:,.0f} < meta diária"

    gap = max(0.0, meta_diaria - real["dia"])
    referencia = gap if gap > 0 else meta_diaria

    pedido_min_por_cat = pedido_minimo_por_categoria(cfg)
    log(f"[pedido_minimo] por_categoria_canonica={pedido_min_por_cat} "
        f"(= MIN dos fornecedores ativos de cada categoria; é o PISO por ítem desde 24/08)")

    try:
        _pct_piso = float(get_param(cfg, "scout_piso_pct_meta_diaria", "1.0") or 1.0)
    except Exception:
        _pct_piso = 1.0
    piso_meta_item = _pct_piso * meta_diaria
    log(f"[piso valor] {_pct_piso:.0%} da meta diária (R${meta_diaria:,.0f}) = R${piso_meta_item:,.0f} "
        f"POR ÍTEM (techo por ítem = min(81k, meta semanal))")

    teto_meta_semanal = metas.get("meta_semanal") or 0.0
    if not teto_meta_semanal:
        teto_meta_semanal = (metas.get("meta_mensal") or 0.0) / 4.0
    if not teto_meta_semanal:
        teto_meta_semanal = 81000.0

    price_floor = 0.0
    price_ceiling = min(81000.0, teto_meta_semanal)

    escopo_geo = (get_param(cfg, "operador_regiao_foco", "RS,SC,PR") or "RS,SC,PR").upper()

    cats_sel_form: list[str] = []
    try:
        _raw_cs = get_param(cfg, "scout_categorias_selecionadas", "") or ""
        if _raw_cs.strip():
            _pcs = json.loads(_raw_cs)
            if isinstance(_pcs, list):
                cats_sel_form = [str(c).strip() for c in _pcs if str(c).strip()]
    except Exception:
        cats_sel_form = []
    cats_sel_canon = form_para_canonicas(cats_sel_form)
    config_por_categoria_ativa = bool(cats_sel_form)
    estados_por_cat_canon: dict[str, set[str]] = {}
    keywords_por_cat_canon: dict[str, list[str]] = {}
    if config_por_categoria_ativa:
        try:
            _mep = json.loads(get_param(cfg, "scout_estados_por_categoria", "") or "{}")
            if isinstance(_mep, dict):
                for _cf, _ufs in _mep.items():
                    if not isinstance(_ufs, list) or not _ufs:
                        continue
                    _s = {str(u).strip().upper() for u in _ufs if str(u).strip()}
                    for _cn in form_para_canonicas([_cf]):
                        estados_por_cat_canon[_cn] = estados_por_cat_canon.get(_cn, set()) | _s
        except Exception:
            estados_por_cat_canon = {}
        try:
            _mkw = json.loads(get_param(cfg, "scout_keywords_por_categoria", "") or "{}")
            if isinstance(_mkw, dict):
                for _cf, _kws in _mkw.items():
                    if not isinstance(_kws, list):
                        continue
                    _kl = [str(k).strip().lower() for k in _kws if str(k).strip()]
                    if not _kl:
                        continue
                    for _cn in form_para_canonicas([_cf]):
                        keywords_por_cat_canon.setdefault(_cn, [])
                        keywords_por_cat_canon[_cn] += _kl
        except Exception:
            keywords_por_cat_canon = {}

        try:
            _n_extra = registrar_vocabulario_extra({
                _kw: _cn for _cn, _kws in keywords_por_cat_canon.items()
                if _cn in cats_sel_canon for _kw in _kws
            })
            if _n_extra:
                log(f"[config-categoria] {_n_extra} keywords de Operador registradas no clasificador")
            _orfas = {_cn: len(_kws) for _cn, _kws in keywords_por_cat_canon.items()
                      if _cn not in cats_sel_canon}
            if _orfas:
                log(f"[config-categoria] keywords IGNORADAS (categoria não selecionada): {_orfas}")
        except Exception:
            pass
        _uf_union: set[str] = set()
        for _cn in cats_sel_canon:
            _uf_union |= estados_por_cat_canon.get(_cn, set())
        if not _uf_union:

            log("[config-categoria] ⚠️ categorias selecionadas SEM estados configurados → scout não "
                "busca nada este run. Configure estados por categoria em /configuracoes/scout.")
            if not clientes:
                return 0
            propria_pausada = propria_pausada or "config-categoria sem estados"
            escopo_geo = ""
        else:

            escopo_geo = ",".join(sorted(_uf_union, key=lambda u: (u != _uf_sede, u)))
            log(f"[config-categoria] ATIVA · cats={sorted(cats_sel_canon)} · fetch_scope={escopo_geo}"
                f"{f' (sede {_uf_sede} varre primeiro)' if _uf_sede in _uf_union else ''} · "
                f"keywords_por_cat={ {k: len(v) for k, v in keywords_por_cat_canon.items()} }")

    ufs_propria = set() if propria_pausada else {u.strip().upper() for u in escopo_geo.split(",") if u.strip()}
    ufs_clientes = set()
    for _emp_c in clientes:
        ufs_clientes |= _ufs_do_cliente(_emp_c)
    _extensao_gestor = bool(ufs_clientes - ufs_propria)
    _ufs_fetch = ufs_propria | ufs_clientes
    if not _ufs_fetch:
        log("ABORT silencioso: sem UFs para buscar (própria pausada/sem escopo e sem clientes)"); return 0

    escopo_geo = ",".join(sorted(_ufs_fetch, key=lambda u: (u != _uf_sede, u)))
    if _uf_sede in _ufs_fetch:
        log(f"[escopo] UF da sede ({_uf_sede}) varre PRIMEIRO — ordem: {escopo_geo}")
    if _extensao_gestor:
        log(f"[gestor] escopo estendido p/ clientes: +{','.join(sorted(ufs_clientes - ufs_propria))}")
    if propria_pausada:
        log(f"[própria] matching PAUSADO nesta corrida ({propria_pausada}) — fetch segue p/ clientes")

    log(f"meta_diaria={meta_diaria:,.2f} realizado_dia={real['dia']:,.2f} gap={gap:,.2f} referencia={referencia:,.2f} techo=R${price_ceiling:,.0f} (piso POR categoria, ver pedido_minimo arriba) escopo={escopo_geo} modos={[m[0] for m in modos]}")

    janela_dias = int(get_param(cfg, "scout_janela_dias", "5") or 5)
    di = (hoy - dt.timedelta(days=janela_dias)).strftime("%Y%m%d")
    dfin = hoy.strftime("%Y%m%d")

    try:
        pausa_pag = float(get_param(cfg, "scout_pausa_pagina_seg", "2.0") or 2.0)
    except (TypeError, ValueError):
        pausa_pag = 2.0
    try:
        cooldown_estado = float(get_param(cfg, "scout_cooldown_estado_seg", "12") or 12)
    except (TypeError, ValueError):
        cooldown_estado = 12.0
    crudas = []

    _ids_usuario = _parse_ids_usuario(get_param(cfg, "scout_pncp_id_usuarios", "") or "")
    if _ids_usuario:
        log(f"[pncp] filtro idUsuario ATIVO: {_ids_usuario} — só estes portais são baixados")

    for nombre, cod, modlabel in modos:
        regs = []
        for _idu in (_ids_usuario or [None]):
            regs += fetch_pncp(cod, di, dfin, uf_filtro=escopo_geo,
                               pausa_pag=pausa_pag, cooldown=cooldown_estado,
                               id_usuario=_idu)

        if _ids_usuario and not regs:
            log(f"[pncp] ⚠️ filtro idUsuario={_ids_usuario} devolveu 0 em {nombre} — "
                f"REFAZ sem filtro (fail-open; a otimização nunca cega o scout)")
            regs = fetch_pncp(cod, di, dfin, uf_filtro=escopo_geo,
                              pausa_pag=pausa_pag, cooldown=cooldown_estado)
        for x in regs:
            x["_modalidade"] = modlabel
            x["_fonte"] = "publicacao"
        crudas += regs
        log(f"PNCP/publicacao {nombre} (cod {cod}): {len(regs)} escaneadas")

    proposta_ativo = (get_param(cfg, "scout_endpoint_proposta_ativo", "true") or "true").lower() == "true"
    if proposta_ativo:

        try:
            _horiz_prop = int(get_param(cfg, "scout_proposta_horizonte_dias", "14") or 14)
        except (TypeError, ValueError):
            _horiz_prop = 14
        dfin_prop = (hoy + dt.timedelta(days=max(1, _horiz_prop))).strftime("%Y%m%d")
        crudas_prop = []
        for nombre, cod, modlabel in modos:
            regs_prop = []
            for _idu in (_ids_usuario or [None]):
                regs_prop += fetch_pncp_proposta(cod, dfin_prop, uf_filtro=escopo_geo,
                                                 pausa_pag=pausa_pag, cooldown=cooldown_estado,
                                                 id_usuario=_idu)
            if _ids_usuario and not regs_prop:
                log(f"[pncp/proposta] ⚠️ filtro idUsuario devolveu 0 em {nombre} — REFAZ sem filtro")
                regs_prop = fetch_pncp_proposta(cod, dfin_prop, uf_filtro=escopo_geo,
                                                pausa_pag=pausa_pag, cooldown=cooldown_estado)
            log(f"PNCP/proposta {nombre} (cod {cod}, horizonte {_horiz_prop}d): "
                f"{len(regs_prop)} escaneadas")
            crudas_prop += regs_prop

        for x in crudas_prop:
            mid = int(x.get("modalidadeId") or 0)
            if mid == 8:
                x["_modalidade"] = "DISPENSA_ELETRONICA"
            elif mid == 6:
                x["_modalidade"] = "PREGAO_ELETRONICO"
            else:

                x["_modalidade"] = f"MODALIDADE_{mid}"
            x["_fonte"] = "proposta"
        crudas += crudas_prop
        log(f"PNCP/proposta TOTAL (com data abertura): {len(crudas_prop)} escaneadas")

    _nao_verificados: list[str] = []

    _prio = {}
    try:
        _prio = {p: i for i, p in
                 enumerate(json.loads(get_param(cfg, "scout_nao_verificados", "[]") or "[]")) if p}
    except (ValueError, TypeError):
        _prio = {}
    if _prio:
        log(f"[fila] {len(_prio)} opps ficaram por verificar na corrida anterior — vão à frente")
    _SEM_PRIO = len(_prio) + 1
    crudas.sort(key=lambda x: (_prio.get(str(x.get("numeroControlePNCP") or ""), _SEM_PRIO),
                               0 if x.get("_fonte") == "proposta" else 1))
    seen_map = {}; deduped = []
    for x in crudas:
        pid = x.get("numeroControlePNCP")
        if not pid:
            continue
        if pid not in seen_map:
            seen_map[pid] = x; deduped.append(x)
        else:

            kept = seen_map[pid]
            if not (kept.get("linkSistemaOrigem") or "").strip() and (x.get("linkSistemaOrigem") or "").strip():
                kept["linkSistemaOrigem"] = x["linkSistemaOrigem"]
    if len(deduped) < len(crudas):
        log(f"[dedup hybrid] {len(crudas)} -> {len(deduped)} (removidas {len(crudas)-len(deduped)} duplicadas entre /publicacao + /proposta)")
    crudas = deduped
    if not crudas:
        log("Sin resultados del PNCP. Fin."); return 0

    salvas_clientes = 0
    if clientes:
        try:
            salvas_clientes = _match_gestor_clientes(cfg, clientes, crudas)
        except Exception as e:
            log(f"[gestor] radar clientes falhou: {type(e).__name__} {str(e)[:120]}")
    if propria_pausada:
        log(f"FIN (só clientes): própria pausada ({propria_pausada}) · "
            f"{salvas_clientes} opps de clientes salvas")
        if salvas_clientes > 0:
            wake_agent(cfg, "edital_reader")
        return 0

    ahora = dt.datetime.now(dt.timezone.utc)
    try:
        cnaes_rows = sb_get(cfg, "cnaes_empresa?select=cnae_codigo,cnae_descricao,tipo&ativo=eq.true"
                                 f"&limit=100{filtro_empresa_propria(cfg)}")
    except Exception:
        cnaes_rows = []
    cnaes_empresa = [{"codigo": r["cnae_codigo"], "descricao": r["cnae_descricao"], "tipo": r["tipo"]} for r in cnaes_rows]

    try:
        _kws_run, _cats_run, _orig_run = carregar_keywords_filtradas(cfg)
        keywords_empresa = sorted({k.lower().strip() for k in _kws_run if k})
    except Exception as e:
        log(f"[keywords] erro: {e}")
        keywords_empresa = []
        _orig_run = "erro"
    if not keywords_empresa:
        keywords_modo = "off"
    else:
        keywords_modo = (get_param(cfg, "scout_keywords_modo", "boost") or "boost").lower()
        if keywords_modo not in ("boost", "estrito"):
            keywords_modo = "boost"
    log(f"[keywords] {len(keywords_empresa)} palavras carregadas · modo={keywords_modo} · origem={_orig_run}")

    gate_cat_ativo = (get_param(cfg, "scout_gate_categoria_ativo", "true") or "true").lower() == "true"
    forn_cats_canon = set()
    if gate_cat_ativo:
        try:
            _mc = sb_get(cfg, "marcas_lideres?decisao_operador=eq.aceito&status_canal=eq.aprovado_ativo&select=categorias") or []
            for _m in _mc:
                forn_cats_canon |= form_para_canonicas(_m.get("categorias"))
        except Exception as _eg:
            log(f"[gate-categoria] erro carregando categorias fornecedores: {type(_eg).__name__}")
            forn_cats_canon = set()
        log(f"[gate-categoria] {'ATIVO' if forn_cats_canon else 'sem fornecedores ativos → INERTE (pass-through)'} · cats={sorted(forn_cats_canon)}")

    filtro_catalogo_ativo = (get_param(cfg, "scout_filtro_catalogo_ativo", "true") or "true").lower() == "true"
    modo_exploracao_ativo = (get_param(cfg, "scout_modo_exploracao_ativo", "false") or "false").lower() == "true"

    filtro_item_catalogo = (get_param(cfg, "scout_filtro_item_catalogo_ativo", "true") or "true").lower() == "true"

    _resgate_lote_on = (get_param(cfg, "scout_resgate_lote_candidato_ativo", "true")
                        or "true").lower() == "true"

    _aceita_lote_on = (get_param(cfg, "scout_aceita_lote_declarado", "true")
                       or "true").lower() == "true"
    catalogo = []
    try:
        catalogo = sb_get(cfg,
            "produtos_catalogo?ativo=eq.true"
            "&select=id,nome,keywords,fornecedor_id,preco_referencia_unitario"
        ) or []
    except Exception as _e_cat:
        log(f"[catalogo] erro carregando produtos_catalogo (filtro DESATIVADO): {type(_e_cat).__name__}")
        catalogo = []
        filtro_catalogo_ativo = False
    if filtro_catalogo_ativo and not catalogo:
        log("[catalogo] WARN: filtro ativo mas catálogo VAZIO — fail-open (skip filtro, log estatística)")
        filtro_catalogo_ativo = False
        catalogo = []
    if filtro_catalogo_ativo:
        log(f"[catalogo] {len(catalogo)} produtos ativos no catálogo · "
            f"modo_exploracao={'on' if modo_exploracao_ativo else 'off'}")
    elif catalogo:
        log(f"[catalogo] {len(catalogo)} produtos disponíveis mas filtro DESATIVADO "
            f"(scout_filtro_catalogo_ativo=false)")

    catalogo_norm = []
    for p in catalogo:
        kws = [(k or "").lower().strip() for k in (p.get("keywords") or []) if k]
        if kws:
            catalogo_norm.append({
                "id": p.get("id"),
                "fornecedor_id": p.get("fornecedor_id"),
                "preco_referencia": p.get("preco_referencia_unitario"),
                "kws": kws,
            })

    def _match_catalogo(objeto_lower: str) -> dict | None:
        for p in catalogo_norm:
            for kw in p["kws"]:
                if kw and kw in objeto_lower:
                    return p
        return None

    existentes = set()
    try:
        _off = 0
        while True:
            _lote = sb_get(cfg, "oportunidades?select=pncp_id,status"
                                "&status=not.in.(cancelada_meta)"
                                f"&order=id.asc&limit=1000&offset={_off}") or []
            existentes |= {o["pncp_id"] for o in _lote}
            if len(_lote) < 1000:
                break
            _off += 1000
    except Exception as e:
        log(f"[dedup] falha a carregar existentes: {type(e).__name__} — set vazio (fail-open)")
        existentes = set()

    rs_ids_existentes = set()
    try:
        for _o in sb_get(cfg, "oportunidades?select=pncp_id,link_sistema_origem"
                              "&pncp_id=like.RS*&limit=2000") or []:
            _lk = str(_o.get("link_sistema_origem") or "")
            _m = re.search(r"/editais/\d+_\d+/(\d+)\b", _lk)
            if _m:
                rs_ids_existentes.add((_dom_simples(_lk), _m.group(1)))
    except Exception:
        rs_ids_existentes = set()

    try:
        descartadas_cache = set()
        _off = 0
        while True:
            _lote = sb_get(cfg, "oportunidades_descartadas_cache?select=pncp_id"
                                f"&order=pncp_id.asc&limit=1000&offset={_off}") or []
            descartadas_cache |= {o["pncp_id"] for o in _lote if o.get("pncp_id")}
            if len(_lote) < 1000:
                break
            _off += 1000
        existentes |= descartadas_cache
        log(f"[dedup] {len(descartadas_cache)} opps em cache de descartadas — não serão reprocessadas")
    except Exception as e:
        log(f"[dedup] cache descartadas não disponível: {type(e).__name__}")

    cnaes_codigos = [c.get("codigo") for c in cnaes_empresa if c.get("codigo")]

    stats = {"total": len(crudas), "prazo": 0, "mei": 0, "dup": 0, "acima_teto": 0, "lote": 0, "orgao_malo": 0, "cnae_servico": 0, "pasan": 0, "srp": 0, "ratificacao": 0, "abaixo_minimo": 0, "nao_me_epp": 0, "fora_catalogo": 0, "exploracao_fila": 0, "match_catalogo": 0, "sem_item_catalogo": 0, "itens_fora_catalogo_removidos": 0}

    apenas_me_epp = (get_param(cfg, "scout_apenas_me_epp", "false") or "false").lower() == "true"
    if apenas_me_epp:
        log("[ME/EPP] filtro ATIVO — SÓ NO COMPRASGOV (Operador 07/08). Passam exclusividade "
            "(art. 48 I) e cota reservada (art. 48 III); descarta 'sem benefício' e "
            "subcontratação. Os outros portais (Compras RS, portais_config) NÃO são filtrados: "
            "não publicam `tipoBeneficioNome`. As que o PNCP não informa também passam.")

    max_fetch_itens = int(float(get_param(cfg, "scout_max_fetch_itens", "120") or 120))

    max_fetch_recup = int(float(get_param(cfg, "scout_max_fetch_itens_recuperacao", "150") or 150))
    fetch_itens_count = [0]
    fetch_recup_count = [0]
    waf_streak = [0]
    def _fetch_itens_safe(reg, recuperacao=False):
        _cnt, _max = ((fetch_recup_count, max_fetch_recup) if recuperacao
                      else (fetch_itens_count, max_fetch_itens))
        if _cnt[0] >= _max:
            return None, reg.get("criterioJulgamentoNome"), [], [], []
        if waf_streak[0] >= 3:
            return None, reg.get("criterioJulgamentoNome"), [], [], []
        _cnt[0] += 1
        try:
            r = fetch_itens(reg)

            if r[0] is None and not r[2]:
                waf_streak[0] += 1
            else:
                waf_streak[0] = 0
            return r
        except Exception:
            waf_streak[0] += 1
            return None, reg.get("criterioJulgamentoNome"), [], [], []

    PATTERNS_RATIFICACAO = (
        "fornecedor exclusivo", "fornecedor específico",
        "fornecedor unico", "fornecedor único",
        "autorizado pelo fabricante", "autorizada pelo fabricante",
        "representante autorizado", "representante exclusivo",
        "única empresa", "unica empresa",
        "exclusivo do fabricante", "exclusiva do fabricante",
        "exclusivo distribuidor", "distribuidor exclusivo",
        "continuação do contrato", "continuacao do contrato",
        "aditivo contratual", "termo aditivo",
        "inviabilidade de competição", "inviabilidade de competicao",
        "art. 75, v", "art. 75 v", "art 75 v",
        "art. 74", "art 74",
        "inexigibilidade",
    )

    from comprasgov_url_builder import dominio_de_url as _dom_de_url
    _portais_extra = []
    try:
        _pc = sb_get(cfg, "portais_config?select=codigo,nome,url_base,ativo") or []
        _portais_ativos = {(r.get("codigo") or "").upper() for r in _pc if r.get("ativo")}
        _pc_origem = "portais_config"
        for r in _pc:
            cod = (r.get("codigo") or "").upper()
            if not r.get("ativo") or cod in ("COMPRAS_GOV", "FAMILIA_RS"):
                continue

            _nome_raw = (r.get("nome") or "").strip().lower()
            _subs = {s for s in (_nome_raw, _nome_raw.split("(")[0].strip()) if len(s) >= 4}
            _doms = {d for d in [(_dom_de_url(r.get("url_base")) or "").lower()] if d}
            if _subs or _doms:
                _portais_extra.append((cod, _subs, _doms))
    except Exception as e:

        _portais_ativos = {"COMPRAS_GOV", "FAMILIA_RS"}
        _pc_origem = f"fail-open({type(e).__name__})"
    _usuarios_permitidos = {"compras.gov.br"} if "COMPRAS_GOV" in _portais_ativos else set()
    _familia_rs = set()
    if "FAMILIA_RS" in _portais_ativos:
        _familia_rs = {d.strip().lower() for d in (get_param(
            cfg, "scout_portais_familia_rs",
            "pregaobanrisul.com.br,compras.rs.gov.br,compras.procergs.rs.gov.br,pregaoonlinebanrisul.com.br"
        ) or "").split(",") if d.strip()}
    def _portal_aceito(usuario, link_dom):
        return _portal_casa(usuario, link_dom, _usuarios_permitidos, _familia_rs, _portais_extra)

    log(f"[portais] controle={_pc_origem} ativos={sorted(_portais_ativos)} "
        f"-> usuarios={sorted(_usuarios_permitidos)} familia_rs={len(_familia_rs)} dominios "
        f"extra={[c for c, _, _ in _portais_extra]}")
    if not _usuarios_permitidos and not _familia_rs and not _portais_extra:
        log("[portais] NENHUM portal ativo em /portais — scout nao traz nada. Ative em /portais.")

    _cats_item_cobertas = (cats_sel_canon if config_por_categoria_ativa
                           else (forn_cats_canon if gate_cat_ativo else set()))

    _kw_confirma_edital = (get_param(cfg, "scout_kw_confirma_no_edital", "true")
                           or "true").lower() == "true"
    log(f"[gate-item] filtro por-ítem {'ATIVO' if (filtro_item_catalogo and _cats_item_cobertas) else 'INERTE'}"
        f" · referência={'seleção de Operador' if config_por_categoria_ativa else 'categorias dos fornecedores'}"
        f" · cats={sorted(_cats_item_cobertas)}")

    candidatas = []
    _portais_perdidos = {}
    for x in crudas:
        pncp_id = x.get("numeroControlePNCP")
        val = x.get("valorTotalEstimado") or 0
        prazo = pncp_dt_utc(x.get("dataEncerramentoProposta"))

        if _extensao_gestor and ((x.get("unidadeOrgao") or {}).get("ufSigla") or "").upper() not in ufs_propria:
            stats["fora_uf_propria"] = stats.get("fora_uf_propria", 0) + 1
            continue

        if pncp_id in existentes:
            stats["dup"] += 1; continue

        if rs_ids_existentes:
            _lk_rs = str(x.get("linkSistemaOrigem") or "")
            _m_rs = re.search(r"/editais/\d+_\d+/(\d+)\b", _lk_rs)

            if _m_rs and (_dom_simples(_lk_rs), _m_rs.group(1)) in rs_ids_existentes:
                stats["dup_rs_direto"] = stats.get("dup_rs_direto", 0) + 1; continue

        usuario = (x.get("usuarioNome") or "").strip().lower()
        _link_dom = (_dom_de_url(x.get("linkSistemaOrigem")) or "")
        if not _portal_aceito(usuario, _link_dom):
            stats.setdefault("nao_comprasgov", 0); stats["nao_comprasgov"] += 1

            _portais_perdidos[usuario or "(sem usuarioNome)"] = \
                _portais_perdidos.get(usuario or "(sem usuarioNome)", 0) + 1
            continue
        x["_prazo_apertado"] = False
        if prazo:
            try:
                pdt = dt.datetime.fromisoformat(str(prazo).replace("Z", "+00:00"))
                if pdt.tzinfo is None:
                    pdt = pdt.replace(tzinfo=dt.timezone.utc)
                if pdt < ahora:
                    stats.setdefault("prazo_vencido", 0)
                    stats["prazo_vencido"] += 1
                    continue
                if pdt < ahora + dt.timedelta(hours=4) and (x.get("modoDisputaId") or 0) != 5:
                    x["_prazo_apertado"] = True
            except Exception:
                pass

        objeto_full = (x.get("objetoCompra") or "").lower()
        objeto_x = (x.get("objetoCompra") or "").replace("\n", " ").replace("\r", " ")

        if objeto_eh_srp(objeto_full):
            stats.setdefault("srp", 0); stats["srp"] += 1; continue

        if any(p in objeto_full for p in PATTERNS_RATIFICACAO):
            stats.setdefault("ratificacao", 0); stats["ratificacao"] += 1; continue

        cnae_tem_match_especifico = False
        if objeto_x and cnaes_codigos:
            try:
                cnae_res = verificar_compatibilidade_cnae(objeto_x, cnaes_codigos)
                if not cnae_res.get("compativel"):
                    stats["cnae_servico"] += 1

                    _log_sem_categoria(x, objeto_x, motivo="cnae_incompativel",
                                       cats=[str(cnae_res.get("motivo") or "")[:120]])
                    continue
                cnae_tem_match_especifico = bool(cnae_res.get("cnaes_match"))
            except Exception:
                pass

        keywords_hit: list[str] = []
        keywords_hit_em_item = False

        x["_itens_raw_cache"] = None
        x["_num_itens_cache"] = None
        x["_criterio_cache"] = None
        x["_descs_cache"] = None
        x["_tipos_beneficio_cache"] = None

        _opp_cats = objeto_para_categorias(x.get("objetoCompra") or objeto_x or "")
        x["_opp_cats"] = _opp_cats
        if config_por_categoria_ativa:

            _uf_opp = ((x.get("unidadeOrgao") or {}).get("ufSigla") or "").upper()
            _matched_sel = _opp_cats & cats_sel_canon
            _pass_direto_cnae = False

            x["_cat_objeto"] = sorted(_opp_cats)
            x["_cat_pass"] = "objeto_casa" if _matched_sel else None
            if not _matched_sel:

                _so_objeto = bool(_opp_cats)
                try:
                    _n, _c, _descs, _tb, _raw = _fetch_itens_safe(x, recuperacao=_so_objeto)
                    x["_itens_raw_cache"] = _raw; x["_num_itens_cache"] = _n
                    x["_criterio_cache"] = _c; x["_descs_cache"] = _descs
                    x["_tipos_beneficio_cache"] = _tb
                    _cats_itens: set = set()
                    for _d in (_descs or []):
                        _cats_itens |= objeto_para_categorias(_d or "")
                    if _cats_itens:
                        _opp_cats = _cats_itens
                        x["_opp_cats"] = _opp_cats
                        _matched_sel = _opp_cats & cats_sel_canon
                        if _matched_sel:
                            stats.setdefault("categoria_via_itens", 0)
                            stats["categoria_via_itens"] += 1
                            x["_cat_pass"] = "via_itens"
                except Exception:
                    pass
                if not _matched_sel:
                    if _so_objeto and not _descs:

                        stats["sem_orcamento_para_verificar"] = \
                            stats.get("sem_orcamento_para_verificar", 0) + 1

                        _nao_verificados.append(str(x.get("numeroControlePNCP") or ""))
                        stats.setdefault("fora_categoria_selecionada", 0)
                        stats["fora_categoria_selecionada"] += 1
                        _log_sem_categoria(x, x.get("objetoCompra") or objeto_x or "",
                                           motivo="fora_categoria_selecionada_sem_verificar",
                                           cats=_opp_cats)
                        continue
                    if _opp_cats:

                        stats.setdefault("fora_categoria_selecionada", 0)
                        stats["fora_categoria_selecionada"] += 1
                        _log_sem_categoria(x, x.get("objetoCompra") or objeto_x or "",
                                           motivo="fora_categoria_selecionada_via_itens",
                                           cats=_opp_cats)
                        continue

                    if cnae_tem_match_especifico and _uf_opp in _uf_union:
                        stats.setdefault("sem_categoria_cnae_pass", 0)
                        stats["sem_categoria_cnae_pass"] += 1
                        _pass_direto_cnae = True
                        x["_cat_pass"] = "cnae"
                    else:

                        stats.setdefault("sem_categoria_reconhecida", 0)
                        stats["sem_categoria_reconhecida"] += 1
                        _log_sem_categoria(x, x.get("objetoCompra") or objeto_x or "")
                        continue
            if not x.get("_cat_pass"):
                x["_cat_pass"] = "gate_passou"
            if not _pass_direto_cnae:
                _obj_low = objeto_full if objeto_full else objeto_x.lower()
                _aceita = False
                for _cat in _matched_sel:
                    _ufs_cat = estados_por_cat_canon.get(_cat)
                    if not _ufs_cat or _uf_opp not in _ufs_cat:
                        continue
                    _kws_cat = keywords_por_cat_canon.get(_cat)
                    if not _kws_cat:
                        _aceita = True; break
                    if any(re.search(rf"\b{re.escape(kw)}s?\b", _obj_low) for kw in _kws_cat):
                        _aceita = True; break

                    try:
                        if x.get("_descs_cache") is None and x.get("_num_itens_cache") is None:
                            _n, _c, _descs, _tb, _raw = _fetch_itens_safe(x)
                            x["_itens_raw_cache"] = _raw; x["_num_itens_cache"] = _n
                            x["_criterio_cache"] = _c; x["_descs_cache"] = _descs
                            x["_tipos_beneficio_cache"] = _tb
                        _descs = x.get("_descs_cache")
                        if not _descs and x.get("_num_itens_cache") is None:

                            stats.setdefault("kw_sem_confirmacao_pass", 0)
                            stats["kw_sem_confirmacao_pass"] += 1
                            _aceita = True; break
                        _dj = " ".join((d or "").lower() for d in (_descs or []))
                        if any(re.search(rf"\b{re.escape(kw)}s?\b", _dj) for kw in _kws_cat):
                            _aceita = True; break
                    except Exception:
                        pass
                if not _aceita:

                    if _kw_confirma_edital:
                        stats["kw_confirma_no_edital"] = stats.get("kw_confirma_no_edital", 0) + 1
                    else:
                        stats.setdefault("fora_config_categoria", 0)
                        stats["fora_config_categoria"] += 1
                        continue
        elif gate_cat_ativo and forn_cats_canon:

            if _opp_cats:
                if not (_opp_cats & forn_cats_canon):
                    stats.setdefault("fora_categoria", 0); stats["fora_categoria"] += 1
                    continue
            elif not cnae_tem_match_especifico:

                stats.setdefault("sem_categoria_nem_cnae", 0); stats["sem_categoria_nem_cnae"] += 1
                continue

        if keywords_empresa and not config_por_categoria_ativa:
            obj_lower = (objeto_full if objeto_full else objeto_x.lower())
            keywords_hit = [
                kw for kw in keywords_empresa
                if re.search(rf"\b{re.escape(kw)}s?\b", obj_lower)
            ]
            if keywords_modo == "estrito" and not keywords_hit:

                try:
                    n_it, crit_it, descs_it, tipos_it, raw_it = _fetch_itens_safe(x)
                    x["_itens_raw_cache"] = raw_it
                    x["_num_itens_cache"] = n_it
                    x["_criterio_cache"] = crit_it
                    x["_descs_cache"] = descs_it
                    x["_tipos_beneficio_cache"] = tipos_it
                except Exception:
                    descs_it = []
                if descs_it:
                    descs_join = " ".join((d or "").lower() for d in descs_it)
                    hits_em_itens = [
                        kw for kw in keywords_empresa
                        if re.search(rf"\b{re.escape(kw)}s?\b", descs_join)
                    ]
                    if hits_em_itens:
                        keywords_hit = hits_em_itens
                        keywords_hit_em_item = True
                        stats.setdefault("match_em_item", 0)
                        stats["match_em_item"] += 1
                if not keywords_hit:
                    stats.setdefault("sem_keyword_match", 0)
                    stats["sem_keyword_match"] += 1
                    continue
        x["_keywords_hit"] = keywords_hit
        x["_keywords_hit_em_item"] = keywords_hit_em_item

        x["_produto_catalogo_id"] = None
        x["_produto_fornecedor_id"] = None
        x["_produto_preco_ref"] = None
        x["_modo_descoberta"] = "catalogo"
        if filtro_catalogo_ativo and catalogo_norm:
            obj_match = objeto_full if objeto_full else objeto_x.lower()
            match = _match_catalogo(obj_match)
            if match:
                x["_produto_catalogo_id"] = match["id"]
                x["_produto_fornecedor_id"] = match["fornecedor_id"]
                x["_produto_preco_ref"] = match["preco_referencia"]
                stats["match_catalogo"] += 1
            else:
                if modo_exploracao_ativo:

                    x["_modo_descoberta"] = "exploracao"
                    stats["exploracao_fila"] += 1
                else:
                    stats["fora_catalogo"] += 1
                    continue

        x["_item_alvo"] = None
        x["_itens_fanout"] = None
        x["_valor_total_edital"] = val

        target_min = piso_categoria(cfg, x.get("_opp_cats") or set(),
                                    fallback=piso_meta_item, mapa=pedido_min_por_cat)
        target_max = price_ceiling

        itens_raw = x.get("_itens_raw_cache")
        num_itens = x.get("_num_itens_cache")
        criterio = x.get("_criterio_cache")
        tipos_beneficio = x.get("_tipos_beneficio_cache") or []
        descs = x.get("_descs_cache") or []
        if itens_raw is None:
            num_itens, criterio, descs, tipos_beneficio, itens_raw = _fetch_itens_safe(x)
        crit_l = (criterio or "").lower()

        is_lote = bool(num_itens and num_itens > 1 and any(k in crit_l for k in ("lote", "grupo", "global")))

        _crit_mudo_flag = bool(num_itens and num_itens > 1 and not crit_l.strip())
        if _crit_mudo_flag:
            stats["criterio_julgamento_mudo"] = stats.get("criterio_julgamento_mudo", 0) + 1
        x["_criterio_mudo"] = _crit_mudo_flag

        if filtro_catalogo_ativo and catalogo_norm and not x.get("_produto_catalogo_id"):
            _txt_itens = " ".join(d.lower() for d in (descs or []) if d)[:8000]
            if _txt_itens:
                _m2 = _match_catalogo(_txt_itens)
                if _m2:
                    x["_produto_catalogo_id"] = _m2["id"]
                    x["_produto_fornecedor_id"] = _m2["fornecedor_id"]
                    x["_produto_preco_ref"] = _m2["preco_referencia"]
                    x["_modo_descoberta"] = "catalogo"
                    stats["match_catalogo"] += 1
                    if stats.get("exploracao_fila"):
                        stats["exploracao_fila"] -= 1

        _rec = (get_param(cfg, "scout_itens_pendentes_recovery_ativo", "true") or "true").lower() == "true"

        if is_lote:
            if not _aceita_lote_on:
                stats["lote"] += 1; continue
            _soma_lote = sum(_item_valor(it) or 0 for it in itens_raw)
            _sigiloso_lote = not any((_item_valor(it) or 0) > 0 for it in itens_raw)
            _cat_lote = categoria_comum_lote([it.get("descricao") for it in (itens_raw or [])])
            if _cat_lote == set():
                stats["lote_categorias_mistas"] = stats.get("lote_categorias_mistas", 0) + 1
                log(f"  [lote] {pncp_id}: ítens de categorias DIFERENTES → não se seleciona "
                    f"(todo-o-nada exige um só fornecedor para o conjunto)")
                continue

            if (filtro_item_catalogo and _cats_item_cobertas and _cat_lote
                    and not (_cat_lote & set(_cats_item_cobertas))):
                stats["lote_fora_categoria"] = stats.get("lote_fora_categoria", 0) + 1
                continue
            if not _sigiloso_lote and not (target_min <= _soma_lote <= target_max):
                stats["lote_fora_banda"] = stats.get("lote_fora_banda", 0) + 1
                log(f"  [lote] {pncp_id}: a SOMA do conjunto R${_soma_lote:,.2f} fora da banda "
                    f"[R${target_min:,.0f}–R${target_max:,.0f}]")
                continue
            x["_eh_lote_declarado"] = True
            itens_aprov = [dict(it, _valor=_item_valor(it)) for it in itens_raw]
            x["_itens_fanout"] = itens_aprov
            x["_valor_total_edital"] = _soma_lote or val
            val = _soma_lote or val
            stats["lote_aceito"] = stats.get("lote_aceito", 0) + 1
            log(f"  [lote] {pncp_id}: {len(itens_aprov)} ítens de "
                f"{sorted(_cat_lote) if _cat_lote else '?'} · soma R${_soma_lote:,.2f} → passa")
        elif num_itens and num_itens > 1 and itens_raw:

            _orcamento_sigiloso = not any((_item_valor(it) or 0) > 0 for it in itens_raw)

            itens_aprov, _fora_banda = [], []
            for _it in itens_raw:
                _v = _item_valor(_it)
                _na_banda = ((_orcamento_sigiloso and _rec)
                             or target_min <= _v <= target_max)
                _kw_ok = (keywords_modo != "estrito"
                          or _item_match_keyword(_it, keywords_empresa))
                if _na_banda and _kw_ok:
                    itens_aprov.append(dict(_it, _valor=_v))
                else:

                    if not _kw_ok:
                        _mot = "item_fora_keywords: nenhuma keyword da empresa casa com o ítem"
                    elif _v and _v < target_min:
                        _mot = (f"abaixo_valor_minimo: R${_v:,.2f} < piso R${target_min:,.2f} "
                                f"(menor pedido mínimo da categoria)")
                    elif _v and _v > target_max:
                        _mot = f"acima_teto: R${_v:,.2f} > teto R${target_max:,.2f}"
                    else:
                        _mot = "sem_valor_publicado: o PNCP não deu valor para julgar a banda"
                    _fora_banda.append(dict(_it, _valor=_v, _descarte_motivo=_mot[:120]))

            if _fora_banda and itens_aprov:
                _v_fora = sum(_item_valor(it) or 0 for it in _fora_banda)
                stats["itens_fora_banda_removidos"] = \
                    stats.get("itens_fora_banda_removidos", 0) + len(_fora_banda)
                log(f"  [banda-item] {pncp_id}: {len(itens_aprov)} de {len(itens_raw)} itens na "
                    f"banda [R${target_min:,.0f}–R${target_max:,.0f}] · {len(_fora_banda)} fora "
                    f"valendo R${_v_fora:,.2f} (piso = menor pedido mínimo dos fornecedores "
                    f"da categoria; sem nenhum, a meta diária de 23/07)")
            if not itens_aprov:

                _soma_itens = sum(_item_valor(it) or 0 for it in itens_raw)
                _crit_mudo = crit_l.strip() in ("", "não se aplica", "nao se aplica", "n/a")
                if (_resgate_lote_on and _crit_mudo and not _orcamento_sigiloso
                        and target_min <= _soma_itens <= target_max):
                    itens_aprov = [dict(it, _valor=_item_valor(it)) for it in itens_raw]
                    stats["lote_candidato_resgatado"] = stats.get("lote_candidato_resgatado", 0) + 1
                    log(f"  [lote-candidato] {pncp_id}: nenhum ítem na banda mas a SOMA "
                        f"R${_soma_itens:,.2f} cabe e o critério do PNCP é mudo → passa para o "
                        f"reader confirmar pelo PDF ({len(itens_raw)} ítens)")
                else:

                    stats["sem_item_na_banda"] = stats.get("sem_item_na_banda", 0) + 1

                    if not _orcamento_sigiloso and target_min <= _soma_itens <= target_max:
                        stats["sem_item_na_banda_mas_soma_cabia"] =                             stats.get("sem_item_na_banda_mas_soma_cabia", 0) + 1
                        log(f"  [banda-soma] {pncp_id}: nenhum ítem na banda, mas a SOMA "
                            f"R${_soma_itens:,.2f} cabe em [R${target_min:,.0f}-"
                            f"R${target_max:,.0f}] · critério='{crit_l[:28]}' "
                            f"({len(itens_raw)} ítens)")
                    continue

            if (filtro_item_catalogo and _cats_item_cobertas
                    and not (_orcamento_sigiloso and _rec)):
                _itens_cat = [it for it in itens_aprov
                              if _item_categoria_coberta(it.get("descricao"), _cats_item_cobertas, _IDX_OFERTA[0])]
                _removidos = len(itens_aprov) - len(_itens_cat)
                if not _itens_cat:
                    stats["sem_item_catalogo"] = stats.get("sem_item_catalogo", 0) + 1
                    continue
                if _removidos:
                    stats["itens_fora_catalogo_removidos"] = \
                        stats.get("itens_fora_catalogo_removidos", 0) + _removidos
                itens_aprov = _itens_cat
            if _orcamento_sigiloso and _rec:
                x["_itens_pendentes"] = True
                stats["orcamento_sigiloso_recovery"] = stats.get("orcamento_sigiloso_recovery", 0) + 1
            x["_itens_fanout"] = itens_aprov

            x["_itens_fora_banda"] = _fora_banda
            x["_valor_total_edital"] = sum(_item_valor(it) for it in itens_raw) or val
            val = sum(i["_valor"] for i in itens_aprov)
            stats["multi_item_fanout"] = stats.get("multi_item_fanout", 0) + 1
        else:

            if filtro_item_catalogo and _cats_item_cobertas and itens_raw:
                _descs_1 = [it.get("descricao") for it in itens_raw
                            if isinstance(it, dict) and (it.get("descricao") or "").strip()]

                if _descs_1 and not any(_item_categoria_coberta(d, _cats_item_cobertas, _IDX_OFERTA[0])
                                        for d in _descs_1):
                    stats["item_unico_fora_categoria"] = \
                        stats.get("item_unico_fora_categoria", 0) + 1
                    continue
            _dec = _decisao_valor_sem_fanout(num_itens, itens_raw, val, target_min, target_max, _rec)
            if _dec == "recovery":

                x["_itens_pendentes"] = True
                stats["itens_pendentes_recovery"] = stats.get("itens_pendentes_recovery", 0) + 1
            elif _dec == "mei":
                stats["mei"] += 1; continue
            elif _dec == "abaixo_minimo":
                stats.setdefault("abaixo_minimo", 0); stats["abaixo_minimo"] += 1; continue
            elif _dec == "acima_teto":
                stats["acima_teto"] += 1; continue

        me_epp_cat = _classifica_me_epp(tipos_beneficio)
        if apenas_me_epp:
            if not _eh_comprasgov(usuario):
                stats["me_epp_fora_comprasgov"] = stats.get("me_epp_fora_comprasgov", 0) + 1
            elif me_epp_cat in ("subcontratacao", "sem_beneficio"):
                stats["nao_me_epp"] += 1
                continue
            elif me_epp_cat == "desconhecido":
                stats["me_epp_desconhecido_passa"] = stats.get("me_epp_desconhecido_passa", 0) + 1

        org = x.get("orgaoEntidade") or {}
        cnpj_org = org.get("cnpj")

        if cnpj_org and orgaos_blacklist_cnpj and \
                "".join(c for c in str(cnpj_org) if c.isdigit()) in orgaos_blacklist_cnpj:
            stats.setdefault("orgao_blacklist_ceo", 0)
            stats["orgao_blacklist_ceo"] += 1
            continue
        status_sugerido = "detectada"
        orgao_categoria = None
        orgao_id = None
        if cnpj_org:
            try:
                orows = sb_get(cfg, f"orgaos?cnpj=eq.{cnpj_org}&select=id,uf,municipio,categoria_dispensa,categoria_pregao,paga_em_dias_avg&limit=1")
            except Exception:
                orows = []
            if orows:
                orgao_id = orows[0]["id"]
                cat = orows[0].get("categoria_dispensa") if x["_modalidade"] == "DISPENSA_ELETRONICA" else orows[0].get("categoria_pregao")
                orgao_categoria = cat
                if cat == "malo":
                    stats["orgao_malo"] += 1; continue

                u_pncp = x.get("unidadeOrgao") or {}
                fix = {}
                if u_pncp.get("ufSigla") and u_pncp["ufSigla"] != orows[0].get("uf"):
                    fix["uf"] = u_pncp["ufSigla"]
                if u_pncp.get("municipioNome") and u_pncp["municipioNome"] != orows[0].get("municipio"):
                    fix["municipio"] = u_pncp["municipioNome"]
                if fix:
                    try:
                        sb_patch(cfg, f"orgaos?id=eq.{orgao_id}", fix)
                    except Exception:
                        pass
            else:

                try:
                    ins = sb_post(cfg, "orgaos", [{
                        "cnpj": cnpj_org, "nome": org.get("razaoSocial") or cnpj_org,
                        "uf": (x.get("unidadeOrgao") or {}).get("ufSigla") or "RS",
                        "municipio": (x.get("unidadeOrgao") or {}).get("municipioNome"),
                    }], prefer="resolution=ignore-duplicates,return=representation")
                    orgao_id = ins[0]["id"] if ins else None
                except Exception:
                    pass
                orgao_categoria = "pendente"
        stats["pasan"] += 1

        data_abertura = pncp_dt_utc(x.get("dataAberturaProposta"))
        abertura_prox = None
        if data_abertura:
            try:
                dt_ab = dt.datetime.fromisoformat(data_abertura)
                ahora_utc = dt.datetime.now(dt.timezone.utc)
                delta = (dt_ab - ahora_utc).total_seconds()
                if 0 <= delta <= 24 * 3600:
                    abertura_prox = "24h"
                elif 24 * 3600 < delta <= 48 * 3600:
                    abertura_prox = "48h"
            except Exception:
                pass
        candidatas.append({
            "pncp_id": pncp_id,
            "objeto": (x.get("objetoCompra") or "").replace("\n", " ").replace("\r", " "),
            "orgao": org.get("razaoSocial") or cnpj_org,
            "orgao_cnpj": cnpj_org,
            "orgao_id": orgao_id,
            "municipio_orgao": (x.get("unidadeOrgao") or {}).get("municipioNome"),
            "uf_orgao": (x.get("unidadeOrgao") or {}).get("ufSigla"),

            "valor_referencia_gov": _preco_ou_none(val),
            "prazo": prazo,
            "data_abertura_proposta": data_abertura,
            "abertura_proxima": abertura_prox,
            "modalidade": x["_modalidade"],
            "modo_disputa_id": x.get("modoDisputaId"),
            "modo_disputa_label": modo_disputa_label(x.get("modoDisputaId")),
            "modo_disputa": modo_disputa_slug(x.get("modoDisputaId")) or "desconhecido",
            "url": f"https://pncp.gov.br/app/editais/{pncp_id}" if pncp_id else x.get("linkSistemaOrigem"),

            "link_sistema_origem": x.get("linkSistemaOrigem"),
            "unidade_codigo": (x.get("unidadeOrgao") or {}).get("codigoUnidade"),
            "unidade_nome": (x.get("unidadeOrgao") or {}).get("nomeUnidade"),
            "num_itens": num_itens,
            "criterio_julgamento": criterio,

            "eh_lote_unico": True if x.get("_eh_lote_declarado") else None,
            "lote_decisao_motivo": (
                "lote_declarado_pncp: todo-o-nada — cotar TODOS os ítens; o preço é o do conjunto"
                if x.get("_eh_lote_declarado") else
                ("criterio_julgamento_ausente_no_pncp: confirmar no edital "
                 "se é lote único antes de disputar" if x.get("_criterio_mudo") else None)),
            "itens_descricoes": descs,
            "itens_raw": itens_raw,
            "tipos_beneficio": tipos_beneficio,

            "me_epp_categoria": me_epp_cat,
            "informacao_complementar": (x.get("informacaoComplementar") or "")[:600],
            "amparo_legal": ((x.get("amparoLegal") or {}).get("nome") or (x.get("amparoLegal") or {}).get("descricao") or "")[:200],
            "orgao_categoria": orgao_categoria,
            "status_sugerido": status_sugerido,
            "keywords_hit": x.get("_keywords_hit") or [],

            "_produto_catalogo_id": x.get("_produto_catalogo_id"),
            "_produto_fornecedor_id": x.get("_produto_fornecedor_id"),
            "_produto_preco_ref": x.get("_produto_preco_ref"),
            "_modo_descoberta": x.get("_modo_descoberta") or "catalogo",
            "prazo_apertado": bool(x.get("_prazo_apertado")),
            "item_alvo": x.get("_item_alvo"),
            "itens_fanout": x.get("_itens_fanout"),
            "itens_fora_banda": x.get("_itens_fora_banda"),
            "valor_total_edital": x.get("_valor_total_edital"),
            "multi_item_fanout": bool(x.get("_itens_fanout")),
            "itens_pendentes": bool(x.get("_itens_pendentes")),

            "relanzada_deserta": None,
            "sem_concorrencia": None,
            "recorrente": None,
            "fornecedor_disponible": None,
        })
    log(f"Filtros: dup={stats['dup']} naoCompragov={stats.get('nao_comprasgov',0)} prazoVencido={stats.get('prazo_vencido',0)} prazo<4h={stats['prazo']} fueraMEI={stats['mei']} abaixo_min={stats.get('abaixo_minimo',0)} acimaTeto={stats.get('acima_teto',0)} srp={stats.get('srp',0)} ratificacao={stats.get('ratificacao',0)} lote={stats['lote']} loteAceito={stats.get('lote_aceito',0)} loteMistas={stats.get('lote_categorias_mistas',0)} loteForaBanda={stats.get('lote_fora_banda',0)} loteForaCat={stats.get('lote_fora_categoria',0)} cnaeServicio={stats['cnae_servico']} naoMeEpp={stats.get('nao_me_epp',0)} orgaoMalo={stats['orgao_malo']} semKeyword={stats.get('sem_keyword_match',0)} foraCatalogo={stats.get('fora_catalogo',0)} exploracao={stats.get('exploracao_fila',0)} matchCatalogo={stats.get('match_catalogo',0)} multiItemFanout={stats.get('multi_item_fanout',0)} semItemNaBanda={stats.get('sem_item_na_banda',0)} -> pasan a DeepSeek={stats['pasan']}")
    log(f"[fetch_itens] usados {fetch_itens_count[0]}/{max_fetch_itens} (WAF streak final={waf_streak[0]})")
    log(f"[fetch_itens/recuperação] usados {fetch_recup_count[0]}/{max_fetch_recup}"
        f" · {stats.get('sem_orcamento_para_verificar', 0)} opps descartadas SEM se poder verificar"
        f" os ítens (é a fatia que ainda se pode estar a perder — subir o param se for grande)")

    if _portais_perdidos:
        _top = sorted(_portais_perdidos.items(), key=lambda kv: -kv[1])[:10]
        _tot_perd = sum(_portais_perdidos.values())
        log(f"[portais] {_tot_perd} opps descartadas por portal NÃO habilitado. "
            f"Top ofensores (cadastrar-se neles desbloqueia esse volume):")
        for _nome, _n in _top:
            log(f"    {_n:5d}  {_nome[:60]}")
    if stats.get('multi_item_fanout', 0) > 0:
        log(f"[fan-out] {stats['multi_item_fanout']} opps multi-item passaram por itens aproveitáveis (techo por-item)")
    if stats.get('sem_item_catalogo', 0) or stats.get('itens_fora_catalogo_removidos', 0):
        log(f"[filtro-item-catálogo] {stats.get('itens_fora_catalogo_removidos', 0)} itens out-of-category "
            f"removidos do fan-out · {stats.get('sem_item_catalogo', 0)} opps descartadas (nenhum item do catálogo)")
    if not candidatas:
        log("Ninguna candidata propia pasó los filtros. Fin.")
        if salvas_clientes > 0:
            wake_agent(cfg, "edital_reader")
        return 0

    portais_index = carregar_portais_index(cfg, sb_get)
    apenas_portais_ativos = (get_param(cfg, "scout_apenas_portais_ativos", "true") or "true").lower() == "true"
    log(f"[portais] carregados {len(portais_index)} portais conhecidos · apenas_ativos={apenas_portais_ativos}")

    candidatas_com_portal = []
    stats_portal = {"resolvido": 0, "sem_portal": 0, "descartadas_sem_portal": 0,
                    "origem_linkSistemaOrigem": 0, "origem_comprasgov_construido": 0,
                    "origem_linkProcessoEletronico": 0, "tempo_esgotado_pendente": 0}

    _detalhe_streak = 0
    _detalhe_off_umbral = int(float(get_param(cfg, "scout_detalhe_falhas_streak", "5") or 5))
    _portais_deadline = False
    for c in candidatas:
        if not _portais_deadline and _tempo_esgotado():
            _portais_deadline = True
            log("[portais] ⏱️ tempo esgotado — candidatas restantes passam com link pendente "
                "(resolvido depois pelo analyzer). Melhor salvar com link pendente que perder tudo.")
        if _portais_deadline:
            c.setdefault("link_cadastro_status", "pendente_resolucao")
            stats_portal["tempo_esgotado_pendente"] += 1
            candidatas_com_portal.append(c)
            continue
        pid = c["pncp_id"]

        try:
            cnpj_part, _, rest = pid.partition("-")
            _, _, rest2 = rest.partition("-")
            seq_part, _, ano_part = rest2.partition("/")
            seq_int = int(seq_part)
            ano_int = int(ano_part)
        except Exception:
            log(f"  [portais] pncp_id malformado: {pid}")
            stats_portal["sem_portal"] += 1
            if apenas_portais_ativos:
                stats_portal["descartadas_sem_portal"] += 1
                continue
            candidatas_com_portal.append(c)
            continue

        if _detalhe_streak >= _detalhe_off_umbral:
            detalhe = None
        else:
            detalhe = fetch_detalhe_pncp(cnpj_part, ano_int, seq_int, timeout=12, retries=1)
            if detalhe:
                _detalhe_streak = 0
            else:
                _detalhe_streak += 1
        if not detalhe:

            if c.get("link_sistema_origem"):
                _sint = {"linkSistemaOrigem": c.get("link_sistema_origem"),
                         "modalidadeId": 8 if c.get("modalidade") == "DISPENSA_ELETRONICA" else 6,
                         "anoCompra": ano_int,
                         "unidadeOrgao": {"codigoUnidade": c.get("unidade_codigo")}}
                _r = resolver_link_cadastro(_sint, portais_index)
                if _r.get("status") == "resolvido":
                    c["link_cadastro_resolvido"] = _r["url"]
                    c["link_cadastro_origem"]    = _r["origem"]
                    c["link_cadastro_status"]    = _r["status"]
                    c["link_cadastro_confianca"] = _r["confianca"]
                    c["portal_dominio"]          = _r["portal_dominio"]
                    stats_portal["resolvido"] += 1
                    _k = f"origem_{_r['origem']}_sem_detalhe"
                    stats_portal[_k] = stats_portal.get(_k, 0) + 1
                    candidatas_com_portal.append(c)
                    log(f"  [portais] {pid}: detalhe falhou mas a LISTA já trazia o link do "
                        f"órgão -> {str(_r['url'])[:80]}")
                    continue
            log(f"  [portais] {pid}: fetch detalhe falhou — tentando fallback builder")
            try:
                from comprasgov_url_builder import construir_url_comprasgov
                uasg = c.get("unidade_codigo")
                modalidade_pncp_id = 8 if c.get("modalidade") == "DISPENSA_ELETRONICA" else 6

                fallback_url = construir_url_comprasgov(uasg, modalidade_pncp_id, seq_int, ano_int)
                if fallback_url:
                    c["link_cadastro_resolvido"] = fallback_url
                    c["link_cadastro_origem"]    = "comprasgov_construido_fallback"
                    c["link_cadastro_status"]    = "resolvido"
                    c["link_cadastro_confianca"] = 0.5
                    c["portal_dominio"]          = "compras.gov.br"
                    stats_portal["resolvido"] += 1
                    stats_portal["origem_comprasgov_construido_fallback"] = stats_portal.get("origem_comprasgov_construido_fallback", 0) + 1
                    candidatas_com_portal.append(c)
                    log(f"  [portais] {pid}: fallback builder OK -> {fallback_url[:80]}")
                    continue
            except Exception as e:
                log(f"  [portais] {pid}: fallback builder erro: {e}")
            stats_portal["sem_portal"] += 1
            if apenas_portais_ativos:
                stats_portal["descartadas_sem_portal"] += 1
                continue
            candidatas_com_portal.append(c)
            continue

        resolucao = resolver_link_cadastro(detalhe, portais_index)

        c["link_cadastro_resolvido"] = resolucao["url"]
        c["link_cadastro_origem"]    = resolucao["origem"]
        c["link_cadastro_status"]    = resolucao["status"]
        c["link_cadastro_confianca"] = resolucao["confianca"]
        c["portal_dominio"]          = resolucao["portal_dominio"]
        c["link_processo_eletronico"] = detalhe.get("linkProcessoEletronico")
        c["numero_compra"]           = detalhe.get("numeroCompra")

        if detalhe.get("linkSistemaOrigem") and not c.get("link_sistema_origem"):
            c["link_sistema_origem"] = detalhe["linkSistemaOrigem"]

        if resolucao["status"] == "resolvido":
            stats_portal["resolvido"] += 1
            origem_key = f"origem_{resolucao['origem']}"
            stats_portal[origem_key] = stats_portal.get(origem_key, 0) + 1
            candidatas_com_portal.append(c)
        else:
            stats_portal["sem_portal"] += 1
            if apenas_portais_ativos:
                stats_portal["descartadas_sem_portal"] += 1
                continue
            candidatas_com_portal.append(c)

    log(f"[portais] {stats_portal['resolvido']} resolvido | {stats_portal['sem_portal']} sem_portal | descartadas={stats_portal['descartadas_sem_portal']} | pendente_por_tempo={stats_portal['tempo_esgotado_pendente']}")
    log(f"[portais] origens: lSO={stats_portal.get('origem_pncp_linkSistemaOrigem',0)} CG-construido={stats_portal.get('origem_comprasgov_construido',0)} lPE={stats_portal.get('origem_pncp_linkProcessoEletronico',0)}")
    candidatas = candidatas_com_portal
    if not candidatas:
        log("Nenhuma candidata sobrou após filtro de portais. Fin."); return 0

    os.makedirs(os.path.join(ROOT, "tmp"), exist_ok=True)
    CHUNK = 12

    _ds_falhas = {"lotes": 0, "cands": 0, "erro": None, "detalhe": ""}

    def _rodar_deepseek_lotes(cands, prefixo="scout"):
        ap, confs = [], []
        if not cands:
            return ap, confs, 0
        n = (len(cands) + CHUNK - 1) // CHUNK
        for i in range(0, len(cands), CHUNK):
            lote = cands[i:i + CHUNK]
            idx = i // CHUNK + 1
            tmp_in = os.path.join(ROOT, "tmp", f"{prefixo}_raw_{idx}.json")
            tmp_out = os.path.join(ROOT, "tmp", f"{prefixo}_filtered_{idx}.json")
            payload = {
                "meta_diaria": meta_diaria, "gap_meta_diaria": gap, "referencia_meta": referencia,

                "banda_min": price_floor, "banda_max": price_ceiling, "cnaes_empresa": cnaes_empresa,
                "pesos_score": cfg["scout"]["pesos_score"], "licitacoes": lote,
            }
            with open(tmp_in, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False)
            cmd = [sys.executable, os.path.join(ROOT, "scripts", "deepseek_executor.py"),
                   "--task", "filter_scout", "--data", tmp_in, "--output", tmp_out]
            try:
                r = subprocess.run(cmd, capture_output=True, text=True, timeout=240)
            except subprocess.TimeoutExpired:
                log(f"  [{prefixo}] lote {idx}/{n}: DeepSeek timeout — INDECISO (não reprovado)")
                _ds_falhas["lotes"] += 1
                _ds_falhas["cands"] += len(lote)
                _ds_falhas["detalhe"] = _ds_falhas["detalhe"] or "timeout de 240s"
                continue
            try:
                with open(tmp_out, encoding="utf-8") as f:
                    resultado = json.load(f)
            except Exception as e:
                log(f"  [{prefixo}] lote {idx}/{n}: rc={r.returncode}, sem saída ({e}) — INDECISO")
                _ds_falhas["lotes"] += 1
                _ds_falhas["cands"] += len(lote)
                _ds_falhas["detalhe"] = _ds_falhas["detalhe"] or (r.stderr or str(e))[:180]
                continue

            if r.returncode != 0 or deepseek_falhou(resultado):
                motivo = str(resultado.get("details") or resultado.get("error")
                             or r.stderr or "")[:180]
                log(f"  [{prefixo}] lote {idx}/{n}: FALHOU (rc={r.returncode}) — {len(lote)} "
                    f"candidata(s) ficam INDECISAS, não reprovadas · {motivo}")
                _ds_falhas["lotes"] += 1
                _ds_falhas["cands"] += len(lote)
                _ds_falhas["erro"] = _ds_falhas["erro"] or resultado
                _ds_falhas["detalhe"] = _ds_falhas["detalhe"] or motivo
                continue
            ap_lote, conf_lote = _parse_filter_output(resultado)
            ap += ap_lote
            confs.append(conf_lote)
            log(f"  [{prefixo}] lote {idx}/{n}: {len(ap_lote)} aprovadas (confianza={conf_lote})")
        return ap, confs, n

    cands_principais = [c for c in candidatas if not c.get("prazo_apertado")]
    cands_secundarias = [c for c in candidatas if c.get("prazo_apertado")]
    log(f"[deepseek] {len(cands_principais)} principais + {len(cands_secundarias)} prazo apertado (reserva)")

    aprovadas, confianzas, n_lotes = _rodar_deepseek_lotes(cands_principais, "scout")

    meta_lances_diarios = int(float(get_param(cfg, "meta_lances_diarios", "10") or 10))
    if len(aprovadas) < meta_lances_diarios and cands_secundarias:
        log(f"[relax] aprovadas={len(aprovadas)} < meta={meta_lances_diarios} — rodando DeepSeek sobre {len(cands_secundarias)} opps com prazo<4h")
        ap_relax, conf_relax, n_relax = _rodar_deepseek_lotes(cands_secundarias, "scout_relax")
        aprovadas += ap_relax
        confianzas += conf_relax
        n_lotes += n_relax

    confianza = min(confianzas) if confianzas else 0.0
    log(f"DeepSeek (total {n_lotes} lotes): {len(aprovadas)} aprovadas, confianza_min={confianza}"
        + (f" · ⚠️ {_ds_falhas['lotes']} lote(s) FALHARAM → {_ds_falhas['cands']} candidata(s) "
           f"INDECISAS (serão reavaliadas na próxima corrida)" if _ds_falhas["lotes"] else ""))

    if _ds_falhas["lotes"]:
        avisar_deepseek_indisponivel(
            cfg, f"scout ({_ds_falhas['cands']} oportunidade(s) por avaliar)",
            resultado=_ds_falhas["erro"], detalhe=_ds_falhas["detalhe"])

    by_id = {c["pncp_id"]: c for c in candidatas}

    aprovadas = _filtrar_escopo_operador(cfg, aprovadas, by_id, stats)

    score_min_guardar = float(get_param(cfg, "score_minimo_guardar", cfg["scout"].get("score_minimo_guardar", 0)) or 0)
    score_min_alerta = float(get_param(cfg, "score_minimo_alerta", cfg.get("score_minimo_alerta", 8)) or 8)

    bench_by_id = {}

    top_n_dispensa = int(float(get_param(cfg, "scout_top_n_dispensa", "20") or 20))
    top_n_pregao = int(float(get_param(cfg, "scout_top_n_pregao", "10") or 10))

    def _modalidade_dispensa(x):
        return (x.get("modalidade") or "").upper() == "DISPENSA_ELETRONICA"

    try:
        from scout_gate_specs import avaliar as _gate_avaliar, filtrar as _gate_filtrar

        def _gate_openai(system_prompt, user_payload):
            from openai import OpenAI
            _cli = OpenAI(api_key=cfg["deepseek"]["api_key"], base_url=cfg["deepseek"]["base_url"])
            _r = _cli.chat.completions.create(
                model=cfg["deepseek"].get("model_pro", "deepseek-v4-pro"),
                messages=[{"role": "system", "content": system_prompt},
                          {"role": "user", "content": user_payload}],
                temperature=0.2, max_tokens=16000, response_format={"type": "json_object"},
                extra_body={"thinking": {"type": "enabled"}})
            return json.loads(_r.choices[0].message.content)

        _cands_gate = []
        for _a in aprovadas:
            _cru = by_id.get(_a.get("pncp_id"), {})
            _cands_gate.append({"pncp_id": _a.get("pncp_id"), "objeto": _a.get("objeto") or _cru.get("objeto"),
                                "uf_orgao": _cru.get("uf_orgao"),
                                "_descs_cache": _cru.get("_descs_cache"),
                                "itens_descricoes": _cru.get("itens_descricoes")})
        _gate_budget = float(get_param(cfg, "scout_gate_specs_budget_seg", "420") or 420)
        _verd = _gate_avaliar(cfg, _cands_gate, sb_get, _gate_openai, budget_seg=_gate_budget)
        aprovadas, _cortadas_gate = _gate_filtrar(cfg, aprovadas, _verd)
        for _a, _v in _cortadas_gate[:12]:
            log(f"[gate-specs] ✂️ {str(_a.get('pncp_id'))[:26]} — {_v['motivo'][:80]}")
        if _cortadas_gate:
            log(f"[gate-specs] {len(_cortadas_gate)} opp(s) cortada(s) antes do cap "
                f"→ {len(_cortadas_gate)} vaga(s) liberada(s) para oportunidades melhores")
    except Exception as _e:
        log(f"[gate-specs] indisponível ({type(_e).__name__} {str(_e)[:70]}) — todas passam")

    aprovadas_dispensa = [a for a in aprovadas if _modalidade_dispensa(a)]
    aprovadas_pregao   = [a for a in aprovadas if not _modalidade_dispensa(a)]

    def _tem_match_catalogo(a):
        return bool(by_id.get(a.get("pncp_id"), {}).get("_produto_catalogo_id"))

    aprovadas_dispensa.sort(key=lambda x: (_tem_match_catalogo(x),
                                           float(x.get("score", 0) or 0)), reverse=True)

    if len(aprovadas_dispensa) > top_n_dispensa:
        log(f"[Dispensa] TOP-{top_n_dispensa}: mantendo {top_n_dispensa}, descartando {len(aprovadas_dispensa) - top_n_dispensa}")

        def _uf_cand(a):
            return (by_id.get(a.get("pncp_id"), {}).get("uf_orgao") or "??").upper()

        def _cont_uf(lista):
            acc = {}
            for _a in lista:
                _u = _uf_cand(_a)
                acc[_u] = acc.get(_u, 0) + 1
            return dict(sorted(acc.items(), key=lambda kv: -kv[1]))

        _cortadas = aprovadas_dispensa[top_n_dispensa:]
        _mantidas = aprovadas_dispensa[:top_n_dispensa]
        _uf_sede_log = (_uf_sede or "").upper()
        _cort_uf, _mant_uf = _cont_uf(_cortadas), _cont_uf(_mantidas)
        log(f"[Dispensa][cap-UF] CORTADAS por UF: {_cort_uf}")
        log(f"[Dispensa][cap-UF] MANTIDAS por UF: {_mant_uf}")
        if _uf_sede_log:
            _c, _m = _cort_uf.get(_uf_sede_log, 0), _mant_uf.get(_uf_sede_log, 0)
            _tot = _c + _m
            log(f"[Dispensa][cap-UF] >>> SEDE {_uf_sede_log}: {_m} mantidas / {_c} CORTADAS "
                f"de {_tot} aprovadas ({(_c / _tot * 100) if _tot else 0:.0f}% perdidas no cap)")
        aprovadas_dispensa = _mantidas

    if aprovadas_pregao:
        log(f"[Pregão] {len(aprovadas_pregao)} opps — sin benchmark ML, ranking por DeepSeek score")
        aprovadas_pregao.sort(key=lambda x: (_tem_match_catalogo(x),
                                             float(x.get("score", 0) or 0)), reverse=True)
        if len(aprovadas_pregao) > top_n_pregao:
            log(f"[Pregão] TOP-{top_n_pregao}: mantendo {top_n_pregao}, descartando {len(aprovadas_pregao) - top_n_pregao}")
            aprovadas_pregao = aprovadas_pregao[:top_n_pregao]

    aprovadas = aprovadas_dispensa + aprovadas_pregao

    salvas = 0
    alertas = 0
    rows = []

    try:
        _probe = sb_get(cfg, "oportunidades?select=valor_total_edital&limit=1")
        col_valor_total_edital = isinstance(_probe, list)
    except Exception:
        col_valor_total_edital = False
    if not col_valor_total_edital:
        log("[schema] coluna valor_total_edital ausente (v103 pendente) — campo omitido no upsert")

    try:
        boost_24h = float(get_param(cfg, "scout_boost_abertura_24h", "2") or 2)
        boost_48h = float(get_param(cfg, "scout_boost_abertura_48h", "1") or 1)
        boost_kw  = float(get_param(cfg, "scout_keywords_boost_score", "1.5") or 1.5)
        boost_me_excl = float(get_param(cfg, "scout_boost_me_epp_exclusiva", "2") or 2)
        boost_me_cota = float(get_param(cfg, "scout_boost_me_epp_cota", "1") or 1)
    except Exception:
        boost_24h, boost_48h, boost_kw = 2, 1, 1.5
        boost_me_excl, boost_me_cota = 2, 1

    try:
        boost_cobertura = float(get_param(cfg, "scout_boost_cobertura_catalogo", "2.5") or 2.5)
    except Exception:
        boost_cobertura = 2.5

    _gate_fonte = (get_param(cfg, "scout_gate_fonte", "familia") or "familia").strip().lower()
    _n_prod_idx = 0
    if _gate_fonte == "descricao":
        idx_cobertura, _n_prod_idx = (_indice_cobertura_descricao(cfg)
                                      if boost_cobertura > 0 else ({}, 0))
        _cobrir_fn = _cobertura_itens_descricao
    else:
        idx_cobertura = _indice_cobertura_catalogo(cfg) if boost_cobertura > 0 else []
        _cobrir_fn = _cobertura_itens
    _cob_stats = {"total": 0, "parcial": 0, "zero": 0}
    _cob_uf_nao = {}
    if idx_cobertura:
        if _gate_fonte == "descricao":
            log(f"[cobertura] índice DESCRIÇÃO: {len(idx_cobertura)} head-nouns de "
                f"{_n_prod_idx} produtos × frete (boost={boost_cobertura})")
        else:
            log(f"[cobertura] índice: {len(idx_cobertura)} famílias de catálogo × frete "
                f"(boost={boost_cobertura})")

    try:
        _gate_min_fam = int(float(get_param(cfg, "scout_gate_cobertura_min_familias", "200") or 200))
    except Exception:
        _gate_min_fam = 200
    try:
        _quota_expl = int(float(get_param(cfg, "scout_gate_cobertura_quota_exploracao", "5") or 5))
    except Exception:
        _quota_expl = 5

    if _gate_fonte == "descricao":
        try:
            _gate_min_prod = int(float(get_param(cfg, "scout_gate_cobertura_min_produtos",
                                                 "3000") or 3000))
        except Exception:
            _gate_min_prod = 3000
        _idx_suficiente = _n_prod_idx >= _gate_min_prod
        _latch_txt = f"{_n_prod_idx}/{_gate_min_prod} produtos mínimos"
    else:
        _idx_suficiente = len(idx_cobertura) >= _gate_min_fam
        _latch_txt = f"{len(idx_cobertura)}/{_gate_min_fam} famílias mínimas"
    _gate_cob_on = ((get_param(cfg, "scout_gate_cobertura_ativo", "true") or "true").lower() == "true"
                    and _idx_suficiente)
    _cob_stats["cortada_gate"] = 0
    _cob_stats["passou_por_quota"] = 0
    _cob_stats["sem_itens_nao_corta"] = 0
    if idx_cobertura:
        log(f"[gate-cobertura] {'ATIVO' if _gate_cob_on else 'INERTE'} · fonte={_gate_fonte} · "
            f"{_latch_txt} · quota exploração={_quota_expl}")

    for a in aprovadas:
        c = by_id.get(a.get("pncp_id"), {})
        score = float(a.get("score", 0.0) or 0.0)

        abertura_prox = c.get("abertura_proxima")
        if abertura_prox == "24h":
            score += boost_24h
        elif abertura_prox == "48h":
            score += boost_48h

        if c.get("keywords_hit"):
            score += boost_kw

        me_cat = c.get("me_epp_categoria")
        if me_cat == "exclusiva":
            score += boost_me_excl
        elif me_cat == "cota":
            score += boost_me_cota

        if idx_cobertura:
            _itens_conhecidos = list(c.get("itens_descricoes") or [])
            _descs_cob = _itens_conhecidos or ([c.get("objeto")] if c.get("objeto") else [])
            _frac, _n_sem_uf = _cobrir_fn(idx_cobertura, _descs_cob, c.get("uf_orgao"))
            if _n_sem_uf:
                _uf_k = (c.get("uf_orgao") or "?").upper()
                _cob_uf_nao[_uf_k] = _cob_uf_nao.get(_uf_k, 0) + _n_sem_uf
            if _frac > 0:
                score += boost_cobertura * _frac
                _cob_stats["total" if _frac >= 0.999 else "parcial"] += 1
            else:
                _cob_stats["zero"] += 1
                if _gate_cob_on:
                    if not _itens_conhecidos:

                        _cob_stats["sem_itens_nao_corta"] += 1
                    elif _quota_expl > 0:
                        _quota_expl -= 1
                        _cob_stats["passou_por_quota"] += 1
                        log(f"  [gate-cobertura] 🔎 exploração ({_quota_expl} restantes): "
                            f"score={score:.1f} {str(c.get('objeto'))[:52]}")
                    else:
                        _cob_stats["cortada_gate"] += 1

                        stats["pos_deepseek_sem_cobertura_uf"] = stats.get(
                            "pos_deepseek_sem_cobertura_uf", 0) + 1
                        _log_demanda_sem_catalogo(c, _itens_conhecidos)
                        log(f"  [gate-cobertura] ✂️ sem cobertura na UF {c.get('uf_orgao')}: "
                            f"{str(c.get('objeto'))[:58]}")
                        continue

        a["score_boosted"] = round(score, 1)
        if score < score_min_guardar:
            stats["pos_deepseek_score_baixo"] = stats.get("pos_deepseek_score_baixo", 0) + 1
            log(f"  [aprovada-descartada] score={score:.1f} < min_guardar={score_min_guardar} | pncp={a.get('pncp_id')}")
            continue

        st = "detectada"
        bench = bench_by_id.get(a.get("pncp_id"), {})
        row = {
            "pncp_id": a.get("pncp_id"),
            "objeto": a.get("objeto") or c.get("objeto"),
            "orgao_id": c.get("orgao_id"),
            "valor": None,

            "valor_referencia_gov": c.get("valor_referencia_gov") or a.get("valor_referencia_gov"),
            "prazo": c.get("prazo"),
            "modalidade": a.get("modalidade") or c.get("modalidade") or "DISPENSA_ELETRONICA",
            "modo_disputa_id": c.get("modo_disputa_id"),
            "modo_disputa_label": modo_disputa_label(c.get("modo_disputa_id")),
            "modo_disputa": modo_disputa_slug(c.get("modo_disputa_id")) or "desconhecido",
            "status": st,
            "score": round(score, 1),
            "url": c.get("url"),

            "me_epp_categoria": c.get("me_epp_categoria") or "desconhecido",
            "orgao_categoria": a.get("orgao_categoria") or c.get("orgao_categoria"),

            "produto_catalogo_id": c.get("_produto_catalogo_id"),
            "modo_descoberta": c.get("_modo_descoberta") or "catalogo",
        }
        if bench:
            row["preco_ml_referencia"] = bench.get("preco_ml_referencia")
            row["ratio_asimetria"] = bench.get("ratio_asimetria")
            row["margem_techo_pct"] = bench.get("margem_techo_pct")
            row["fonte_preco_mercado"] = bench.get("fonte_preco_mercado")

        if c.get("data_abertura_proposta"):
            row["data_abertura_proposta"] = c["data_abertura_proposta"]
        if c.get("abertura_proxima"):
            row["abertura_proxima"] = c["abertura_proxima"]

        fase_atual = calcular_fase_atual(c.get("data_abertura_proposta"), c.get("prazo"))
        row["fase_atual"] = fase_atual
        row["fase_calculada_em"] = dt.datetime.now(dt.timezone.utc).isoformat()

        if fase_atual not in ("em_propostas", "aguardando_abertura", "desconhecida"):
            stats[f"pos_deepseek_fase_{fase_atual}"] = stats.get(
                f"pos_deepseek_fase_{fase_atual}", 0) + 1
            stats.setdefault(f"fase_{fase_atual}", 0)
            stats[f"fase_{fase_atual}"] += 1
            log(f"  [aprovada-descartada] fase={fase_atual} (precisa em_propostas|aguardando_abertura|desconhecida) | pncp={a.get('pncp_id')}")
            continue

        if c.get("itens_raw"):
            row["itens_json"] = c["itens_raw"]
        if c.get("num_itens") is not None:
            row["num_itens"] = c["num_itens"]

        if col_valor_total_edital and c.get("valor_total_edital") is not None:
            row["valor_total_edital"] = c["valor_total_edital"]

        row["lote_decisao_motivo"] = c.get("lote_decisao_motivo")

        row["link_cadastro_resolvido"] = c.get("link_cadastro_resolvido")
        row["link_cadastro_origem"]    = c.get("link_cadastro_origem")
        row["link_cadastro_status"]    = c.get("link_cadastro_status") or "pendente_resolucao"
        row["portal_dominio"]          = c.get("portal_dominio")
        row["link_processo_eletronico"] = c.get("link_processo_eletronico")
        row["numero_compra"]           = str(c["numero_compra"]) if c.get("numero_compra") is not None else None

        row["link_sistema_origem"]     = c.get("link_sistema_origem")
        row["unidade_codigo"]          = c.get("unidade_codigo")
        row["unidade_nome"]            = c.get("unidade_nome")
        rows.append(row)

    if rows:
        all_keys = set()
        for r in rows: all_keys |= set(r.keys())
        for r in rows:
            for k in all_keys:
                r.setdefault(k, None)

        if tenant_pronto(cfg):
            emp_id = empresa_propria_id(cfg)
            if emp_id:
                for r in rows:
                    r["empresa_id"] = emp_id

    opp_id_by_pncp = {}
    if rows:
        try:

            try:
                sb_upsert_opps(cfg, rows)
            except urllib.error.HTTPError as _e_chk:
                _corpo = ""
                try:
                    _corpo = _e_chk.read().decode("utf-8", "replace")[:400]
                except Exception:
                    pass
                if not (_e_chk.code == 400 and "23514" in _corpo
                        and "me_epp" in _corpo.lower()):
                    raise
                _n = 0
                for _r in rows:
                    if _r.get("me_epp_categoria") == "desconhecido":
                        _r["me_epp_categoria"] = None
                        _n += 1
                log(f"[ME/EPP] ⚠️ a v160 ainda NÃO está aplicada — {_n} opp(s) gravadas com "
                    f"me_epp_categoria=NULL em vez de 'desconhecido'. A corrida NÃO se perde. "
                    f"Aplicar `webapp/db/schema-v160-me-epp-desconhecido.sql`.")
                try:
                    telegram(cfg, "⚠️ <b>Falta aplicar a migração v160</b>\n\n"
                                  f"O scout gravou <b>{_n}</b> oportunidade(s) com o benefício "
                                  "ME/EPP a <code>NULL</code> porque a coluna ainda não aceita "
                                  "<code>desconhecido</code>.\n\n"
                                  "👉 Aplicar <code>schema-v160-me-epp-desconhecido.sql</code> "
                                  "no SQL Editor. Nada se perdeu.", nivel="critico")
                except Exception:
                    pass
                sb_upsert_opps(cfg, rows)
            salvas = len(rows)

            try:
                pncp_ids = [r["pncp_id"] for r in rows if r.get("pncp_id")]
                if pncp_ids:
                    q = "in.(" + ",".join(f'"{p}"' for p in pncp_ids) + ")"
                    fetched = sb_get(cfg, f"oportunidades?select=id,pncp_id&pncp_id={q}") or []
                    opp_id_by_pncp = {r["pncp_id"]: r["id"] for r in fetched}
            except Exception as e:
                log(f"[supabase] no se pudo recuperar IDs post-upsert: {e}")

            item_auto_default = (get_param(cfg, "item_auto_criar_default", "true") or "true").lower() == "true"
            n_itens_criados = 0
            for pncp_k, opp_uuid in opp_id_by_pncp.items():
                n_itens_criados += _criar_itens_opp(cfg, opp_uuid, by_id.get(pncp_k, {}), item_auto_default)
            if n_itens_criados:
                log(f"[fanout] {n_itens_criados} itens criados em oportunidade_itens ({len(opp_id_by_pncp)} opps)")
        except Exception as e:
            log(f"[supabase] error al guardar oportunidades: {e}")
            os.makedirs(os.path.join(ROOT, "Oportunidades"), exist_ok=True)
            fb_name = f"fallback_{int(time.time())}.json"
            with open(os.path.join(ROOT, "Oportunidades", fb_name), "w", encoding="utf-8") as f:
                json.dump(rows, f, ensure_ascii=False)
            log("Guardado en Oportunidades/fallback_*.json")

            telegram(cfg, (f"🔴 SCOUT: {len(rows)} oportunidades aprovadas NÃO foram salvas no "
                           f"banco ({type(e).__name__}: {str(e)[:120]}).\n"
                           f"Backup em Oportunidades/{fb_name} — recuperável."),
                     nivel="critico")

    for a in aprovadas:

        score_alerta = a.get("score_boosted", a.get("score", 0.0) or 0.0)
        if score_alerta < score_min_alerta:
            continue
        c = by_id.get(a.get("pncp_id"), {})
        vref = c.get("valor_referencia_gov") or a.get("valor_referencia_gov") or 0
        pct = (vref / gap * 100) if gap > 0 else 0
        modalidade_lbl = fmt_modalidade(c.get("modalidade") or a.get("modalidade"))
        prazo_lbl = fmt_prazo(c.get("prazo"))

        if c.get("multi_item_fanout"):
            n_aprov = len(c.get("itens_fanout") or [])
            vtot_ed = c.get("valor_total_edital") or 0
            valor_bloco = (f"💰 Você cota: R$ {vref:,.2f} ({n_aprov} de {c.get('num_itens') or '?'} itens aproveitáveis)\n"
                           f"📊 Total do edital: R$ {vtot_ed:,.2f}\n")
        else:
            valor_bloco = f"💰 Valor ref: R$ {vref:,.2f}\n"
        texto = (
            f"🔥 <b>Oportunidade nova!</b> (score {score_alerta}/10)\n\n"
            f"📋 <b>{(c.get('objeto') or a.get('objeto') or '')[:140]}</b>\n"
            f"📑 Modalidade: {modalidade_lbl}\n"
            f"🏛 Órgão: {c.get('orgao') or a.get('orgao') or '?'}\n"
            f"📍 Cidade/UF: {c.get('municipio_orgao') or '?'}/{c.get('uf_orgao') or 'RS'}\n"
            f"⏰ Prazo: {prazo_lbl}\n"
            f"{valor_bloco}"
            f"🎯 Cobre {pct:.0f}% da meta do dia (faltam R$ {gap:,.0f})\n"
            f"📦 {a.get('caso_fornecedor', '?')} fornecedor | itens: {c.get('num_itens') or '?'} ({(c.get('criterio_julgamento') or '?')})"
        )

        opp_id = opp_id_by_pncp.get(a.get("pncp_id"))
        botones = []
        if opp_id:
            webapp_url = get_param(cfg, "webapp_url", "http://localhost:3000")
            botones.append([{"text": "📄 Ver edital", "url": f"{webapp_url}/edital/{opp_id}"}])
        telegram(cfg, texto, botones=botones or None)
        alertas += 1

    if confianza and confianza < 0.7:
        log("[WARN] DeepSeek retornó baja confianza en el filtrado — revisar manualmente. (No envío Telegram por política: solo licitaciones)")

    fase_stats = {k: v for k, v in stats.items() if k.startswith("fase_")}
    if fase_stats:
        log(f"Descartadas por fase: " + " ".join(f"{k}={v}" for k, v in fase_stats.items()))

    _ign = {"total", "pasan", "match_em_item", "match_catalogo", "categoria_via_itens",
            "multi_item_fanout", "itens_pendentes_recovery", "orcamento_sigiloso_recovery",
            "kw_sem_confirmacao_pass", "sem_categoria_cnae_pass", "itens_fora_catalogo_removidos",
            "lote_candidato_resgatado",
            "me_epp_desconhecido_passa",
            "me_epp_fora_comprasgov",
            "exploracao_fila"}
    _rej = sorted(((k, v) for k, v in stats.items()
                   if v and k not in _ign and not k.startswith("fase_")),
                  key=lambda kv: -kv[1])
    if _rej:
        _t = stats.get("total") or 0
        log("── EMBUDO DO SCOUT (por que cada opp NÃO passou) ──")
        for _k, _v in _rej:
            log(f"   {_v:>5}  {_k}" + (f"  ({_v * 100.0 / _t:.0f}%)" if _t else ""))
        log(f"   ─────  soma dos rechazos: {sum(v for _, v in _rej)} de {_t} escaneadas")

    _info = sorted(((k, v) for k, v in stats.items() if v and k in _ign and k != "total"),
                   key=lambda kv: -kv[1])
    if _info:
        log("   [sinais] " + " ".join(f"{k}={v}" for k, v in _info))

    if idx_cobertura and any(_cob_stats.values()):
        log(f"[cobertura] opps aprovadas: total={_cob_stats['total']} "
            f"parcial={_cob_stats['parcial']} zero={_cob_stats['zero']}")
    if _cob_uf_nao:

        log("[cobertura] 💡 produto na rede mas SEM entrega na UF do órgão: "
            + " ".join(f"{u}={n}" for u, n in sorted(_cob_uf_nao.items(), key=lambda x: -x[1])))
    if _cob_stats.get("cortada_gate") or _cob_stats.get("passou_por_quota") \
            or _cob_stats.get("sem_itens_nao_corta"):
        log(f"[gate-cobertura] ✂️ {_cob_stats['cortada_gate']} cortadas antes de guardar "
            f"(poupam a leitura do PDF + todo o pipeline) · "
            f"{_cob_stats['passou_por_quota']} passaram por quota de exploração · "
            f"{_cob_stats['sem_itens_nao_corta']} sem ítens conhecidos (não se corta)")

    _fora_cat_salvas = []
    try:
        for _a in aprovadas:
            _co = set(_a.get("_cat_objeto") or [])
            if _co and not (_co & cats_sel_canon):
                _fora_cat_salvas.append({"pncp_id": _a.get("numeroControlePNCP"),
                                         "cats": sorted(_co),
                                         "porta": _a.get("_cat_pass") or "?"})
        if _fora_cat_salvas:
            from collections import Counter as _C
            log(f"[categoria] ⚠️ {len(_fora_cat_salvas)} aprovada(s) com objeto FORA das "
                f"ativas {sorted(cats_sel_canon)} — por porta: "
                f"{dict(_C(f['porta'] for f in _fora_cat_salvas))}")
            for _f in _fora_cat_salvas[:6]:
                log(f"    · {_f['pncp_id']} {_f['cats']} (porta={_f['porta']})")
        else:
            log(f"[categoria] ✅ nenhuma aprovada fora das categorias ativas "
                f"{sorted(cats_sel_canon)}")
    except Exception as _e_cat:
        log(f"[categoria] auditoria não corrida: {type(_e_cat).__name__}")

    log(f"FIN — escaneadas={stats['total']} aprovadas={len(aprovadas)} salvas={salvas} "
        f"alertas={alertas}"
        + (f" · INDECISAS={_ds_falhas['cands']} (DeepSeek falhou em {_ds_falhas['lotes']} lote(s))"
           if _ds_falhas["lotes"] else ""))

    try:
        from observabilidad import log_event as _log_event, metric_emit as _metric

        _salvas_ant = []
        try:
            _salvas_ant = [(r.get("contexto") or {}).get("salvas")
                           for r in sb_get(cfg, "system_logs?runner=eq.scout&evento=eq.scout_funil"
                                                "&select=contexto&order=ts.desc&limit=2")]
        except Exception:
            pass

        _universo = None
        try:
            if (get_param(cfg, "scout_medir_universo", "true") or "true").lower() == "true":
                _ids_u = _parse_ids_usuario(get_param(cfg, "scout_pncp_id_usuarios", ""))
                _universo = medir_universo_pncp(
                    cfg["portais"][0]["modalidade_dispensa"], di, dfin,
                    [u for u in (escopo_geo or "").split(",") if u],
                    id_usuario=(_ids_u[0] if _ids_u else None))
        except Exception as _e_univ:
            log(f"[universo] não medido: {str(_e_univ)[:90]}")

        _funil = {
            "escaneadas": stats.get("total", 0),
            "aprovadas": len(aprovadas), "salvas": salvas,
            "gates": {k: v for k, v in sorted(stats.items(), key=lambda kv: -(kv[1] or 0))
                      if k != "total" and v},
            "portais_perdidos_top": sorted(_portais_perdidos.items(),
                                           key=lambda kv: -kv[1])[:10],
            "portais_perdidos_total": sum(_portais_perdidos.values()),

            "universo_pncp": _universo,

            "cobertura_pncp": list(COBERTURA_PNCP),

            "fora_categoria_salvas": _fora_cat_salvas,
            "escopo_ufs": escopo_geo, "janela_dias": janela_dias,
            "modalidades": [m[0] for m in modos],

            "categorias": sorted(cats_sel_canon) if cats_sel_canon else [],
            "indecisas": _ds_falhas["cands"], "ds_lotes_falhados": _ds_falhas["lotes"],
        }
        _log_event(cfg, "scout", "info", "scout_funil",
                   mensagem=f"escaneadas={_funil['escaneadas']} salvas={salvas}",
                   contexto=_funil)
        _metric(cfg, "scout_escaneadas", _funil["escaneadas"])
        _metric(cfg, "scout_salvas", salvas)

        try:
            _nv = list(dict.fromkeys(p for p in _nao_verificados if p))[:500]
            sb_patch(cfg, "parametros_sistema?chave=eq.scout_nao_verificados",
                     {"valor": json.dumps(_nv, ensure_ascii=False)})
            if _nv:
                log(f"[fila] {len(_nv)} opps por verificar guardadas — vão à frente na próxima")
        except Exception as _e:
            log(f"[fila] não deu para guardar a cauda por verificar: {type(_e).__name__}")

        if deve_avisar_seco(salvas, salvas_clientes, _salvas_ant):
            _top = list(_funil["gates"].items())[:3]
            telegram(cfg,
                     "🔴 <b>Scout: 2 corridas seguidas sem guardar nada</b>\n\n"
                     f"Escaneou <b>{_funil['escaneadas']}</b> editais e guardou <b>0</b>.\n"
                     f"Categorias que procura: <code>{', '.join(_funil['categorias']) or '(nenhuma)'}</code>\n"
                     f"UFs: <code>{escopo_geo}</code>\n\n"
                     "<b>Onde morreram:</b>\n"
                     + "\n".join(f"· {k} — {v}" for k, v in _top)
                     + ("\n\n⚠️ <b>{}</b> ficaram INDECISAS (DeepSeek falhou)".format(_ds_falhas["cands"])
                        if _ds_falhas["cands"] else "")
                     + "\n\nSe o topo da lista for <code>fora_categoria_selecionada</code>, "
                       "revê as categorias em /configuracoes/scout.",
                     nivel="critico")
    except Exception as _e:
        log(f"[funil] não publicado (não bloqueia a corrida): {_e}")

    try:
        _CHEGOU = ("fornecedor_ok", "lance", "ganhou_aguardando_nfe", "nfe_emitida", "entregue",
                   "pago_organo", "atestado_recebido", "perdeu", "desclassificado")
        _tot_g, _off_g = [], 0
        while True:
            _b = sb_get(cfg, f"oportunidades?select=status&order=id.asc&limit=1000&offset={_off_g}") or []
            _tot_g += _b
            if len(_b) < 1000:
                break
            _off_g += 1000
        _n = len(_tot_g)
        _ch = sum(1 for _o in _tot_g if _o.get("status") in _CHEGOU)
        log(f"[KPI] chegaram a fornecedor: {_ch}/{_n} = {100.0 * _ch / max(1, _n):.1f}% "
            f"(base 05/08 quando o gate entrou: 2.3%)")
    except Exception as _e_kpi:
        log(f"[KPI] não medido ({type(_e_kpi).__name__})")

    try:

        amanha_utc = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=24)).strftime("%Y-%m-%dT%H:%M:%SZ")
        hoje_utc = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        q_pipeline = (
            f"oportunidades?select=id,status,data_abertura_proposta"
            f"&status=in.(detectada,analisada,fornecedor_ok,viavel_aguardando_resultado)"
            f"&data_abertura_proposta=gte.{hoje_utc}"
            f"&data_abertura_proposta=lte.{amanha_utc}"
        )
        prontas = sb_get(cfg, q_pipeline) or []
        log(f"[meta-diaria] Opps no pipeline com abertura <24h: {len(prontas)} (meta={meta_lances_diarios})")
        if len(prontas) < meta_lances_diarios:
            gap_lances = meta_lances_diarios - len(prontas)
            log(f"[meta-diaria] ⚠️ GAP de {gap_lances} lances. Considere ampliar keywords, meta semanal ou estados em /configuracoes/scout.")
            try:
                telegram(cfg, f"⚠️ Scout: só {len(prontas)} opps no pipeline com abertura nas próximas 24h "
                              f"(meta={meta_lances_diarios}). Faltam {gap_lances}. "
                              f"Verifique filtros em /configuracoes/scout.")
            except Exception:
                pass
    except Exception as e:
        log(f"[meta-diaria] erro ao calcular: {e}")

    if salvas > 0 or salvas_clientes > 0:
        wake_agent(cfg, "edital_reader")
    return 0

if __name__ == "__main__":
    if "--descobrir-id-usuarios" in sys.argv:

        _mx = 40
        if "--max-id" in sys.argv:
            try:
                _mx = int(sys.argv[sys.argv.index("--max-id") + 1])
            except (IndexError, ValueError):
                _mx = 40
        descobrir_id_usuarios(max_id=_mx)
        sys.exit(0)

    _LOCK = "scout_runner"
    if not runner_lock_adquirir(_LOCK):
        _viva = runner_lock_info(_LOCK) or {}
        print(f"ABORT: já há uma corrida do scout viva (pid={_viva.get('pid')}, "
              f"há {_viva.get('idade_min', '?')} min). Não se lança uma segunda.")
        sys.exit(0)
    try:
        sys.exit(main())
    except Exception as e:
        import traceback
        traceback.print_exc()
        sys.exit(1)
    finally:
        runner_lock_liberar(_LOCK)
