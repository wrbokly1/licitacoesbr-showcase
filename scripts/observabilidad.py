from __future__ import annotations
import datetime as dt
import json
from typing import Any, Optional

NIVEIS_ORDEM = {"debug": 0, "info": 1, "warn": 2, "error": 3, "critical": 4}

def _ativo(cfg: dict) -> bool:
    from agente_utils import get_param
    return (get_param(cfg, "observabilidad_ativa", "true") or "true").lower() == "true"

def _nivel_min(cfg: dict) -> int:
    from agente_utils import get_param
    return NIVEIS_ORDEM.get(get_param(cfg, "observabilidad_log_nivel_min", "info"), 1)

def log_event(
    cfg: dict,
    runner: str,
    nivel: str,
    evento: str,
    mensagem: Optional[str] = None,
    contexto: Optional[dict] = None,
    oportunidade_id: Optional[str] = None,
    duracao_ms: Optional[int] = None,
) -> bool:
    if not _ativo(cfg):
        return False
    if NIVEIS_ORDEM.get(nivel, 1) < _nivel_min(cfg):
        return False
    try:
        from agente_utils import sb_post
        sb_post(cfg, "system_logs", [{
            "runner": runner[:100], "nivel": nivel, "evento": evento[:200],
            "mensagem": mensagem[:1000] if mensagem else None,
            "contexto": contexto, "oportunidade_id": oportunidade_id,
            "duracao_ms": duracao_ms,
        }])
        return True
    except Exception as e:

        print(f"[observabilidad] log_event falhou: {e}")
        return False

def metric_emit(
    cfg: dict, metrica: str, valor: float,
    labels: Optional[dict] = None,
) -> bool:
    if not _ativo(cfg):
        return False
    try:
        from agente_utils import sb_post
        sb_post(cfg, "system_metrics", [{
            "metrica": metrica[:100], "valor": valor, "labels": labels,
        }])
        return True
    except Exception as e:
        print(f"[observabilidad] metric_emit falhou: {e}")
        return False

def alert_emit(
    cfg: dict, chave: str, titulo: str,
    descricao: Optional[str] = None,
    severidade: str = "warn",
    runner: Optional[str] = None,
    contexto: Optional[dict] = None,
) -> bool:
    if not _ativo(cfg):
        return False
    try:
        from agente_utils import sb_get, sb_patch, sb_post
        existing = sb_get(cfg, f"system_alerts?chave=eq.{chave}&resolvido_em=is.null&limit=1")
        if existing:
            a = existing[0]
            sb_patch(cfg, f"system_alerts?id=eq.{a['id']}", {
                "ultimo_em": dt.datetime.now(dt.timezone.utc).isoformat(),
                "contador": (a.get("contador") or 0) + 1,
                "severidade": severidade,
                "descricao": descricao or a.get("descricao"),
            })
        else:
            sb_post(cfg, "system_alerts", [{
                "chave": chave[:200], "titulo": titulo[:200],
                "descricao": descricao, "severidade": severidade,
                "runner": runner, "contexto": contexto,
            }])
        return True
    except Exception as e:
        print(f"[observabilidad] alert_emit falhou: {e}")
        return False

def alert_resolve(cfg: dict, chave: str, resolvido_por: str = "auto") -> bool:
    if not _ativo(cfg):
        return False
    try:
        from agente_utils import sb_patch
        now = dt.datetime.now(dt.timezone.utc).isoformat()
        sb_patch(cfg, f"system_alerts?chave=eq.{chave}&resolvido_em=is.null",
                 {"resolvido_em": now, "resolvido_por": resolvido_por})
        return True
    except Exception as e:
        print(f"[observabilidad] alert_resolve falhou: {e}")
        return False

if __name__ == "__main__":
    import sys
    print(json.dumps({
        "niveis": list(NIVEIS_ORDEM.keys()),
        "funcoes": ["log_event", "metric_emit", "alert_emit", "alert_resolve"],
    }, indent=2))
