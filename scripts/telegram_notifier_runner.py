import datetime as dt
import os
import sys

from agente_utils import (get_param, load_config, log, sb_get, sb_patch, telegram)

def _p_int(cfg, key, default):
    v = get_param(cfg, key, str(default))
    try: return int(v)
    except: return default

def _p_bool(cfg, key, default):
    v = get_param(cfg, key, "true" if default else "false")
    return str(v).strip().lower() in ("true", "1", "yes", "sim", "y", "t")

def _nivel_de(notif: dict) -> str:
    meta = notif.get("metadata") or {}
    n = str(meta.get("nivel") or "").strip().lower()
    if n in ("critico", "info", "alerta"):
        return n
    sev = str(meta.get("severidade") or "").strip().lower()
    if sev in ("alta", "critica", "critico"):
        return "critico"
    if sev in ("media", "baixa"):
        return "info"
    return "info"

def _requer_acao(notif: dict) -> bool:
    meta = notif.get("metadata") or {}
    return bool(meta.get("requer_acao"))

def _marcar_despacho(cfg, notif: dict, resultado: str, erro=None) -> None:
    meta = dict(notif.get("metadata") or {})
    meta["telegram_resultado"] = resultado
    if resultado in ("enviado", "suprimido", "erro"):
        meta["telegram_enviado_em"] = dt.datetime.now(dt.timezone.utc).isoformat() + "Z"
    if erro:
        meta["telegram_tentativas"] = int(meta.get("telegram_tentativas") or 0) + 1
        meta["telegram_ultimo_erro"] = str(erro)[:300]
    try:
        sb_patch(cfg, f"notificacoes?id=eq.{notif['id']}", {"metadata": meta})
    except Exception as e:
        log(f"  ⚠ falha gravar metadata despacho notif {notif.get('id')}: {e}")

def _formatear_html(notif: dict) -> str:
    titulo = notif.get("titulo") or ""
    msg = notif.get("corpo") or ""
    nivel = _nivel_de(notif)
    tipo = notif.get("tipo") or ""

    emoji_por_nivel = {
        "critico": "🚨",
        "info": "ℹ️",
        "alerta": "⚠️",
    }
    emoji_por_tipo = {
        "variacao_aceita_oportunidade": "⚡",
        "lance_nao_competitivo": "📉",
        "lance_competir_incumbente": "🎯",
        "reputacao_queda_vermelho": "🔴",
        "reputacao_subida_verde": "🟢",
        "distribuidor_validado": "✅",
        "fornecedor_responder": "💬",
        "entrega_atraso": "⏰",
    }
    emoji = emoji_por_tipo.get(tipo) or emoji_por_nivel.get(nivel, "📌")

    out = f"{emoji} <b>{titulo}</b>\n\n"
    if msg:
        out += f"{msg}\n"

    if notif.get("oportunidade_id"):
        webapp_url = get_param(cfg=None, key="webapp_url", default="http://localhost:3000") or "http://localhost:3000"
        out += f"\n<a href=\"{webapp_url}/opp/{notif['oportunidade_id']}\">Abrir oportunidade</a>"
    elif notif.get("distribuidor_id"):
        webapp_url = get_param(cfg=None, key="webapp_url", default="http://localhost:3000") or "http://localhost:3000"
        out += f"\n<a href=\"{webapp_url}/distribuidores-autorizados\">Ver distribuidor</a>"
    return out

def main():
    cfg = load_config()
    if not _p_bool(cfg, "telegram_notifier_ativo", True):
        log("ABORT: telegram_notifier_ativo=false")
        return 0

    lookback_horas = _p_int(cfg, "telegram_notifier_lookback_horas", 24)
    max_por_run = _p_int(cfg, "telegram_notifier_max_por_run", 20)
    desde = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=lookback_horas)).strftime("%Y-%m-%dT%H:%M:%S.%f") + "Z"

    try:
        rows = sb_get(
            cfg,
            f"notificacoes?select=*&lida=eq.false"
            f"&criado_at=gte.{desde}"
            f"&order=criado_at.asc&limit={max_por_run}",
        ) or []
    except Exception as e:
        log(f"✗ falha buscar notificacoes pendentes: {e}")
        return 1

    pendentes = [n for n in rows
                 if not (n.get("metadata") or {}).get("telegram_enviado_em")]
    if not pendentes:
        log("Nenhuma notificação pendente de despacho.")
        return 0

    log(f"📬 Processando {len(pendentes)} notificações pendentes")

    enviadas = 0
    suprimidas = 0
    erros = 0

    for n in pendentes:
        nivel = _nivel_de(n)
        if not _requer_acao(n):
            _marcar_despacho(cfg, n, "suprimido")
            suprimidas += 1
            continue

        try:
            html = _formatear_html(n)
            telegram(cfg, html, nivel=nivel, acao=True)
            _marcar_despacho(cfg, n, "enviado")
            enviadas += 1
        except Exception as e:
            log(f"  ✗ falha notif {n.get('id')}: {e}")
            meta = n.get("metadata") or {}
            tentativas = int(meta.get("telegram_tentativas") or 0) + 1

            _marcar_despacho(cfg, n, "erro" if tentativas >= 3 else "retry", erro=str(e))
            erros += 1

    log(f"✓ Dispatch: {enviadas} enviadas · {suprimidas} suprimidas · {erros} erros")
    return 0

if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        log(f"✗ FATAL: {e}")
        sys.exit(1)
