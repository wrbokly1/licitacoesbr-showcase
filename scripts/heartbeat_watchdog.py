import json
import sys
import datetime as dt
from agente_utils import load_config, telegram, get_param, log, http_json

DEFAULT_CRITICOS = "compliance,accounting,learning,scout,analyzer,lance,telegram-bot,telegram-notifier"
PISO_STALE_SEG = 7200
ZOMBIE_STATES = {"running", "busy"}
ERROR_STATES = {"error", "errored", "failed", "crashed"}

def _parse_ts(s):
    if not s:
        return None
    try:
        return dt.datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except Exception:
        return None

def _fmt_idade(seg):
    if seg < 3600:
        return f"{int(seg // 60)}min"
    if seg < 86400:
        return f"{seg / 3600:.1f}h"
    return f"{seg / 86400:.1f}d"

def _hdr_json(hdr):
    return {**hdr, "Content-Type": "application/json"}

def _reset_zombie(base, hdr, agent_id):
    try:
        http_json(f"{base}/api/agents/{agent_id}", headers=_hdr_json(hdr), method="PATCH",
                  data=json.dumps({"status": "idle"}).encode(), retries=1)
    except Exception as e:
        return False, f"PATCH idle falló: {type(e).__name__} {str(e)[:60]}"
    try:
        http_json(f"{base}/api/agents/{agent_id}/wakeup", headers=_hdr_json(hdr),
                  method="POST", data=b"{}", retries=1)
        return True, "reset + wakeup OK"
    except Exception as e:
        return True, f"reset OK, wakeup falló: {type(e).__name__} {str(e)[:60]}"

def _wake(base, hdr, agent_id):
    try:
        http_json(f"{base}/api/agents/{agent_id}/wakeup", headers=_hdr_json(hdr),
                  method="POST", data=b"{}", retries=1)
        return True, "wakeup OK"
    except Exception as e:
        return False, f"wakeup falló: {type(e).__name__} {str(e)[:60]}"

def main():
    dry = "--dry-run" in sys.argv
    cfg = load_config()

    if str(get_param(cfg, "heartbeat_watchdog_ativo", "true")).lower() not in ("true", "1", "yes"):
        log("watchdog desativado (heartbeat_watchdog_ativo=false)")
        return 0

    criticos_raw = get_param(cfg, "heartbeat_watchdog_criticos", DEFAULT_CRITICOS) or DEFAULT_CRITICOS
    criticos = {c.strip() for c in criticos_raw.split(",") if c.strip()}
    try:
        factor = float(get_param(cfg, "heartbeat_watchdog_factor", "3.0") or 3.0)
    except (TypeError, ValueError):
        factor = 3.0

    pc = cfg["paperclip"]
    base = pc["url"].rstrip("/")
    hdr = {"Authorization": f"Bearer {pc['api_key']}"}
    try:
        rows = http_json(f"{base}/api/companies/{pc['company_id']}/agents", headers=hdr, timeout=20)
    except Exception as e:

        msg = ("🚨 <b>Watchdog Paperclip</b>\n\nNo pude consultar Paperclip "
               f"({type(e).__name__}). Puede estar caído — ningún agente estaría corriendo.")
        if not dry:
            telegram(cfg, msg, nivel="critico", fonte="watchdog")
        log(f"Paperclip inalcanzable: {e}")
        return 1
    if isinstance(rows, dict) and "data" in rows:
        rows = rows["data"]

    autofix = str(get_param(cfg, "heartbeat_watchdog_autofix", "true")).lower() in ("true", "1", "yes")

    ahora = dt.datetime.now(dt.timezone.utc)
    nombres = {a.get("name") for a in rows}
    apagados = []
    mudos = []
    zombies = []
    errados = []

    for a in rows:
        nome = a.get("name") or "?"
        status = str(a.get("status") or "").lower()
        hb = (a.get("runtimeConfig") or {}).get("heartbeat") or {}
        en = hb.get("enabled")
        interval = hb.get("intervalSec") or 0
        last = _parse_ts(a.get("lastHeartbeatAt"))
        idade_seg = (ahora - last).total_seconds() if last else None

        if status in ZOMBIE_STATES:
            umbral_z = max(interval * factor, PISO_STALE_SEG) if interval else PISO_STALE_SEG
            if idade_seg is None or idade_seg > umbral_z:
                zombies.append((nome, a.get("id"), _fmt_idade(idade_seg) if idade_seg else "nunca latió"))
            continue

        if status in ERROR_STATES:
            errados.append((nome, a.get("id"), _fmt_idade(idade_seg) if idade_seg else "?",
                            hb.get("wakeOnDemand") is not False, interval))

        if nome in criticos and en is False:
            apagados.append(nome)
            continue

        if en and interval:
            umbral = max(interval * factor, PISO_STALE_SEG)
            if last is None:
                mudos.append((nome, "nunca corrió", interval))
            elif idade_seg > umbral:
                mudos.append((nome, _fmt_idade(idade_seg), interval))

    faltantes = [c for c in criticos if c not in nombres]

    fixes_ok, fixes_fail = [], []
    if autofix and not dry:
        for nome, aid, idade in zombies:
            ok, det = _reset_zombie(base, hdr, aid)
            (fixes_ok if ok else fixes_fail).append(f"{nome} (zombie {idade}): {det}")
            log(f"[autofix] zombie {nome}: {det}")
        for nome, aid, idade, acorda, interval in errados:
            if not acorda:
                det = f"sem wakeOnDemand — sana sozinho no próximo cron (intervalo {_fmt_idade(interval) if interval else '?'})"
                fixes_ok.append(f"{nome} (error, HB {idade}): {det}")
                log(f"[autofix] errado {nome}: {det}")
                continue
            ok, det = _wake(base, hdr, aid)
            (fixes_ok if ok else fixes_fail).append(f"{nome} (error, HB {idade}): {det}")
            log(f"[autofix] errado {nome}: {det}")
    elif (zombies or errados) and dry:
        log(f"[DRY-RUN] auto-fix saltado: {len(zombies)} zombies, {len(errados)} en error")

    if not apagados and not mudos and not faltantes and not zombies and not errados:
        log("OK — todos los heartbeats sanos.")
        return 0

    linhas = ["🚨 <b>Watchdog de Heartbeats — LicitacoesBR</b>\n"]
    if zombies:
        linhas.append("🧟 <b>Agentes ZOMBIE</b> (running sin latir — proceso murió):")
        linhas += [f"  • {n} — último latido: {idade}" for n, _aid, idade in sorted(zombies)]
        linhas.append("")
    if errados:
        linhas.append("💥 <b>Agentes en ERROR:</b>")
        linhas += [f"  • {n} — último latido: {idade}" for n, _aid, idade, _w, _i in sorted(errados)]
        linhas.append("")
    if fixes_ok:
        linhas.append("🤖 <b>Auto-fix aplicado</b> (reset/wakeup, sin acción tuya):")
        linhas += [f"  • {f}" for f in fixes_ok]
        linhas.append("")
    if fixes_fail:
        linhas.append("⚠️ <b>Auto-fix FALLÓ</b> (revisar Paperclip):")
        linhas += [f"  • {f}" for f in fixes_fail]
        linhas.append("")
    if apagados:
        linhas.append("🔴 <b>Agentes CRÍTICOS con el cron APAGADO</b> (no corren):")
        linhas += [f"  • {n}" for n in sorted(apagados)]
        linhas.append("")
    if faltantes:
        linhas.append("⚠️ <b>Críticos que no existen en Paperclip:</b>")
        linhas += [f"  • {n}" for n in sorted(faltantes)]
        linhas.append("")
    if mudos:
        linhas.append("🟠 <b>Agentes con cron ON que no corren hace rato:</b>")
        linhas += [f"  • {n} — última corrida: {idade} (intervalo {_fmt_idade(itv)})"
                   for n, idade, itv in sorted(mudos)]
        linhas.append("")
    if fixes_ok and not fixes_fail and not apagados and not faltantes:
        linhas.append("Si en la próxima corrida (1h) siguen igual, ahí sí hay bug de código.")
    else:
        linhas.append("Revisá en Paperclip o avisá a Claude para reactivarlos.")
    msg = "\n".join(linhas)

    if dry:
        log("[DRY-RUN] no envía. Mensaje que se mandaría:\n" + msg)
    else:
        telegram(cfg, msg, nivel="critico", fonte="watchdog")
        log(msg)
    log(f"Resultado: {len(zombies)} zombies, {len(errados)} en error, "
        f"{len(fixes_ok)} fixes OK, {len(fixes_fail)} fixes fallidos, "
        f"{len(apagados)} apagados, {len(faltantes)} faltantes, {len(mudos)} mudos.")
    return 0

if __name__ == "__main__":
    sys.exit(main())
