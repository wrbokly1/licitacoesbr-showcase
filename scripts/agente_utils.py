import datetime as dt
import io
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def runner_lock_path(nome):
    return os.path.join(ROOT, "tmp", f"{nome}.lock")

def _pid_vivo(pid):
    try:
        pid = int(pid)
    except Exception:
        return True
    if pid <= 0:
        return True
    if os.name == "nt":
        try:
            import ctypes
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.OpenProcess.restype = ctypes.c_void_p
            k32.OpenProcess.argtypes = (ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong)
            k32.CloseHandle.argtypes = (ctypes.c_void_p,)
            k32.GetExitCodeProcess.argtypes = (ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong))
            h = k32.OpenProcess(0x1000, False, pid)
            if not h:
                return ctypes.get_last_error() == 5
            try:
                code = ctypes.c_ulong()
                if k32.GetExitCodeProcess(h, ctypes.byref(code)):
                    return code.value == 259
                return True
            finally:
                k32.CloseHandle(h)
        except Exception:
            return True
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except Exception:
        return True

def runner_lock_info(nome, max_idade_min=75):
    p = runner_lock_path(nome)
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
    except Exception:
        return None
    try:
        ini = dt.datetime.fromisoformat(str(d.get("iniciado_em")).replace("Z", "+00:00"))
        idade = (dt.datetime.now(dt.timezone.utc) - ini).total_seconds() / 60
        if idade > max_idade_min:
            return None
        d["idade_min"] = round(idade, 1)
    except Exception:
        pass
    if not _pid_vivo(d.get("pid")):
        return None
    return d

def runner_lock_adquirir(nome, max_idade_min=75):
    viva = runner_lock_info(nome, max_idade_min)
    if viva:
        return False
    try:
        os.makedirs(os.path.join(ROOT, "tmp"), exist_ok=True)
        with open(runner_lock_path(nome), "w", encoding="utf-8") as f:
            json.dump({"pid": os.getpid(),
                       "iniciado_em": dt.datetime.now(dt.timezone.utc).isoformat()}, f)
        return True
    except Exception:
        return True

def runner_lock_liberar(nome):
    try:
        os.remove(runner_lock_path(nome))
    except Exception:
        pass

def log(msg):
    try:
        print(msg, flush=True)
    except UnicodeEncodeError:
        try:

            import sys as _sys
            _sys.stdout.buffer.write((str(msg) + "\n").encode("utf-8", errors="replace"))
            _sys.stdout.flush()
        except Exception:

            print(str(msg).encode("ascii", errors="replace").decode("ascii"), flush=True)

def load_config():
    with open(os.path.join(ROOT, "config.json"), encoding="utf-8") as f:
        return json.load(f)

def _anexar_corpo(e):
    if getattr(e, "corpo", None) is not None:
        return e
    bruto, corpo = b"", ""
    try:
        bruto = e.read() or b""
        corpo = bruto.decode("utf-8", "replace")
    except Exception:
        pass
    e.corpo = corpo
    if bruto:

        e.fp = io.BytesIO(bruto)
        e.read = lambda *_a, **_k: bruto
    if corpo:

        resumo = corpo[:400]
        try:
            j = json.loads(corpo)
            if isinstance(j, dict) and (j.get("message") or j.get("code")):
                resumo = " · ".join(str(j[k])[:220] for k in ("code", "message", "hint", "details")
                                    if j.get(k))
        except Exception:
            pass

        try:
            e.msg = f"{e.msg} — {resumo[:500]}"
        except Exception:
            pass
    return e

def http_json(url, headers=None, timeout=25, retries=3, method="GET", data=None):
    h = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) LicitacoesBR/2.0",
         "Accept": "application/json"}
    if headers:
        h.update(headers)
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers=h, data=data, method=method)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read()
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as e:
            _anexar_corpo(e)

            if e.code in (400, 401, 403, 404, 409, 422):
                raise
            last = e
            time.sleep(1.2 * (i + 1))
        except Exception as e:
            last = e
            time.sleep(1.2 * (i + 1))
    raise last

def sb_headers(cfg, extra=None):
    k = cfg["supabase"]["service_role_key"]
    h = {"apikey": k, "Authorization": f"Bearer {k}", "Content-Type": "application/json"}
    if extra:
        h.update(extra)
    return h

def _sb_rest(cfg):
    return cfg["supabase"].get("rest_base") or f"{cfg['supabase']['url']}/rest/v1"

def sb_get(cfg, path):
    return http_json(f"{_sb_rest(cfg)}/{path}", headers=sb_headers(cfg))

def sb_post(cfg, path, rows, prefer="resolution=merge-duplicates,return=representation"):
    return http_json(
        f"{_sb_rest(cfg)}/{path}",
        headers=sb_headers(cfg, {"Prefer": prefer}),
        method="POST",
        data=json.dumps(rows).encode(),
        timeout=30,
    )

def sb_patch(cfg, path, body, retornar=False):
    prefer = "return=representation" if retornar else "return=minimal"
    r = http_json(
        f"{_sb_rest(cfg)}/{path}",
        headers=sb_headers(cfg, {"Prefer": prefer}),
        method="PATCH",
        data=json.dumps(body).encode(),
        timeout=20,
    )
    return r if retornar else []

def notificar(cfg, tipo, titulo, corpo, nivel="info", requer_acao=False,
              oportunidade_id=None, action_url=None, metadata=None, contexto=None):
    meta = dict(metadata or {})
    meta.setdefault("nivel", nivel)
    if requer_acao:
        meta["requer_acao"] = True
    if contexto:
        meta.setdefault("contexto", contexto)
    row = {"tipo": tipo, "titulo": titulo, "corpo": corpo, "lida": False, "metadata": meta}
    if oportunidade_id:
        row["oportunidade_id"] = oportunidade_id
    if action_url:
        row["action_url"] = action_url
    try:
        sb_post(cfg, "notificacoes", [row], prefer="return=minimal")
        return True
    except Exception as e:
        log(f"[notificar] falha INSERT notificacoes ({tipo}): {str(e)[:120]}")
        return False

def iso_utc(when=None):
    w = when if when is not None else dt.datetime.now(dt.timezone.utc)
    return w.strftime("%Y-%m-%dT%H:%M:%SZ")

def sb_delete(cfg, path):
    url = f"{_sb_rest(cfg)}/{path}"
    headers = sb_headers(cfg, {"Prefer": "return=minimal"})
    req = urllib.request.Request(url, method="DELETE", headers=headers)
    with urllib.request.urlopen(req, timeout=20) as r:
        return 200 <= r.status < 300

_PACK_NOUNS_RE = re.compile(r"(?:pacote|pct|fardo|caixa|cx|maco|resma|bloco|embalagem|emb|"
                            r"rolo|bobina|kit|pack)\s*(?:de|com|c/|c)?\s*(\d{1,5})")
_PHYS_AFTER_RE = re.compile(r"^(kg|kilo|grama|litro|micra|micron|ml|mm|cm|mt|gr|l|g|m)\b")

def _unaccent_lower(s):
    import unicodedata
    return unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()

def pacote_exigido_do_edital(unidade, specs=None):
    fontes = [unidade]
    if specs:

        fontes += [s for s in specs if isinstance(s, str)
                   and re.search(r"embalagem|apresenta|pacote|fardo|caixa|maco|resma|"
                                 r"rolo|bobina|folhas?", s, re.I)]

    for txt in fontes:
        if not txt:
            continue
        u = _unaccent_lower(str(txt))
        for m in _PACK_NOUNS_RE.finditer(u):
            n = int(m.group(1))
            if not (2 <= n <= 100000):
                continue
            if _PHYS_AFTER_RE.match(u[m.end():].lstrip(" ")):
                continue
            return n
    return None

_PACK_FISICO_RE = re.compile(r"^(?:mts|mt|m|cm|mm|km|kg|kgs|g|gr|mg|l|lt|lts|ml|w|kw|v|a|"
                             r"pol|amp|volt|watt)\b")

_PACK_CONTAGEM_RE = re.compile(r"^(?:pcs|pc|pçs|pças|pecas|peca|pecs|un|und|unid|unidades?|"
                               r"folhas?|fls|fl|panos?|rolos?|pares?|kits?|sacos?|caixas?)\b")

_RE_PALAVRA_UTIL = re.compile(r"[a-zA-ZÀ-ÿ]{4,}")

def texto_busca_catalogo(descricao, familia):
    d = (descricao or "").strip()
    f = (familia or "").strip()
    if not d:
        return f
    if _RE_PALAVRA_UTIL.search(d) or not _RE_PALAVRA_UTIL.search(f):
        return d
    return f"{f} {d}"

def pack_qtd_do_texto(texto):
    if not texto:
        return 1
    u = _unaccent_lower(texto)
    for m in re.finditer(r"(?:\bc\s*/\s*|\bkit\s*|\bcaixa\s*(?:com\s*|c/\s*)?|\bcx\s*|"
                         r"\bpacote\s*(?:de\s*|com\s*|c/\s*)?|\bpct\s*|\bfardo\s*|\bjogo\s*|"
                         r"\bmaco\s*(?:de\s*|com\s*)?|\bembalagem\s*(?:de\s*|com\s*|c/\s*)?|"
                         r"\bpack\s*c?/?\s*)(\d{1,5})", u):
        n = int(m.group(1))
        if not (2 <= n <= 100000):
            continue
        if _PACK_FISICO_RE.match(u[m.end():].lstrip(" ")):
            continue
        return n

    for m in re.finditer(r"(\d{1,5})\s*", u):
        n = int(m.group(1))
        if 2 <= n <= 100000 and _PACK_CONTAGEM_RE.match(u[m.end():]):
            return n
    return 1

def produto_confirma_pacote(texto, n):
    if not n or not texto:
        return False
    return pack_qtd_do_texto(texto) == int(n)

def endereco_entrega_texto(opp):
    if not isinstance(opp, dict):
        return None
    logr = (opp.get("endereco_entrega_logradouro") or "").strip()
    cidade = (opp.get("endereco_entrega_cidade") or "").strip()
    uf = (opp.get("endereco_entrega_uf") or "").strip().upper()
    cep = (opp.get("endereco_entrega_cep") or "").strip()
    if logr or cidade or cep:
        partes = []
        if logr:
            num = str(opp.get("endereco_entrega_numero") or "").strip()
            partes.append(f"{logr}, {num}" if num else logr)
        bairro = (opp.get("endereco_entrega_bairro") or "").strip()
        if bairro:
            partes.append(bairro)
        if cidade or uf:
            partes.append(f"{cidade}/{uf}".strip("/"))
        if cep:
            partes.append(f"CEP {cep}")
        return " - ".join(p for p in partes if p)
    raw = (opp.get("endereco_entrega_raw") or opp.get("endereco_entrega") or "").strip()
    if raw:
        return raw[:220]
    if uf:
        return f"UF de entrega: {uf}"
    return None

_RE_SEGMENTO_ENDERECO = re.compile(r"^\s*itens?\s+(\d+)(?:\s*(?:e|,|a)\s*(\d+))?\s*:\s*", re.I)

def _parse_segmentos_endereco(endereco_entrega):
    if not endereco_entrega:
        return None
    partes = [p.strip() for p in endereco_entrega.split(";") if p.strip()]
    if len(partes) < 2:
        return None
    segmentos = []
    for parte in partes:
        m = _RE_SEGMENTO_ENDERECO.match(parte)
        if not m:
            return None
        de = int(m.group(1))
        ate = int(m.group(2)) if m.group(2) else de
        endereco = parte[m.end():].strip()
        if not endereco:
            return None
        segmentos.append({"de": de, "ate": ate, "endereco": endereco})
    return segmentos

def endereco_por_item(endereco_entrega, numero_item):
    if not endereco_entrega:
        return endereco_entrega
    segmentos = _parse_segmentos_endereco(endereco_entrega)
    if not segmentos or numero_item is None:
        return endereco_entrega
    for s in segmentos:
        if s["de"] <= numero_item <= s["ate"]:
            return s["endereco"]
    return endereco_entrega

def get_param(cfg, key, default=None):
    try:
        rows = sb_get(cfg, f"parametros_sistema?select=valor&chave=eq.{key}&limit=1")
        return rows[0]["valor"] if rows else default
    except Exception:
        return default

_UF_EMPRESA_CACHE = {}

def uf_empresa_sede(cfg=None):
    if _UF_EMPRESA_CACHE.get("uf"):
        return _UF_EMPRESA_CACHE["uf"]
    uf = ""
    if cfg is not None:
        try:
            uf = ((empresa_propria(cfg, select="uf_sede") or {}).get("uf_sede") or "").strip().upper()
        except Exception:
            uf = ""
    if uf:
        _UF_EMPRESA_CACHE["uf"] = uf
    return uf

def fornecedor_entrega_na_uf(f, uf):
    if not uf:
        return True
    u = str(uf).upper()
    if f.get("cobertura_nacional_via_canal") is True:
        return True

    def _norm(v):
        return {str(x).upper() for x in (v or []) if x}
    gratis = _norm(f.get("estados_frete_gratis"))
    distrib = _norm(f.get("estados_com_distribuidor"))
    if not gratis and not distrib:
        return True
    return u in gratis or u in distrib

fornecedor_opera_na_uf = fornecedor_entrega_na_uf

def uf_entrega(opp, orgao=None):
    uf = ((opp or {}).get("endereco_entrega_uf") or "").strip().upper()
    if uf:
        return uf
    uf = ((orgao or {}).get("uf") or "").strip().upper()
    return uf or None

_OFERTA_HEAD_STOP = {
    "kit", "conjunto", "caixa", "pacote", "unidade", "und", "cx", "pct", "rolo", "fardo",
    "aquisicao", "fornecimento", "material", "materiais", "produto", "produtos", "item",
    "para", "com", "sem", "tipo", "modelo", "cor", "linha", "serie", "ref",
}

_OFERTA_MATERIAIS = {
    "papel", "plastico", "aluminio", "aco", "inox", "vidro", "tecido", "borracha", "madeira",
    "metal", "algodao", "nylon", "silicone", "ferro", "cobre", "pvc", "polipropileno",
}

def _oferta_tokens(texto):
    import re as _re
    from categoria_canonica import _norm
    return [t for t in _re.findall(r"[a-z0-9]+", _norm(texto or ""))
            if len(t) >= 3 and not t.isdigit() and t not in _OFERTA_HEAD_STOP]

def _oferta_head(texto):
    toks = _oferta_tokens(texto)
    if not toks:
        return None
    if toks[0] in _OFERTA_MATERIAIS and len(toks) > 1:
        return f"{toks[0]} {toks[1]}"
    return toks[0]

def indice_oferta_real(cfg):
    from atacadista_adapters import todas_palavras_chave
    from categoria_canonica import form_para_canonicas, objeto_para_categorias

    idx = {}

    def _slot(cat):
        return idx.setdefault(cat, {"aberta": False, "keywords": [], "heads": set()})

    try:
        forns = sb_get(cfg, "fornecedores?select=id,nome,categorias,palavras_chave,"
                            "palavras_chave_por_categoria,blacklisted&limit=500") or []
    except Exception:
        return {}
    ativos = {f["id"]: f for f in forns if not f.get("blacklisted")}
    if not ativos:
        return {}

    heads_por_forn = {}
    off = 0
    while True:
        try:
            b = sb_get(cfg, "catalogo_fornecedor_produtos?select=descricao_norm,descricao,"
                            f"fornecedor_id&ativo=eq.true&order=id.asc&limit=1000&offset={off}") or []
        except Exception:
            break
        for r in b:
            fid = r.get("fornecedor_id")
            if fid in ativos:
                heads_por_forn.setdefault(fid, []).append(
                    r.get("descricao_norm") or r.get("descricao") or "")
        off += 1000
        if len(b) < 1000:
            break

    for fid, f in ativos.items():
        cats = set(form_para_canonicas(f.get("categorias") or []))
        if not cats:
            continue
        kws = [k for k in (todas_palavras_chave(f) or []) if (k or "").strip()]
        descs = heads_por_forn.get(fid) or []
        if not kws and not descs:
            for c in cats:
                _slot(c)["aberta"] = True
            continue
        for c in cats:
            _slot(c)["keywords"].extend(kws)
        for d in descs:

            cats_prod = set(objeto_para_categorias(d)) & cats
            h = _oferta_head(d)
            if not h:
                continue
            for c in (cats_prod or cats):
                _slot(c)["heads"].add(h)
    return idx

def oferta_cobre(idx, descricao):
    if not idx or not (descricao or "").strip():
        return True
    from atacadista_adapters import keyword_casa_item
    from categoria_canonica import objeto_para_categorias
    cats = set(objeto_para_categorias(descricao))
    if not cats:
        return True
    relevantes = [idx[c] for c in cats if c in idx]
    if not relevantes:
        return True
    h = _oferta_head(descricao)

    par_material = bool(h and " " in h)
    for e in relevantes:
        if e["aberta"]:
            return True
        if h and h in e["heads"]:
            return True
        if not e["keywords"]:
            continue
        if par_material:

            if any(_oferta_head(k) == h for k in e["keywords"]):
                return True
        elif keyword_casa_item(e["keywords"], descricao):
            return True
    return False

def fornecedor_cobre_orgao(f, uf_orgao):
    return fornecedor_entrega_na_uf(f, uf_orgao)

def fornecedor_no_tier(f, tier, uf_orgao=None) -> bool:
    if not tier or tier == "all":
        return True
    tri = f.get("faz_triangulacao_fiscal") is True
    if tier == "triangulacao":
        return tri
    if tier == "sem_triangulacao":
        return (not tri) and fornecedor_cobre_orgao(f, uf_orgao)
    return True

def email_password(cfg, tipo="smtp"):
    key = f"{tipo}_password"
    pw = (cfg.get("email", {}) or {}).get(key, "")
    if pw:
        return pw
    return get_param(cfg, f"email_{tipo}_password", "") or ""

_MODALIDADE_LABEL = {
    "DISPENSA_ELETRONICA": "Dispensa Eletrônica",
    "DISPENSA": "Dispensa Eletrônica",
    "PREGAO_ELETRONICO": "Pregão Eletrônico",
    "PREGAO": "Pregão Eletrônico",
    "CONCORRENCIA_ELETRONICA": "Concorrência Eletrônica",
    "CONCORRENCIA": "Concorrência",
    "LEILAO_ELETRONICO": "Leilão Eletrônico",
}

def fmt_modalidade(m):
    if not m:
        return "?"
    key = str(m).strip().upper().replace("Ó", "O").replace("Ã", "A").replace("Ç", "C").replace("Â", "A")
    if key in _MODALIDADE_LABEL:
        return _MODALIDADE_LABEL[key]

    return str(m).strip().replace("_", " ").title()

def fmt_prazo(p):
    if not p:
        return "?"
    try:
        import datetime as _dt
        if isinstance(p, _dt.datetime):
            d = p
        else:
            d = _dt.datetime.fromisoformat(str(p).strip().replace("Z", "+00:00"))
        d = d.replace(tzinfo=None)
        return f"{d:%d/%m/%Y %H:%M} (Brasília)"
    except Exception:
        return str(p)

def periodos_corrente(hoy=None):
    import datetime as _dt
    hoy = hoy or _dt.date.today()
    dow = hoy.isoweekday()
    lunes = hoy - _dt.timedelta(days=dow - 1)
    primero_mes = hoy.replace(day=1)
    return {"dia": hoy.isoformat(), "semana": lunes.isoformat(), "mes": primero_mes.isoformat()}

def realizado_periodos(cfg, hoy=None, empresa_id=None):
    p = periodos_corrente(hoy)
    campo = "lucro_ganho"
    filtro_emp = ""
    if empresa_id is None:
        if tenant_pronto(cfg):
            eid = empresa_propria_id(cfg)
            if eid:
                filtro_emp = f"&empresa_id=eq.{eid}"
    else:
        campo = "valor_ganho"
        filtro_emp = f"&empresa_id=eq.{empresa_id}"
    try:
        rows = sb_get(cfg, f"oportunidades?select={campo},ganho_em,ganhou_em"
                           f"&or=(status.eq.ganha,resultado_disputa.eq.ganhou){filtro_emp}&limit=1000") or []
    except Exception:
        rows = []
    def _ts(r):
        return r.get("ganho_em") or r.get("ganhou_em")
    def s(desde):
        return sum((r.get(campo) or 0) for r in rows if _ts(r) and _ts(r) >= desde)
    return {"dia": s(p["dia"]), "semana": s(p["semana"]), "mes": s(p["mes"])}

_PEDIDO_MIN_CAT_CACHE = {}
_PISO_SWITCH = {}

def pedido_minimo_por_categoria(cfg, forcar=False):
    if not forcar and _PEDIDO_MIN_CAT_CACHE:
        return dict(_PEDIDO_MIN_CAT_CACHE)
    out = {}
    try:
        from categoria_canonica import form_para_canonicas
        rows = sb_get(cfg, "marcas_lideres?select=categorias,pedido_minimo"
                           "&decisao_operador=eq.aceito&status_canal=eq.aprovado_ativo"
                           "&pedido_minimo=not.is.null") or []
        for m in rows:
            try:
                pm = float(m.get("pedido_minimo"))
            except (TypeError, ValueError):
                continue
            for cat in form_para_canonicas(m.get("categorias")):
                ant = out.get(cat)
                out[cat] = pm if ant is None else min(ant, pm)
    except Exception as e:
        log(f"[pedido_minimo] mapa por categoria falhou: {type(e).__name__} {str(e)[:70]}")
        return {}
    _PEDIDO_MIN_CAT_CACHE.update(out)
    return dict(out)

def piso_categoria(cfg, cats, fallback=0.0, mapa=None):
    if "on" not in _PISO_SWITCH:
        _PISO_SWITCH["on"] = (get_param(cfg, "scout_piso_por_fornecedor_ativo", "true")
                              or "true").lower() == "true"
    if not _PISO_SWITCH["on"]:
        return fallback
    mapa = pedido_minimo_por_categoria(cfg) if mapa is None else mapa
    pisos = [mapa[c] for c in (cats or set()) if c in mapa]
    return min(pisos) if pisos else fallback

def assinatura_digitalizada(cfg=None, base=None, assets=None):
    import os as _os
    cands = []
    try:
        if base is None:
            base = ""
            if cfg is not None:
                base = ((empresa_propria(cfg, select="pasta_documentos") or {})
                        .get("pasta_documentos") or "")
            base = base or _os.path.join(ROOT, "empresa_docs")
        d = _os.path.join(base, "assinatura")
        if _os.path.isdir(d):
            for n in sorted(_os.listdir(d)):
                if (n.lower().startswith("assinatura")
                        and _os.path.splitext(n)[1].lower() in (".png", ".jpg", ".jpeg", ".webp")):
                    cands.append(_os.path.join(d, n))
    except Exception as e:
        log(f"[assinatura] pasta de documentos ilegível: {type(e).__name__}")
    cands.append(assets or _os.path.join(ROOT, "assets", "assinatura_operador.png"))
    for c in cands:
        try:
            if _os.path.isfile(c):
                return c
        except Exception:
            continue
    return None

def metas_periodos(cfg, empresa_id=None):
    out = {}
    for k in ("meta_diaria", "meta_semanal", "meta_mensal"):
        try:
            if empresa_id:
                v = get_param_emp(cfg, empresa_id, k, None, fallback_global=False)
            else:
                v = get_param(cfg, k, None)
            out[k] = float(v) if v not in (None, "") else 0.0
        except Exception:
            out[k] = 0.0
    return out

def meta_batida(metas, real):
    if metas.get("meta_mensal") and real.get("mes", 0) >= metas["meta_mensal"]:
        return "mes"
    if metas.get("meta_semanal") and real.get("semana", 0) >= metas["meta_semanal"]:
        return "semana"
    if metas.get("meta_diaria") and real.get("dia", 0) >= metas["meta_diaria"]:
        return "dia"
    return None

def meta_diaria_efetiva(cfg, metas=None):
    import calendar, datetime as _dt
    metas = metas or metas_periodos(cfg)
    md = metas.get("meta_diaria") or 0.0
    if md:
        return md
    hoy = _dt.date.today()
    du = sum(1 for d in range(1, calendar.monthrange(hoy.year, hoy.month)[1] + 1)
             if _dt.date(hoy.year, hoy.month, d).weekday() < 5)
    mm = float(get_param(cfg, "meta_mensal", cfg.get("meta_mensal", 20000)) or 20000)
    return mm / max(du, 1)

_TENANT_CACHE = {"ready": None, "ts": 0.0, "propria_id": None}

def tenant_pronto(cfg, force=False):
    now = time.time()
    if not force:
        if _TENANT_CACHE["ready"] is True:
            return True
        if _TENANT_CACHE["ready"] is False and now - _TENANT_CACHE["ts"] < 600:
            return False
    try:
        http_json(f"{_sb_rest(cfg)}/empresa_config?select=perfil&limit=1",
                  headers=sb_headers(cfg), retries=1)
        ready = True
    except Exception:
        ready = False
    _TENANT_CACHE.update(ready=ready, ts=now)
    return ready

def empresa_propria(cfg, select="*"):
    if tenant_pronto(cfg):
        try:
            rows = sb_get(cfg, f"empresa_config?select={select}&perfil=eq.propria&ativo=eq.true&limit=1")
            if rows:
                return rows[0]
        except Exception as e:
            log(f"[empresa] erro lendo propria (caindo no fallback): {str(e)[:80]}")
    try:
        rows = sb_get(cfg, f"empresa_config?select={select}&ativo=eq.true&limit=1")
        return rows[0] if rows else None
    except Exception as e:
        log(f"[empresa] erro lendo empresa_config: {str(e)[:80]}")
        return None

def empresa_propria_id(cfg):
    if _TENANT_CACHE.get("propria_id"):
        return _TENANT_CACHE["propria_id"]
    emp = empresa_propria(cfg, select="id")
    eid = (emp or {}).get("id")
    if eid:
        _TENANT_CACHE["propria_id"] = eid
    return eid

def empresa_por_id(cfg, empresa_id, select="*"):
    if not empresa_id:
        return None
    try:
        rows = sb_get(cfg, f"empresa_config?select={select}&id=eq.{empresa_id}&limit=1") or []
        return rows[0] if rows else None
    except Exception as e:
        log(f"[empresa] erro lendo empresa_por_id {str(empresa_id)[:8]}: {str(e)[:80]}")
        return None

def empresas_operando(cfg):
    prop = empresa_propria(cfg)
    out = [prop] if prop else []
    if not tenant_pronto(cfg):
        return out
    if (get_param(cfg, "gestor_ativo", "false") or "false").lower() != "true":
        return out
    try:
        cli = sb_get(cfg, "empresa_config?select=*&perfil=eq.cliente_gestor&ativo=eq.true"
                          "&order=criado_em.asc") or []
        out.extend(cli)
    except Exception as e:
        log(f"[empresa] erro lendo clientes gestor: {str(e)[:80]}")
    return out

def filtro_empresa_propria(cfg):
    if not tenant_pronto(cfg):
        return ""
    eid = empresa_propria_id(cfg)
    return f"&empresa_id=eq.{eid}" if eid else ""

def opp_e_de_cliente(cfg, oportunidade_id):
    if not oportunidade_id or not tenant_pronto(cfg):
        return False
    try:
        rows = sb_get(cfg, f"oportunidades?id=eq.{oportunidade_id}&select=empresa_id&limit=1") or []
    except Exception:
        return False
    emp_id = rows[0].get("empresa_id") if rows else None
    if not emp_id:
        return False
    emp = empresa_por_id(cfg, emp_id, select="perfil")
    return bool(emp and emp.get("perfil") == "cliente_gestor")

def get_param_emp(cfg, empresa_id, chave, default=None, fallback_global=True):
    if empresa_id and tenant_pronto(cfg):
        try:
            rows = sb_get(cfg, f"parametros_empresa?select=valor&empresa_id=eq.{empresa_id}"
                               f"&chave=eq.{chave}&limit=1")
            if rows:
                return rows[0]["valor"]
        except Exception:
            pass
        if not fallback_global:
            return default
    elif empresa_id and not fallback_global:
        return default
    return get_param(cfg, chave, default)

DEFAULTS_PERFIL_GESTOR = {
    "scout_valor_min": "500",
    "scout_valor_max": "",
    "modalidades_ativas": "dispensa",
    "scout_score_min": "6.0",
    "item_margem_minima_pct": "",
}

def get_param_perfil(cfg, emp, chave, default=None):
    eid = (emp or {}).get("id")
    perfil = (emp or {}).get("perfil") or "propria"
    if perfil == "propria":
        return get_param_emp(cfg, eid, chave, default=default, fallback_global=True)
    v = get_param_emp(cfg, eid, chave, default=None, fallback_global=False)
    if v is not None:
        return v
    v = DEFAULTS_PERFIL_GESTOR.get(chave)
    return v if v is not None else default

def embed_opp_empresa(cfg):
    if not tenant_pronto(cfg) or not empresa_propria_id(cfg):
        return ""
    return ",oportunidades!fk_item_opp!inner(empresa_id)"

def filtro_opp_empresa(cfg):
    if not tenant_pronto(cfg):
        return ""
    eid = empresa_propria_id(cfg)
    return f"&oportunidades.empresa_id=eq.{eid}" if eid else ""

_UPSERT_OPPS_CACHE = {"conflict": None}

def _dedup_conflito(rows, oc, log_fn=None):
    cols = [c.strip() for c in (oc or "").split(",") if c.strip()]
    if not cols:
        return rows, 0
    vistos, out, fundidas = {}, [], 0
    for r in rows:
        k = tuple(r.get(c) for c in cols)
        if any(v is None for v in k):
            out.append(r)
            continue
        if k in vistos:
            vistos[k].update(r)
            fundidas += 1
        else:
            novo = dict(r)
            vistos[k] = novo
            out.append(novo)
    if fundidas and log_fn:
        log_fn(f"[upsert] {fundidas} fila(s) repetiam a chave ({oc}) no mesmo lote — fundidas "
               f"antes do INSERT (o Postgres recusaria o comando inteiro: 21000)")
    return out, fundidas

def sb_upsert_opps(cfg, rows, prefer="resolution=merge-duplicates,return=representation"):
    import urllib.error as _uerr
    variantes = ["pncp_id,empresa_id", "pncp_id"]
    if _UPSERT_OPPS_CACHE["conflict"]:
        variantes = [_UPSERT_OPPS_CACHE["conflict"]]
    ultima = None
    for oc in variantes:
        try:

            _rows, _ = _dedup_conflito(rows, oc, log)
            res = sb_post(cfg, f"oportunidades?on_conflict={oc}", _rows, prefer=prefer)
            _UPSERT_OPPS_CACHE["conflict"] = oc
            return res
        except _uerr.HTTPError as e:
            corpo = ""
            try:
                corpo = e.read().decode("utf-8", "replace")[:300]
            except Exception:
                pass

            if e.code == 400 and ("42P10" in corpo or "no unique or exclusion constraint" in corpo):
                ultima = e
                continue
            raise
    raise ultima if ultima else RuntimeError("sb_upsert_opps: nenhuma variante de on_conflict aceita")

def identidade_empresa(emp):
    if not emp:
        return ""
    partes = []
    if emp.get("razao_social"):
        partes.append(str(emp["razao_social"]))
    if emp.get("cnpj"):
        partes.append(f"CNPJ {emp['cnpj']}")
    if emp.get("tipo_empresa"):
        partes.append(str(emp["tipo_empresa"]))
    loc = "/".join(x for x in [emp.get("municipio") or "", emp.get("uf_sede") or ""] if x)
    if loc:
        partes.append(loc)
    if emp.get("responsavel_legal_nome"):
        partes.append(f"responsável legal: {emp['responsavel_legal_nome']}")
    return " · ".join(partes)

def payload_identidade_remetente(emp):
    emp = emp or {}
    email = emp.get("email_operacional") or emp.get("email")
    razao = emp.get("razao_social")
    cnpj = emp.get("cnpj")
    return {
        "razao_social_operador": razao,
        "cnpj_operador": cnpj,
        "nome_nossa_empresa": razao,
        "cnpj_nossa_empresa": cnpj,
        "empresa_nome": razao,
        "empresa_cnpj": cnpj,
        "empresa_email": email,
        "identidade": identidade_empresa(emp),
        "remetente": {
            "razao_social": razao,
            "cnpj": cnpj,
            "responsavel_legal_nome": emp.get("responsavel_legal_nome"),
            "telefone": emp.get("telefone"),
            "email": email,
        },
    }

def autorizacao_vigente(cfg, opp_id, item_numero=None):
    filtros = []
    if item_numero is not None:
        try:
            filtros.append(f"&item_numero=eq.{int(item_numero)}")
        except (TypeError, ValueError):
            pass
    filtros.append("&item_numero=is.null")
    for f in filtros:
        try:
            rows = sb_get(cfg, f"gestor_autorizacoes?oportunidade_id=eq.{opp_id}"
                               f"&status=eq.vigente{f}"
                               f"&select=*&order=autorizado_em.desc&limit=1") or []
        except Exception:
            return None
        if rows:
            return rows[0]
    return None

DOCS_OBRIGATORIOS = {
    "cartao_cnpj":         {"validade": False, "pregao": True, "dispensa": True},
    "ccmei":               {"validade": False, "pregao": True, "dispensa": True},
    "cnd_estadual":        {"validade": True,  "pregao": True, "dispensa": True},
    "cnd_municipal":       {"validade": True,  "pregao": True, "dispensa": True},
    "inscricao_estadual":  {"validade": False, "pregao": True, "dispensa": True},
    "inscricao_municipal": {"validade": False, "pregao": True, "dispensa": True},
    "cndt":                {"validade": True,  "pregao": True, "dispensa": True},
    "alvara":              {"validade": True,  "pregao": True, "dispensa": False},
}

def documentos_bloqueiam(cfg, empresa_id=None, ate_iso=None):
    scoped_id = empresa_id
    if scoped_id is None and tenant_pronto(cfg):
        scoped_id = empresa_propria_id(cfg)
    try:
        if scoped_id and tenant_pronto(cfg):
            emp = sb_get(cfg, "empresa_config?select=pregoes_ativo,dispensas_ativo"
                              f"&id=eq.{scoped_id}&limit=1")
        else:
            emp = sb_get(cfg, "empresa_config?select=pregoes_ativo,dispensas_ativo&limit=1")
        emp = emp[0] if emp else {}
    except Exception as e:
        log(f"[docs-gate] erro lendo empresa_config: {e}")
        return False, []
    modos = []
    if emp.get("dispensas_ativo"):
        modos.append("dispensa")
    if emp.get("pregoes_ativo"):
        modos.append("pregao")
    if not modos:
        return False, []
    try:
        docs_q = "empresa_documentos?select=tipo_documento,data_vencimento,nome_arquivo"
        if scoped_id and tenant_pronto(cfg):
            docs_q += f"&empresa_id=eq.{scoped_id}"
        docs = sb_get(cfg, docs_q)
    except Exception as e:
        log(f"[docs-gate] erro lendo empresa_documentos: {e}")
        return False, []
    by_tipo = {d.get("tipo_documento"): d for d in (docs or [])}
    agora = dt.datetime.now()
    if ate_iso:

        try:
            _a = dt.datetime.fromisoformat(str(ate_iso).replace("Z", "+00:00")).replace(tzinfo=None)
            agora = max(agora, _a)
        except (ValueError, TypeError):
            pass
    motivos = []
    for tipo, meta in DOCS_OBRIGATORIOS.items():
        if not any(meta.get(m) for m in modos):
            continue
        d = by_tipo.get(tipo)
        tem_arquivo = bool(d and d.get("nome_arquivo"))
        if not tem_arquivo:
            motivos.append(f"{tipo}:faltante")
            continue
        if meta["validade"]:
            dv = (d.get("data_vencimento") or "")[:10]
            if dv:
                try:
                    _vd = dt.date.fromisoformat(dv)
                    _venc = dt.datetime(_vd.year, _vd.month, _vd.day)
                    if (_venc - agora).days < 0:
                        motivos.append(f"{tipo}:vencido")
                except ValueError:
                    pass

    return (len(motivos) > 0), motivos

def pode_operar_empresa(cfg, emp=None):
    if (get_param(cfg, "operacoes_ativas", "false") or "").lower() == "false":
        return False, "operacoes_ativas=false"
    if emp and emp.get("perfil") == "cliente_gestor":
        if (get_param(cfg, "gestor_ativo", "false") or "false").lower() != "true":
            return False, "gestor_ativo=false"
        eid = emp.get("id")
        _doc_bloq, _doc_motivos = documentos_bloqueiam(cfg, empresa_id=eid)
        if _doc_bloq:
            return False, f"documentos vencidos: {', '.join(_doc_motivos)}"
        b = meta_batida(metas_periodos(cfg, empresa_id=eid),
                        realizado_periodos(cfg, empresa_id=eid))
        if b in ("mes", "semana"):
            return False, f"meta {b} cumplida"
        return True, None

    _doc_bloq, _doc_motivos = documentos_bloqueiam(cfg)
    if _doc_bloq:
        return False, f"documentos vencidos: {', '.join(_doc_motivos)}"
    metas = metas_periodos(cfg)
    real = realizado_periodos(cfg)
    b = meta_batida(metas, real)
    if b in ("mes", "semana"):
        return False, f"meta {b} cumplida"
    saldo = float(get_param(cfg, "saldo_disponivel", "0") or 0)
    md = meta_diaria_efetiva(cfg, metas)
    if saldo < md:
        return False, f"capital {saldo:.0f} < meta diaria {md:.0f}"
    return True, None

def sistema_pode_operar(cfg):
    return pode_operar_empresa(cfg, None)

def cancelar_fila(cfg, motivo="meta cumplida"):
    tempranas = "status=in.(detectada,analisada,fornecedor_ok,lance_aprovado)"
    try:

        res = sb_patch(cfg, f"oportunidades?{tempranas}", {"status": "cancelada_meta"},
                       retornar=True)
        n = len(res) if isinstance(res, list) else 0
        log(f"[cancelar_fila] {n} oportunidades canceladas ({motivo})")
        return n
    except Exception as e:
        log(f"[cancelar_fila] error: {e}")
        return 0

def _sanear_botones_telegram(botones):
    hosts_locais = ("localhost", "127.0.0.1", "0.0.0.0", "::1", "[::1]")
    fora, out = [], []
    for fila in (botones or []):
        nova = []
        for b in (fila or []):
            u = (b or {}).get("url")
            if not u:
                nova.append(b)
                continue
            ok = False
            if u.startswith("tg://"):
                ok = True
            elif u.startswith(("http://", "https://")):
                host = u.split("//", 1)[1].split("/", 1)[0].split(":")[0].lower()
                ok = bool(host) and "." in host and host not in hosts_locais
            if ok:
                nova.append(b)
            elif u not in fora:
                fora.append(u)
        if nova:
            out.append(nova)
    return out, fora

def _titulo_de_html(texto):
    import re as _re
    t = _re.sub(r"<[^>]+>", "", (texto or "").strip()).strip()
    linha = next((l.strip() for l in t.splitlines() if l.strip()), "Aviso do sistema")
    return linha[:180]

def telegram(cfg, texto, botones=None, nivel="info", fonte=None, acao=False):

    if texto and ("%0A" in texto or "%0D" in texto or "%0a" in texto or "%0d" in texto):
        texto = (texto.replace("%0D%0A", "\n").replace("%0d%0a", "\n")
                      .replace("%0A", "\n").replace("%0a", "\n")
                      .replace("%0D", "\n").replace("%0d", "\n"))

    if fonte:
        try:
            _rows = sb_get(cfg, "parametros_sistema?select=valor&chave=eq."
                                "telegram_fontes_silenciadas&limit=1")
            _sil = {s.strip().lower() for s in ((_rows[0]["valor"] if _rows else "") or "").split(",")
                    if s.strip()}
            if str(fonte).strip().lower() in _sil:
                log(f"[telegram] supprimido (fonte='{fonte}' silenciada por Operador): {texto[:80]}")
                return True
        except Exception:
            pass

    if not botones and not acao:
        try:
            _rows = sb_get(cfg, "parametros_sistema?select=valor&chave=eq."
                                "telegram_solo_acao&limit=1")
            _so_acao = (_rows[0]["valor"] if _rows else "true").strip().lower() in ("true", "1", "yes")
        except Exception:
            _so_acao = True
        if _so_acao:
            log(f"[telegram] → /notificacoes (não exige ação de Operador): {texto[:80]}")
            try:
                sb_post(cfg, "notificacoes", [{
                    "tipo": "informativo",
                    "titulo": _titulo_de_html(texto),
                    "corpo": texto[:4000],
                    "lida": False,

                    "metadata": {"nivel": nivel, "fonte": fonte,
                                 "telegram_resultado": "suprimido_sem_acao",
                                 "telegram_enviado_em": dt.datetime.now(dt.timezone.utc)
                                 .isoformat().replace("+00:00", "Z")},
                }], prefer="return=minimal")
            except Exception as _e:
                log(f"[telegram] não gravei em notificacoes: {type(_e).__name__}")
            return True

    import hashlib
    import json as _json
    import os as _os_dd
    from pathlib import Path as _Path
    try:
        _cache_path = _Path(__file__).parent.parent / "automacao" / ".telegram_dedup_cache.json"
        _cache_path.parent.mkdir(parents=True, exist_ok=True)
        msg_hash = hashlib.md5(f"{nivel}|{texto[:500]}".encode("utf-8")).hexdigest()[:16]
        now_ts = dt.datetime.now(dt.timezone.utc).timestamp()
        cache = {}
        if _cache_path.exists():
            try:
                cache = _json.loads(_cache_path.read_text(encoding="utf-8"))
            except Exception:
                cache = {}

        cache = {k: v for k, v in cache.items() if (now_ts - v) < 600}
        if msg_hash in cache and (now_ts - cache[msg_hash]) < 60:
            log(f"[telegram] DEDUP — mesmo msg em <60s, skip: {texto[:60]}")
            return True
        cache[msg_hash] = now_ts
        _cache_path.write_text(_json.dumps(cache), encoding="utf-8")
    except Exception as _de:

        log(f"[telegram] dedup cache erro (continuando): {_de}")

    if nivel != "critico":
        try:
            rows = sb_get(cfg, "parametros_sistema?select=valor&chave=eq.telegram_solo_critico&limit=1")
            solo_crit = (rows[0]["valor"] if rows else "true").lower() in ("true", "1", "yes")
            if solo_crit:
                log(f"[telegram] supprimido (nivel=info, solo_critico=on): {texto[:80]}")
                return True
        except Exception:
            pass

    import os as _os
    import re as _re
    if nivel != "raw" and not _os.environ.get("LICITACAO_TG_RAW"):
        _tags = ("<b>", "<i>", "<u>", "<s>", "<code>", "<pre>", "<a ")
        _n_tags = sum(texto.count(t) for t in _tags)
        _emojis_cnt = sum(1 for c in texto if ord(c) > 0x2600)
        _n_bullets = texto.count("\n- ") + texto.count("\n• ") + texto.count("\n* ")
        _n_cnpj = len(_re.findall(r"\d{14}", texto)) + len(_re.findall(r"\d{8}[-/]\d-\d{6}", texto))

        motivo_bloqueio = None
        if _n_tags == 0 and _emojis_cnt == 0:
            motivo_bloqueio = "sem HTML/emoji"
        elif len(texto) > 300 and _n_tags < 2:
            motivo_bloqueio = f"msg {len(texto)} chars com apenas {_n_tags} tags HTML (mínimo 2)"
        elif _n_bullets > 4 and _n_tags < 3:
            motivo_bloqueio = f"{_n_bullets} bullets sem formato HTML rico ({_n_tags} tags)"
        elif _n_cnpj > 3:
            motivo_bloqueio = f"{_n_cnpj} CNPJs/pncp_ids — use tabla notificacoes, não Telegram"

        if motivo_bloqueio:
            log(f"[telegram] BLOQUEADO ({motivo_bloqueio}): {texto[:120]!r}")

            try:
                sb_post(cfg, "notificacoes", [{
                    "tipo": "informativo",
                    "titulo": f"Telegram bloqueado: {motivo_bloqueio}",
                    "corpo": texto[:2000],
                    "lida": False,
                }])
            except Exception:
                pass
            return False

    tok = cfg.get("telegram", {}).get("bot_token", "")
    chat = cfg.get("telegram", {}).get("chat_id_admin", "")
    if not tok or not chat:
        log("[telegram] no configurado — salto envío"); return False

    if botones:
        botones, urls_fora = _sanear_botones_telegram(botones)
        if urls_fora:
            texto += "\n\n🔗 <code>" + "</code>\n🔗 <code>".join(urls_fora) + "</code>"

    params = {"chat_id": chat, "text": texto, "parse_mode": "HTML"}
    if botones:
        params["reply_markup"] = json.dumps({"inline_keyboard": botones})
    data = urllib.parse.urlencode(params).encode()
    _url = f"https://api.telegram.org/bot{tok}/sendMessage"

    _erro = None
    for _i in range(3):
        try:
            urllib.request.urlopen(urllib.request.Request(_url, data=data), timeout=15)
            if _i:
                log(f"[telegram] enviado à {_i + 1}.ª tentativa")
            return True
        except urllib.error.HTTPError as e:
            corpo = ""
            try:
                corpo = e.read().decode("utf-8", "replace")[:200]
            except Exception:
                pass
            log(f"[telegram] HTTP {e.code}: {corpo or e}")
            if e.code < 500:
                return False
            _erro = e
        except Exception as e:
            log(f"[telegram] falha de rede ({_i + 1}/3): {type(e).__name__} {str(e)[:90]}")
            _erro = e
        if _i < 2:
            time.sleep(2 * (_i + 1))
    log(f"[telegram] DESISTO apos 3 tentativas: {_erro}")
    return False

def criar_decisao_telegram(cfg, pergunta_html, opcoes, *, origem,
                           oportunidade_id=None, contexto=None, critico=True):
    if not opcoes:
        log("[criar_decisao_telegram] sin opciones — abortado"); return None
    try:
        row = sb_post(cfg, "ceo_decisoes", [{
            "origem": origem,
            "pergunta": pergunta_html,
            "opcoes_jsonb": opcoes,
            "contexto_jsonb": contexto or {},
            "oportunidade_id": oportunidade_id,
            "status": "pendente",
        }], prefer="return=representation")
        dec_id = (row[0]["id"] if isinstance(row, list) and row else None)
    except Exception as e:
        log(f"[criar_decisao_telegram] erro INSERT ceo_decisoes: {e}"); return None
    if not dec_id:
        log("[criar_decisao_telegram] sin id devuelto — abortado"); return None

    botones = [[{"text": str(o.get("label", o.get("key", "?")))[:40],
                 "callback_data": f"decidir:{dec_id}:{o['key']}"}]
               for o in opcoes if o.get("key")]
    telegram(cfg, pergunta_html, botones=botones,
             nivel="critico" if critico else "info")
    return dec_id

def telegram_preview_mensagem(cfg, *, titulo, canal_destinatario, marca_nome,
                                tipo_canal, destino_endereco, subject, corpo,
                                followup_id, numero_tentativa=1):
    import html as _html_mod
    icon = '📧' if tipo_canal.lower() == 'email' else '💬'

    corpo_txt = corpo or ''

    import re as _re
    corpo_txt = _re.sub(r'<br\s*/?>', '\n', corpo_txt, flags=_re.IGNORECASE)
    corpo_txt = _re.sub(r'</p\s*>', '\n\n', corpo_txt, flags=_re.IGNORECASE)
    corpo_txt = _re.sub(r'<[^>]+>', '', corpo_txt)
    corpo_txt = _html_mod.unescape(corpo_txt).strip()

    if len(corpo_txt) > 3500:
        corpo_txt = corpo_txt[:3450] + '\n\n[…mensagem truncada — abra /followups na web para ver completa]'

    header = (
        f"{titulo}\n"
        f"📦 <b>Marca:</b> {marca_nome}\n"
        f"{icon} <b>Enviar via:</b> {tipo_canal} → <code>{destino_endereco}</code>"
    )
    if subject:
        header += f"\n📝 <b>Assunto:</b> {subject}"
    header += f"\n🔢 <b>Tentativa:</b> #{numero_tentativa}"

    corpo_html = (corpo_txt
                  .replace('&', '&amp;')
                  .replace('<', '&lt;')
                  .replace('>', '&gt;'))

    msg = (
        f"{header}\n\n"
        f"<b>📨 Mensagem proposta:</b>\n"
        f"<pre>{corpo_html}</pre>"
    )

    botones = None
    if followup_id:
        botones = [[
            {"text": "✅ Aprovar e enviar", "callback_data": f"fup_aprovar:{followup_id}"},
            {"text": "✏️ Editar",            "callback_data": f"fup_editar:{followup_id}"},
            {"text": "❌ Cancelar",          "callback_data": f"fup_rechazar:{followup_id}"},
        ]]

    telegram(cfg, msg, botones=botones, nivel="critico")

def adicionar_descarte_cache(cfg, pncp_id, motivo, status_final=None, agente=None):
    if not pncp_id or not motivo:
        return
    try:
        sb_post(cfg, "oportunidades_descartadas_cache?on_conflict=pncp_id", [{
            "pncp_id": pncp_id,
            "motivo": motivo,
            "status_final": status_final,
            "agente_descartou": agente,
        }], prefer="resolution=ignore-duplicates,return=minimal")
    except Exception as e:
        log(f"[cache] erro insertando descarte: {type(e).__name__} {str(e)[:80]}")

def limpar_descarte_cache(cfg, motivo="manual"):
    try:
        url = f"{_sb_rest(cfg)}/oportunidades_descartadas_cache?pncp_id=neq.x"
        headers = sb_headers(cfg)
        headers["Prefer"] = "return=minimal"
        req = urllib.request.Request(url, method="DELETE", headers=headers)
        with urllib.request.urlopen(req, timeout=15) as r:
            log(f"[cache] descartes limpos (motivo={motivo}) HTTP {r.status}")
    except Exception as e:
        log(f"[cache] limpar falhou: {type(e).__name__} {str(e)[:80]}")

def _paperclip_api_key():
    import os as _os
    k = _os.environ.get("PAPERCLIP_API_KEY")
    if k: return k
    env_path = _os.path.join(ROOT, "webapp", ".env.local")
    try:
        with open(env_path, encoding="utf-8") as _f:
            for line in _f:
                if line.startswith("PAPERCLIP_API_KEY="):
                    return line.split("=", 1)[1].strip().strip('"').strip("'")
    except Exception:
        return None
    return None

def aplicar_diretivas(cfg, agente_nome):
    try:

        ts = urllib.parse.quote(_now_iso(), safe='')
        rows = sb_get(cfg, f"diretivas_agentes?agente_alvo=eq.{agente_nome}&ativo=eq.true"
                           f"&or=(expira_em.is.null,expira_em.gt.{ts})"
                           f"&select=diretiva,valor,origem_aprendizado_id,expira_em") or []
    except Exception as e:

        log(f"[diretivas] {agente_nome}: skip ({type(e).__name__})")
        return {}
    out = {}
    for r in rows:
        chave = r.get("diretiva")
        if chave:
            out[chave] = r.get("valor") or {}
    if out:
        log(f"[diretivas] {agente_nome}: {len(out)} ativas → {list(out.keys())[:5]}")
    return out

def _now_iso():
    return dt.datetime.now(dt.timezone.utc).isoformat()

PNCP_TZ = dt.timezone(dt.timedelta(hours=-3))

def pncp_dt_utc(x):
    if x is None or x == "":
        return None
    try:
        d = x if isinstance(x, dt.datetime) else dt.datetime.fromisoformat(
            str(x).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=PNCP_TZ)
    return d.astimezone(dt.timezone.utc).isoformat()

ROTULOS_ATRIBUTO = frozenset({
    "características", "caracteristicas", "adicionais", "adicional", "aplicação", "aplicacao",
    "referência", "referencia", "dimensões", "dimensoes", "composição", "composicao",
    "apresentação", "apresentacao", "especificação", "especificacao", "descrição", "descricao",
    "finalidade", "acabamento", "medidas", "unidade", "embalagem",

    "gramatura", "material", "funcionamento", "capacidade", "comprimento", "largura",
    "altura", "espessura", "formato", "aspecto", "físico", "fisico", "tamanho",

    "tipo", "modelo", "cor", "quantidade", "número", "numero",
})

RE_CORTE_CABECA = r"[;(]|,(?!\d)"

PATTERNS_SRP = (
    "registro de preços", "registro de precos",
    "sistema de registro de preços", "sistema de registro de precos",
    "ata de registro", "ata de registro de preços",
    "adesão a ata", "adesao a ata",
    "carona em ata", "carona em registro",
    " srp ", " srp.", "(srp)",
)

def objeto_eh_srp(texto) -> bool:
    return any(p in (texto or "").lower() for p in PATTERNS_SRP)

DISPUTA_DURACAO_MIN_H = 6.0
DISPUTA_DURACAO_MAX_H = 10.0

def calcular_encerramento_disputa(prazo, duracao_horas=None, horario_fim=None):
    ini_iso = pncp_dt_utc(prazo)
    if not ini_iso:
        return None, None, None
    ini = dt.datetime.fromisoformat(ini_iso)
    if horario_fim:
        try:
            hh, mm = str(horario_fim).strip().replace("h", ":").split(":")[:2]
            ini_brt = ini.astimezone(PNCP_TZ)
            fim_brt = ini_brt.replace(hour=int(hh), minute=int(mm or 0), second=0, microsecond=0)
            if fim_brt <= ini_brt:
                fim_brt += dt.timedelta(days=1)
            dur = (fim_brt - ini_brt).total_seconds() / 3600.0
            if DISPUTA_DURACAO_MIN_H <= dur <= DISPUTA_DURACAO_MAX_H:
                return fim_brt.astimezone(dt.timezone.utc).isoformat(), "edital", round(dur, 2)
        except (TypeError, ValueError):
            pass
    try:
        dur = float(duracao_horas) if duracao_horas is not None else None
    except (TypeError, ValueError):
        dur = None

    if dur is not None and DISPUTA_DURACAO_MIN_H <= dur <= DISPUTA_DURACAO_MAX_H:
        return (ini + dt.timedelta(hours=dur)).isoformat(), "edital", round(dur, 2)
    return ((ini + dt.timedelta(hours=DISPUTA_DURACAO_MIN_H)).isoformat(),
            "estimado_min_legal", None)

def calcular_fase_atual(data_abertura_proposta, prazo_encerramento):
    def _parse(x):
        if x is None:
            return None

        if isinstance(x, dt.datetime):
            return x.replace(tzinfo=PNCP_TZ).astimezone(dt.timezone.utc) if x.tzinfo is None else x
        try:
            d = dt.datetime.fromisoformat(str(x).replace("Z", "+00:00"))
            return (d.replace(tzinfo=PNCP_TZ).astimezone(dt.timezone.utc)
                    if d.tzinfo is None else d)
        except Exception:
            return None

    now = dt.datetime.now(dt.timezone.utc)
    prazo_dt = _parse(prazo_encerramento)
    ab_dt = _parse(data_abertura_proposta)

    if not prazo_dt:
        return "desconhecida"
    if now >= prazo_dt:
        return "encerrada"
    if not ab_dt:

        return "em_propostas"
    if now < ab_dt:
        return "aguardando_abertura"
    return "em_propostas"

def aplicar_overrides_params(cfg, agente_nome, params_locais):
    diretivas = aplicar_diretivas(cfg, agente_nome)
    out = dict(params_locais)
    for chave, valor in diretivas.items():
        if isinstance(valor, dict) and valor.get("tipo") == "param_override":
            override_params = valor.get("params") or {}
            for k, v in override_params.items():
                if k in out:
                    try:

                        original = out[k]
                        if isinstance(original, float):
                            out[k] = float(v)
                        elif isinstance(original, int):
                            out[k] = int(float(v))
                        else:
                            out[k] = v
                    except (TypeError, ValueError):
                        out[k] = v
    return out

def wake_agent(cfg, agent_name):
    if (get_param(cfg, "cascade_wake_ativo", "true") or "true").lower() != "true":
        return

    agent_id = get_param(cfg, f"paperclip_agent_{agent_name}") \
        or get_param(cfg, f"paperclip_agent_{agent_name.replace('-', '_')}")
    if not agent_id:
        log(f"[wake] sem agent_id para '{agent_name}' em parametros_sistema"); return
    api_key = _paperclip_api_key()
    if not api_key:
        log("[wake] PAPERCLIP_API_KEY não disponível"); return
    base = get_param(cfg, "paperclip_base_url", "http://localhost:3100") or "http://localhost:3100"
    url = f"{base}/api/agents/{agent_id}/wakeup"
    try:
        req = urllib.request.Request(url, data=b"{}", method="POST",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=5) as r:
            if 200 <= r.status < 300:
                log(f"[wake] '{agent_name}' acordado (HTTP {r.status})")
            else:
                log(f"[wake] '{agent_name}' HTTP {r.status}")
    except Exception as e:
        log(f"[wake] '{agent_name}' falhou: {type(e).__name__} {str(e)[:80]}")

_DEEPSEEK_CALL_N = 0

USO_DEEPSEEK_LOG = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "data", "deepseek_uso.jsonl")

def _registrar_uso_deepseek(task, resultado, bytes_entrada, ctx=None):
    global _USO_PURGADO
    try:
        meta = (resultado or {}).get("_meta") or {}
        linha = {"ts": dt.datetime.now(dt.timezone.utc).isoformat(), "task": task,
                 "tokens": meta.get("tokens"), "modelo": meta.get("model"),

                 "provider": meta.get("provider") or "deepseek",
                 "fallback_de": meta.get("fallback_de"),
                 "bytes_entrada": bytes_entrada, "ok": bool(meta.get("ok")),

                 "ctx": (str(ctx)[:120] if ctx else None)}
        os.makedirs(os.path.dirname(USO_DEEPSEEK_LOG), exist_ok=True)
        if not _USO_PURGADO and os.path.exists(USO_DEEPSEEK_LOG):
            _USO_PURGADO = True
            corte = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=30)).isoformat()
            try:
                with open(USO_DEEPSEEK_LOG, encoding="utf-8") as f:
                    vivas = [l for l in f if l.strip() and json.loads(l).get("ts", "") >= corte]
                with open(USO_DEEPSEEK_LOG + ".tmp", "w", encoding="utf-8") as f:
                    f.writelines(vivas)
                os.replace(USO_DEEPSEEK_LOG + ".tmp", USO_DEEPSEEK_LOG)
            except Exception:
                pass
        with open(USO_DEEPSEEK_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(linha, ensure_ascii=False) + "\n")
    except Exception:
        pass

_USO_PURGADO = False

def chamadas_hoje(task):
    try:
        if not os.path.exists(USO_DEEPSEEK_LOG):
            return 0
        hoje = dt.datetime.now(dt.timezone.utc).date().isoformat()
        n = 0
        with open(USO_DEEPSEEK_LOG, encoding="utf-8") as f:
            for linha in f:
                if not linha.strip():
                    continue
                try:
                    r = json.loads(linha)
                except ValueError:
                    continue
                if r.get("task") == task and str(r.get("ts") or "")[:10] == hoje:
                    n += 1
        return n
    except Exception:
        return 0

def relatorio_uso_deepseek(dias=7):
    if not os.path.exists(USO_DEEPSEEK_LOG):
        return ("Sem registo de uso ainda (`scripts/data/deepseek_uso.jsonl`). "
                "Ele começa a encher na próxima chamada a DeepSeek.")
    corte = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=dias)).isoformat()
    por_task, por_dia, por_prov = {}, {}, {}
    with open(USO_DEEPSEEK_LOG, encoding="utf-8") as f:
        for l in f:
            try:
                r = json.loads(l)
            except Exception:
                continue
            if r.get("ts", "") < corte:
                continue
            t = por_task.setdefault(r.get("task") or "?", {"n": 0, "tok": 0, "bytes": 0})
            t["n"] += 1
            t["tok"] += int(r.get("tokens") or 0)
            t["bytes"] += int(r.get("bytes_entrada") or 0)
            d = por_dia.setdefault(r.get("ts", "")[:10], {"n": 0, "tok": 0})
            d["n"] += 1
            d["tok"] += int(r.get("tokens") or 0)

            p = por_prov.setdefault(r.get("provider") or "deepseek", {"n": 0, "tok": 0})
            p["n"] += 1
            p["tok"] += int(r.get("tokens") or 0)
    if not por_task:
        return f"Sem chamadas registadas nos últimos {dias} dias."
    out = [f"USO DEEPSEEK — últimos {dias} dias", "",
           f"{'task':34s} {'chamadas':>9s} {'tokens':>10s} {'tok/chamada':>12s} {'MB enviados':>12s}"]
    for k, v in sorted(por_task.items(), key=lambda x: -x[1]["tok"]):
        out.append(f"{k:34s} {v['n']:9d} {v['tok']:10,d} {(v['tok'] // max(v['n'], 1)):12,d} "
                   f"{v['bytes'] / 1_048_576:12.2f}")
    tot_n = sum(v["n"] for v in por_task.values())
    tot_t = sum(v["tok"] for v in por_task.values())
    out += ["", f"TOTAL: {tot_n:,} chamadas · {tot_t:,} tokens", "", "por provedor:"]
    for p in sorted(por_prov, key=lambda x: -por_prov[x]["n"]):
        pct = 100.0 * por_prov[p]["n"] / max(tot_n, 1)
        out.append(f"   {p:12s}: {por_prov[p]['n']:5d} chamadas ({pct:4.1f}%) · "
                   f"{por_prov[p]['tok']:10,d} tokens")
    out += ["", "por dia:"]
    for d in sorted(por_dia):
        out.append(f"   {d}: {por_dia[d]['n']:5d} chamadas · {por_dia[d]['tok']:10,d} tokens")
    return "\n".join(out)

_DS_SEM_SALDO_MARCAS = ("insufficient balance", "error code: 402", "'code': 402", '"code": 402')
_DS_ALERTA_PATH = os.path.join(ROOT, "automacao", ".deepseek_alerta.json")
_DS_ALERTA_COOLDOWN_H = 6

def deepseek_falhou(resultado):
    if not isinstance(resultado, dict):
        return True
    if resultado.get("error"):
        return True
    return (resultado.get("_meta") or {}).get("ok") is False

def deepseek_sem_saldo(resultado):
    try:
        txt = json.dumps(resultado, ensure_ascii=False, default=str).lower()
    except Exception:
        txt = str(resultado).lower()
    return any(m in txt for m in _DS_SEM_SALDO_MARCAS)

def avisar_deepseek_indisponivel(cfg, contexto, resultado=None, detalhe="", modo=None):
    degradado = (modo == "degradado")
    sem_saldo = (not degradado) and (deepseek_sem_saldo(resultado) if resultado is not None else False)
    chave = "degradado" if degradado else ("sem_saldo" if sem_saldo else "falha")
    agora = dt.datetime.now(dt.timezone.utc).timestamp()
    try:
        os.makedirs(os.path.dirname(_DS_ALERTA_PATH), exist_ok=True)
        estado = {}
        if os.path.exists(_DS_ALERTA_PATH):
            with open(_DS_ALERTA_PATH, encoding="utf-8") as f:
                estado = json.load(f)
        if agora - float(estado.get(chave) or 0) < _DS_ALERTA_COOLDOWN_H * 3600:
            log(f"[deepseek] {chave} em {contexto} — alerta já enviado nas últimas "
                f"{_DS_ALERTA_COOLDOWN_H}h, não repito")
            return False
        estado[chave] = agora
        with open(_DS_ALERTA_PATH, "w", encoding="utf-8") as f:
            json.dump(estado, f)
    except Exception as e:
        log(f"[deepseek] cache de alerta falhou ({type(e).__name__}) — aviso à mesma")

    _url_recarga = get_param(cfg, "llm_recarga_url", "platform.deepseek.com")
    if degradado:
        texto = (f"🟡 <b>DeepSeek sem saldo — a correr em modo degradado</b>\n\n"
                 f"Falhou em <b>{contexto}</b> e o <b>modelo grátis assumiu</b> as tarefas de "
                 f"volume, por isso <b>o pipeline não parou</b>.\n\n"
                 f"⚠️ O que continua PARADO até recarregares: jurídico, fiscal e tudo o que usa "
                 f"RAG — essas nunca vão a um modelo grátis, de propósito.\n\n"
                 f"👉 Recarregar em <b>{_url_recarga}</b>.")
    elif sem_saldo:
        texto = (f"🔴 <b>DeepSeek sem saldo</b>\n\n"
                 f"A API respondeu <code>402 Insufficient Balance</code> em <b>{contexto}</b>.\n\n"
                 f"⚠️ Enquanto não houver crédito, o sistema <b>não aprova oportunidades novas</b> "
                 f"e as que estão em <b>analisada</b> ficam à espera.\n\n"
                 f"👉 Recarregar em <b>{_url_recarga}</b>. Assim que houver saldo, "
                 f"os agentes retomam sozinhos — nada se perde.")
    else:
        texto = (f"🔴 <b>DeepSeek indisponível</b>\n\n"
                 f"Falhou em <b>{contexto}</b>: <code>{(detalhe or 'sem detalhe')[:180]}</code>\n\n"
                 f"⚠️ As análises ficam <b>pendentes</b> (não foram reprovadas). "
                 f"Retomam sozinhas quando a API voltar.")
    try:
        telegram(cfg, texto, nivel="critico", acao=True)
        return True
    except Exception as e:
        log(f"[deepseek] não consegui avisar por Telegram: {type(e).__name__}")
        return False

def call_deepseek(task, payload_dict, rag_query=None, timeout=300, ctx=None):

    if not isinstance(task, str):
        raise TypeError(
            "call_deepseek(task, payload_dict, ...): o 1.º argumento tem de ser o NOME da task "
            f"(str), veio {type(task).__name__}. Parece a chamada invertida `call_deepseek(cfg, "
            "task, payload)` — tirar o `cfg`."
        )
    os.makedirs(os.path.join(ROOT, "tmp"), exist_ok=True)

    global _DEEPSEEK_CALL_N
    _DEEPSEEK_CALL_N += 1
    uid = f"{os.getpid()}_{_DEEPSEEK_CALL_N}_{time.time_ns()}"
    tmp_in = os.path.join(ROOT, "tmp", f"{task}_{uid}_in.json")
    tmp_out = os.path.join(ROOT, "tmp", f"{task}_{uid}_out.json")
    try:
        with open(tmp_in, "w", encoding="utf-8") as f:
            json.dump(payload_dict, f, ensure_ascii=False)
        cmd = [sys.executable, os.path.join(ROOT, "scripts", "deepseek_executor.py"),
               "--task", task, "--data", tmp_in, "--output", tmp_out]
        if rag_query:
            cmd += ["--rag-query", rag_query]

        _cflags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            encoding="utf-8", errors="replace",
            **({"creationflags": _cflags} if _cflags else {}),
        )
        try:
            stdout, stderr = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            proc.kill()
            try:
                stdout, stderr = proc.communicate(timeout=10)
            except subprocess.TimeoutExpired:
                stdout, stderr = "", ""
            log(f"[deepseek] task={task} timeout após {timeout}s — processo morto")
            return None
        rc = proc.returncode
        if rc != 0:
            log(f"[deepseek] task={task} rc={rc}: {(stderr or '')[:500]}")

            _err = None
            try:
                with open(tmp_out, encoding="utf-8") as f:
                    _err = json.load(f)
            except Exception:
                _err = {"error": (stdout or stderr or "")[:400]}
            try:
                avisar_deepseek_indisponivel(load_config(), f"task <code>{task}</code>",
                                             resultado=_err,
                                             detalhe=str((_err or {}).get("details")
                                                         or (_err or {}).get("error") or "")[:180])
            except Exception as _ae:
                log(f"[deepseek] alerta não enviado: {type(_ae).__name__}")
            return None
        try:
            with open(tmp_out, encoding="utf-8") as f:
                _r = json.load(f)
            _registrar_uso_deepseek(task, _r, os.path.getsize(tmp_in) if os.path.exists(tmp_in) else 0,
                                    ctx=ctx)

            if (_r.get("_meta") or {}).get("fallback_de") == "deepseek_402":
                try:
                    avisar_deepseek_indisponivel(load_config(), f"task <code>{task}</code>",
                                                 modo="degradado")
                except Exception as _de:
                    log(f"[deepseek] aviso de modo degradado não enviado: {type(_de).__name__}")
            return _r
        except Exception as e:
            log(f"[deepseek] no pude leer salida: {e}"); return None
    finally:
        for _p in (tmp_in, tmp_out):
            try:
                os.remove(_p)
            except OSError:
                pass

if __name__ == "__main__":

    if "--uso-deepseek" in sys.argv:
        try:
            _d = int(sys.argv[sys.argv.index("--uso-deepseek") + 1])
        except (IndexError, ValueError):
            _d = 7
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass
        print(relatorio_uso_deepseek(_d))
