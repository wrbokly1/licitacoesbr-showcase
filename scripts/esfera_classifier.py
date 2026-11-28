import argparse
import re
import sys

from agente_utils import load_config, log, sb_get, sb_patch

PATTERNS = [

    ("distrital", [
        r"\bdistrito\s+federal\b",
        r"\bgoverno\s+do\s+df\b",
        r"\b- df\b",
        r"\(df\)",
        r"polícia\s+civil\s+do\s+df",
        r"polícia\s+militar\s+do\s+df",
        r"detran\s*-?\s*df",
        r"secretaria.*do\s+df\b",
    ]),

    ("federal", [

        r"\buni[aã]o\b",
        r"\bpresid[eê]ncia\s+da\s+rep[uú]blica\b",
        r"\bminist[eé]rio\s+(d[ao]|de|público federal)",
        r"\bminist[eé]rio\s+p[uú]blico\s+federal\b",
        r"\badvocacia[\s-]*geral\s+da\s+uni[aã]o\b",
        r"\bcasa\s+civil\b",

        r"\breceita\s+federal\b",
        r"\bsecretaria\s+da\s+receita\s+federal\b",

        r"\bex[eé]rcito\s+brasileiro\b",
        r"\bcomando\s+do\s+ex[eé]rcito\b",
        r"\bex[eé]rcito\b",
        r"\bmarinha\s+do\s+brasil\b",
        r"\bcomando\s+da\s+marinha\b",
        r"\baeron[aá]utica\b",
        r"\bfor[çc]a\s+a[eé]rea\b",
        r"\bpol[ií]cia\s+federal\b",
        r"\bpol[ií]cia\s+rodovi[aá]ria\s+federal\b",

        r"\bjusti[çc]a\s+militar\b",
        r"\bauditoria.*justi[çc]a\s+militar\b",

        r"\bconselho\s+(federal|regional|reg)\b.{0,80}(medicina|engenharia|odontologia|farm[aá]cia|enfermagem|psicologia|nutri[çc][aã]o|fisioterapia|servi[çc]o\s+social|contabilidade|economia|administra[çc][aã]o|arquitetura|qu[ií]mica|biologia|biomedicina|fonoaudiologia|educa[çc][aã]o\s+f[ií]sica|veterin[aá]ria|terapia\s+ocupacional|t[eé]cnicos)",
        r"\bcrm\b", r"\bcrea\b", r"\bcro\b", r"\bcrf\b", r"\bcoren\b",
        r"\bcrp\b", r"\bcrn\b", r"\bcrefito\b", r"\bcrcc?b?[a-z]{0,2}\b",

        r"\bempresa\s+brasileira\s+de\s+pesquisa\s+agropecu[aá]ria\b",

        r"\bcentro\s+nacional\s+de\s+tec(nologia)?",
        r"\bceitec\b",

        r"\bag[eê]ncia\s+nacional",
        r"\banatel\b", r"\banvisa\b", r"\baneel\b", r"\banac\b",
        r"\bantt\b", r"\bantaq\b", r"\bana\b", r"\bans\b",
        r"\bancine\b", r"\banp\b", r"\bcvm\b", r"\bsusep\b",

        r"\bsupremo\s+tribunal\s+federal\b", r"\bstf\b",
        r"\bsuperior\s+tribunal\s+de\s+justi[çc]a\b", r"\bstj\b",
        r"\btribunal\s+superior\s+do\s+trabalho\b", r"\btst\b",
        r"\btribunal\s+superior\s+eleitoral\b", r"\btse\b",
        r"\bsuperior\s+tribunal\s+militar\b", r"\bstm\b",

        r"\btribunal\s+regional\s+federal\b", r"\btrf\b",
        r"\btribunal\s+regional\s+do\s+trabalho\b", r"\btrt\b",

        r"\bjusti[çc]a\s+federal\b",
        r"\bjusti[çc]a\s+do\s+trabalho\b",
        r"\bjusti[çc]a\s+eleitoral\b",

        r"\buniversidade\s+federal\b",
        r"\binstituto\s+federal\b",
        r"\bif[a-z]{1,3}\b",
        r"\buf[a-z]{2,3}\b",
        r"\bfunda[çc][aã]o\s+universidade\s+federal\b",

        r"\binss\b", r"\bibge\b", r"\binep\b", r"\bibama\b",
        r"\bicmbio\b", r"\bincra\b", r"\bfunai\b",
        r"\bcvm\b", r"\bbacen\b", r"\bbcb\b",
        r"\bbanco\s+central\s+do\s+brasil\b",
        r"\bcaixa\s+econ[oô]mica\s+federal\b",
        r"\bcasa\s+da\s+moeda\b",
        r"\bcorreios\b", r"\bect\b",
        r"\binfraero\b", r"\bdnit\b", r"\bdpf\b",

        r"\bhospital\s+universit[aá]rio.*\b(uf|federal)\b",

        r"\bsenado\s+federal\b",
        r"\bc[aâ]mara\s+dos\s+deputados\b",
        r"\bcongresso\s+nacional\b",

        r"\bpetrobras\b", r"\beletrobras\b", r"\bembrapa\b",
        r"\bdataprev\b", r"\bserpro\b", r"\bcorreios\b",
    ]),

    ("estadual", [

        r"\bgoverno\s+do\s+estado\b",
        r"\bestado\s+d[eo]\b",
        r"\bsecretaria\s+(de\s+)?estado\b",
        r"\bsecretaria\s+estadual\b",
        r"\bcasa\s+civil\s+do\s+estado\b",

        r"\btribunal\s+de\s+justi[çc]a\b",
        r"\btj[a-z]{2,3}\b",
        r"\bminist[eé]rio\s+p[uú]blico\s+(estadual|do\s+estado)\b",
        r"\bdefensoria\s+(p[uú]blica\s+)?estadual\b",
        r"\btribunal\s+de\s+contas\s+do\s+estado\b",
        r"\btribunal\s+regional\s+eleitoral\b", r"\btre[a-z]{2,3}\b",

        r"\bpol[ií]cia\s+militar\b",
        r"\bpol[ií]cia\s+civil\b",
        r"\bcorpo\s+de\s+bombeiros\s+militar\b",

        r"\buniversidade\s+do\s+estado\b",
        r"\buniversidade\s+estadual\b",
        r"\b(uerj|uesp|udesc|uepg|uel|uem|uesb|uefs|uneb|uesc|uea|uemg|uefs|uepb|uern|ueap|ueg|unesp)\b",

        r"\bdetran\b",
        r"\bdaer\b", r"\bder\b",
        r"\bipva\b",
        r"\bsefaz\b",
        r"\bsmaa?b\b",
        r"\bigam\b", r"\binema\b", r"\bfepam\b",

        r"\bcompanhia\s+estadual\b",
        r"\bcompanhia\s+de\s+saneamento\b",

        r"\bhospital\s+estadual\b",

        r"\bassembleia\s+legislativa\b",

        r"\bfunda[çc][aã]o\s+estadual\b",

        r"\bfundo\s+estadual\b",
        r"\bfundo\s+de\s+sa[uú]de\s+do\s+estado\b",
        r"\bfundo\s+.*\s+do\s+estado\s+d[ao]?\b",
    ]),

    ("municipal", [
        r"\bprefeitura\b",
        r"\bmunic[ií]pio\s+de\b",
        r"\bmunic[ií]pio\s+do\b",
        r"\bc[aâ]mara\s+(municipal|de\s+vereadores)\b",
        r"\bsecretaria\s+municipal\b",
        r"\bautarquia\s+municipal\b",
        r"\bfunda[çc][aã]o\s+municipal\b",
        r"\bescola\s+municipal\b",
        r"\bhospital\s+municipal\b",
        r"\binstituto\s+municipal\b",
        r"\bsaae\b",
        r"\bsemae\b",
        r"\bcons[oó]rcio\s+intermunicipal\b",
        r"\bcons[oó]rcio\s+p[uú]blico\b",

        r"\bfundo\s+municipal\b",

        r"\bdepartamento\s+de\s+[aá]gua\s+e\s+esgoto\b",
        r"\bservi[çc]o\s+municipal\s+de\s+[aá]gua\b",
        r"\bservi[çc]o\s+aut[oô]nomo\s+de\s+saneamento\b",
        r"\bservi[çc]o\s+aut[oô]nomo\s+de\s+[aá]gua\b",
        r"^\s*[aá]gua\s+de\s+\w+",
    ]),
]

def classificar_esfera(nome: str) -> str | None:
    if not nome: return None
    n = nome.lower()
    for esfera, regs in PATTERNS:
        for r in regs:
            if re.search(r, n, re.IGNORECASE):
                return esfera
    return None

def main():
    parser = argparse.ArgumentParser(description="Classificador de esfera de órgãos")
    parser.add_argument("--apply", action="store_true",
                        help="Persistir mudanças em orgaos.esfera (sem flag = dry-run)")
    parser.add_argument("--limit", type=int, default=5000,
                        help="Limite de órgãos a processar (default 5000)")
    parser.add_argument("--force", action="store_true",
                        help="Reclassifica mesmo órgãos que já têm esfera")
    args = parser.parse_args()

    cfg = load_config()

    if args.force:
        q = f"orgaos?select=id,nome,esfera&limit={args.limit}"
    else:
        q = f"orgaos?select=id,nome,esfera&esfera=is.null&limit={args.limit}"
    rows = sb_get(cfg, q) or []
    log(f"Órgãos a processar: {len(rows)}")

    contagem = {"federal": 0, "estadual": 0, "municipal": 0, "distrital": 0, "nao_classificado": 0}
    mudancas = []

    for r in rows:
        nova_esfera = classificar_esfera(r.get("nome") or "")
        if not nova_esfera:
            contagem["nao_classificado"] += 1
            continue
        contagem[nova_esfera] += 1
        if r.get("esfera") != nova_esfera:
            mudancas.append((r["id"], r["nome"], r.get("esfera"), nova_esfera))

    log(f"Detectado: federal={contagem['federal']} estadual={contagem['estadual']} "
        f"municipal={contagem['municipal']} distrital={contagem['distrital']} "
        f"nao_classificado={contagem['nao_classificado']}")
    log(f"Mudanças a aplicar: {len(mudancas)}")

    if not args.apply:
        for id_, nome, antiga, nova in mudancas[:30]:
            log(f"  - {nome[:60]:60s} {antiga or '—':10s} → {nova}")
        if len(mudancas) > 30:
            log(f"  ... e mais {len(mudancas) - 30} mudanças")
        log("\nDRY-RUN — passe --apply para gravar.")
        return 0

    aplicadas = 0
    for id_, _nome, _antiga, nova in mudancas:
        try:
            sb_patch(cfg, f"orgaos?id=eq.{id_}", {"esfera": nova})
            aplicadas += 1
        except Exception as e:
            log(f"  ! erro id={id_}: {e}")

    log(f"OK: {aplicadas} órgãos atualizados com esfera.")
    return 0

if __name__ == "__main__":
    sys.exit(main())
