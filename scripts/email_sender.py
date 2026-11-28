import argparse
import json
import os
import smtplib
import sys
import time
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.mime.base import MIMEBase
from email import encoders
from pathlib import Path
from urllib.parse import quote

from agente_utils import load_config, log, sb_get, sb_patch, get_param, iso_utc, email_password, telegram

ROOT = Path(__file__).parent.parent

def enviar_email_simple(cfg, para, assunto, corpo_texto, corpo_html=None, cc=None,
                        anexos=None):
    com = {
        "destinatario_email": para,
        "assunto": assunto,
        "corpo_texto": corpo_texto,
        "corpo_html": corpo_html or corpo_texto,
        "cc_emails": cc or [],
    }
    return _enviar_smtp(cfg, com, anexos_paths=list(anexos or []))

def _enviar_smtp(cfg, com, anexos_paths):
    host = get_param(cfg, "email_smtp_host", "") or ""
    port = int(float(get_param(cfg, "email_smtp_port", "587") or 587))
    user = get_param(cfg, "email_smtp_user", "") or ""
    password = email_password(cfg, "smtp")

    remetente_nome = (get_param(cfg, "email_smtp_from_name", "") or
                       get_param(cfg, "email_remetente_nome", "") or
                       "LicitacoesBR")
    remetente_email = ((get_param(cfg, "email_smtp_from", "") or
                         get_param(cfg, "email_remetente_endereco", "") or
                         user))

    if not (host and user and password and remetente_email):
        return False, None, "SMTP não configurado (host/user/password/remetente faltam)"

    destino = com.get("destinatario_email")
    if not destino:
        return False, None, "destinatário sem email"

    msg = MIMEMultipart("alternative")
    msg["From"] = f'"{remetente_nome}" <{remetente_email}>'
    msg["To"] = destino
    msg["Subject"] = com.get("assunto") or "(sem assunto)"
    cc = com.get("cc_emails") or []
    if cc:
        msg["Cc"] = ", ".join(cc)

    texto = com.get("corpo_texto") or ""
    html = com.get("corpo_html") or texto
    if texto:
        msg.attach(MIMEText(texto, "plain", "utf-8"))
    msg.attach(MIMEText(html, "html", "utf-8"))

    for anexo in anexos_paths:
        path = Path(anexo)
        if not path.exists():
            log(f"  [warn] anexo não encontrado: {path}")
            continue
        try:
            with open(path, "rb") as f:
                part = MIMEBase("application", "octet-stream")
                part.set_payload(f.read())
            encoders.encode_base64(part)
            part.add_header("Content-Disposition",
                            f'attachment; filename="{path.name}"')
            msg.attach(part)
        except Exception as e:
            log(f"  [warn] anexo {path}: {e}")

    try:

        if port == 465:
            srv = smtplib.SMTP_SSL(host, port, timeout=30)
        else:
            srv = smtplib.SMTP(host, port, timeout=30)
            srv.starttls()
        try:
            srv.login(user, password)
            destinatarios = [destino] + cc
            srv.sendmail(remetente_email, destinatarios, msg.as_string())
        finally:
            try:
                srv.quit()
            except Exception:
                pass
        msg_id = msg.get("Message-ID") or f"smtp-{int(time.time())}"
        return True, msg_id, "enviado via SMTP"
    except smtplib.SMTPException as e:
        return False, None, f"SMTP erro: {e}"
    except Exception as e:
        return False, None, f"erro inesperado: {type(e).__name__} {e}"

def _gerar_mailto(com):
    destino = com.get("destinatario_email") or ""
    if not destino:
        return None, "destinatário sem email"
    assunto = quote(com.get("assunto") or "(sem assunto)", safe="")

    corpo = com.get("corpo_texto") or ""
    if not corpo and com.get("corpo_html"):

        import re
        corpo = re.sub(r"<[^>]+>", "", com["corpo_html"])
        corpo = corpo.replace("&nbsp;", " ").replace("&amp;", "&")
    corpo_q = quote(corpo, safe="")
    cc_str = ""
    if com.get("cc_emails"):
        cc_str = "&cc=" + ",".join(quote(c, safe="") for c in com["cc_emails"])
    link = f"mailto:{destino}?subject={assunto}&body={corpo_q}{cc_str}"
    return link, "link mailto gerado (Operador abre Gmail manual)"

def _rate_limit_check(cfg):
    try:
        max_min = int(float(get_param(cfg, "comunicacoes_rate_limit_por_minuto", "5") or 5))
        max_hour = int(float(get_param(cfg, "comunicacoes_rate_limit_por_hora", "30") or 30))
        import datetime as dt
        agora = dt.datetime.now(dt.timezone.utc)

        desde_min = iso_utc(agora - dt.timedelta(minutes=1))
        rows_min = sb_get(cfg, f"comunicacoes_organo?select=id&status=eq.enviado"
                              f"&enviado_em=gte.{desde_min}&limit={max_min + 1}") or []
        if len(rows_min) >= max_min:
            return False, f"rate limit por minuto atingido ({len(rows_min)}/{max_min})"
        desde_hora = iso_utc(agora - dt.timedelta(hours=1))
        rows_hora = sb_get(cfg, f"comunicacoes_organo?select=id&status=eq.enviado"
                               f"&enviado_em=gte.{desde_hora}&limit={max_hour + 1}") or []
        if len(rows_hora) >= max_hour:
            return False, f"rate limit por hora atingido ({len(rows_hora)}/{max_hour})"
    except Exception:
        pass
    return True, "ok"

def enviar_comunicacao(cfg, com_id):

    try:
        rows = sb_get(cfg, f"comunicacoes_organo?id=eq.{com_id}&select=*&limit=1") or []
    except Exception as e:
        return False, f"erro lendo comunicação: {e}", None
    if not rows:
        return False, "comunicação não encontrada", None
    com = rows[0]

    if com.get("status") not in ("aprovado", "rascunho"):
        return False, f"status inválido para envio: {com.get('status')}", None
    if not com.get("destinatario_email"):
        return False, "sem destinatário (preencha email_pregoeiro ou email_geral)", None

    ok_rl, motivo_rl = _rate_limit_check(cfg)
    if not ok_rl:
        return False, motivo_rl, None

    estrategia = (get_param(cfg, "email_estrategia_default", "mailto") or "mailto").lower()

    anexos_paths = []
    for a in (com.get("anexos_json") or []):
        if isinstance(a, dict) and a.get("path"):
            anexos_paths.append(a["path"])

    enviado_via = None
    message_id = None
    link_mailto = None

    if estrategia == "smtp":
        ok, msg_id, motivo = _enviar_smtp(cfg, com, anexos_paths)
        if ok:
            enviado_via = "smtp"
            message_id = msg_id
        else:

            log(f"  [erro] SMTP falhou ({motivo}) — marcando falha_envio")
            link_mailto, _ = _gerar_mailto(com)
            import datetime as dt
            try:
                sb_patch(cfg, f"comunicacoes_organo?id=eq.{com_id}", {
                    "status": "falha_envio",
                    "enviado_via": None,
                })
            except Exception as e:
                log(f"  [warn] não persistiu falha_envio: {e}")
            try:
                telegram(cfg,
                    "🔴 <b>Email ao órgão NÃO saiu (SMTP falhou)</b>\n"
                    f"Para: {com.get('destinatario_email')}\n"
                    f"Assunto: {com.get('assunto')}\n"
                    f"Motivo: {str(motivo)[:200]}\n\n"
                    "Envie manual pelo Gmail (link abaixo) ou reaprove depois "
                    f"em /comunicacoes/{com_id}.\n{link_mailto or ''}")
            except Exception as e:
                log(f"  [warn] telegram falhou: {e}")
            return False, f"SMTP falhou: {motivo} (marcado falha_envio)", link_mailto

    if estrategia == "mailto":
        link_mailto, motivo = _gerar_mailto(com)
        if not link_mailto:
            return False, motivo, None
        enviado_via = "mailto"

    if estrategia == "gmail_api":

        return False, "Gmail API não implementado ainda — usar SMTP ou mailto", None

    import datetime as dt
    agora_iso = dt.datetime.now(dt.timezone.utc).isoformat()
    update = {
        "status": "enviado",
        "enviado_em": agora_iso,
        "enviado_via": enviado_via,
    }
    if message_id:
        update["message_id_email"] = message_id

    prazo_dias = com.get("prazo_legal_dias")
    if prazo_dias:
        try:
            prazo_em = dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=int(prazo_dias))
            update["prazo_resposta_em"] = prazo_em.isoformat()
        except Exception:
            pass

    try:
        sb_patch(cfg, f"comunicacoes_organo?id=eq.{com_id}", update)
    except Exception as e:
        return False, f"persistência falhou: {e}", None

    return True, f"enviado via {enviado_via}", link_mailto or message_id

def main():
    parser = argparse.ArgumentParser(description="email_sender — envio de comunicações")
    parser.add_argument("--id", required=True, help="UUID da comunicação")
    parser.add_argument("--force-mailto", action="store_true",
                        help="forçar mailto (ignora SMTP)")
    args = parser.parse_args()

    cfg = load_config()

    if args.force_mailto:

        os.environ["FORCE_MAILTO"] = "1"

    ok, motivo, ref = enviar_comunicacao(cfg, args.id)
    if ok:
        log(f"OK: {motivo}")
        if ref:
            print(f"REF: {ref}")
        return 0
    log(f"FALHA: {motivo}")
    return 2 if "rate limit" in motivo else 1

if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        import traceback
        traceback.print_exc()
        sys.exit(1)
