PNCP_DISPENSA = 8
PNCP_PREGAO = 6
PNCP_CONCORRENCIA = 7

SIASG_PREGAO = 5
SIASG_DISPENSA = 6

PNCP_PARA_URL_LEGADO = {5: "05", 6: "05", 7: "01", 8: "06"}

MODALIDADE_NOME = {
    PNCP_DISPENSA: "DISPENSA_ELETRONICA",
    PNCP_PREGAO: "PREGAO_ELETRONICO",
    PNCP_CONCORRENCIA: "CONCORRENCIA_ELETRONICA",
}

def eh_dispensa(modalidade) -> bool:
    return str(modalidade or "").upper().startswith("DISPENSA")

MODO_DISPUTA_LABEL = {
    1: "Aberto",
    2: "Fechado",
    3: "Aberto-Fechado",
    4: "Dispensa com disputa",
    5: "Não se aplica",
    6: "Fechado-Aberto",
}

MODO_DISPUTA_SLUG = {
    1: "aberto",
    2: "fechado",
    3: "aberto_fechado",
    4: "dispensa_com_disputa",
    5: "nao_se_aplica",
    6: "fechado_aberto",
}

def modo_disputa_label(modo_id):
    try:
        return MODO_DISPUTA_LABEL.get(int(modo_id))
    except (TypeError, ValueError):
        return None

def modo_disputa_slug(modo_id):
    try:
        return MODO_DISPUTA_SLUG.get(int(modo_id))
    except (TypeError, ValueError):
        return None

GUIAO_MODO = {
    1: ("<b>Modo Aberto</b> — 10 min de lances, com <b>prorrogação automática de 2 min</b> "
        "sempre que houver lance nos últimos 2 min (IN 73 art. 23). Não há hora de fecho "
        "previsível: defenda até ao piso e não saia antes do sistema encerrar."),
    2: ("<b>Modo Fechado</b> — não há etapa de lances: a proposta que registou <b>é</b> o "
        "lance. O melhor preço viável tem de estar lá desde o início."),
    3: ("<b>Modo Aberto-Fechado</b> — 15 min abertos, encerramento <b>aleatório em até 10 min</b>, "
        "depois <b>até 5 min</b> para UM lance final fechado (só o melhor e quem estiver dentro "
        "de 10% dele). Estratégia: na fase aberta basta entrar nos 10% — <b>não gaste o piso</b>; "
        "guarde o melhor preço para o lance fechado (IN 73 art. 24)."),
    6: ("<b>Modo Fechado-Aberto</b> — primeiro lances fechados; passam à fase aberta o melhor e "
        "quem estiver até 10% dele. A proposta inicial tem de ser boa o suficiente para "
        "classificar (IN 73 art. 25)."),
}

def guiao_modo_disputa(modo_id):
    try:
        return GUIAO_MODO.get(int(modo_id))
    except (TypeError, ValueError):
        return None

if __name__ == "__main__":
    assert modo_disputa_label(3) == "Aberto-Fechado"
    assert modo_disputa_label(2) == "Fechado", "o valor legal 2 nao pode faltar"
    assert modo_disputa_label(None) is None and modo_disputa_label("x") is None
    assert modo_disputa_slug(1) == "aberto"
    assert eh_dispensa("DISPENSA_ELETRONICA") and not eh_dispensa("PREGAO_ELETRONICO")
    assert not eh_dispensa(None)
    assert SIASG_PREGAO != PNCP_PREGAO, "a inversao SIASG/PNCP e o motivo deste modulo existir"
    assert guiao_modo_disputa(3) and "10%" in guiao_modo_disputa(3)
    assert guiao_modo_disputa(99) is None
    print("modalidades.py — TODOS OK")
