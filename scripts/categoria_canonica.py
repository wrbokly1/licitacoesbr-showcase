import re
import unicodedata

CODIGOS = {"limpeza", "cosmetico", "eletro", "iluminacao", "eletrodomestico", "tinta",

           "ferramentas",
           "construcao", "hidraulico", "alimento", "escritorio", "epi", "informatica",
           "mobiliario", "medicamento", "pneu", "autopeca", "automotivo", "farmaco",

           "descartavel"}

def _norm(s):
    s = (s or "").lower().strip()
    s = "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))

    s = re.sub(r"['’ʼ´`]", "", s)
    return s

PALAVRA_TO_CATEGORIA = {

    "limpeza": "limpeza", "saneante": "limpeza", "saneantes": "limpeza",
    "detergente": "limpeza", "sabao": "limpeza", "desinfetante": "limpeza",
    "sanitizante": "limpeza", "alcool": "limpeza",
    "agua sanitaria": "limpeza", "amaciante": "limpeza", "limpador": "limpeza",

    "cosmetico": "cosmetico", "cosmeticos": "cosmetico", "perfumaria": "cosmetico",
    "perfume": "cosmetico", "shampoo": "cosmetico", "sabonete": "cosmetico",
    "papel higienico": "cosmetico",

    "toalha umedecida": "cosmetico", "toalhas umedecidas": "cosmetico",
    "lenco umedecido": "cosmetico", "lencos umedecidos": "cosmetico",
    "toalha umida": "cosmetico", "toalhinha umedecida": "cosmetico",

    "embalagem": "descartavel", "embalagens": "descartavel", "caixa de papelao": "descartavel",
    "caixas de papelao": "descartavel", "plastico bolha": "descartavel", "filme stretch": "descartavel",
    "sacola plastica": "descartavel", "saco kraft": "descartavel", "papel kraft": "descartavel",

    "saco plastico": "descartavel",
    "fita de empacotamento": "descartavel", "envelope kraft": "descartavel", "filme pvc": "descartavel",
    "enfeite natalino": "descartavel", "enfeites natalinos": "descartavel", "decoracao natalina": "descartavel",
    "arvore de natal": "descartavel", "artigos para festa": "descartavel", "produtos para festa": "descartavel",
    "artigos de festa": "descartavel", "decoracao de festa": "descartavel", "pisca-pisca natalino": "descartavel",

    "copo descartavel": "descartavel", "copos descartaveis": "descartavel", "copo plastico": "descartavel",
    "copo de papel": "descartavel", "prato descartavel": "descartavel", "pratos descartaveis": "descartavel",
    "talher descartavel": "descartavel", "talheres descartaveis": "descartavel", "garfo descartavel": "descartavel",
    "faca descartavel": "descartavel", "colher descartavel": "descartavel", "guardanapo": "descartavel",
    "guardanapos": "descartavel", "guardanapo de papel": "descartavel", "canudo": "descartavel", "canudos": "descartavel",
    "toalha de mesa descartavel": "descartavel", "bandeja descartavel": "descartavel", "marmitex": "descartavel",
    "marmita descartavel": "descartavel", "forminha de papel": "descartavel", "sacola descartavel": "descartavel",

    "papel aluminio": "descartavel", "papel manteiga": "descartavel", "papel filme": "descartavel",
    "filme plastico": "descartavel", "filme para alimentos": "descartavel", "papel para forno": "descartavel",
    "forma papel": "descartavel", "forma de papel": "descartavel", "forminha para cupcake": "descartavel",
    "forminha de doce": "descartavel", "forminha de brigadeiro": "descartavel", "capsula para cupcake": "descartavel",
    "espeto de churrasco": "descartavel", "espeto para churrasco": "descartavel", "palito de dente": "descartavel",
    "palito para churrasco": "descartavel", "saco para freezer": "descartavel", "saco para congelados": "descartavel",
    "saco plastico para alimentos": "descartavel",
    "higiene pessoal": "cosmetico", "creme dental": "cosmetico", "desodorante": "cosmetico",

    "eletrico": "eletro", "material eletrico": "eletro", "eletro": "eletro",
    "cabo eletrico": "eletro", "cabo de energia": "eletro", "cabo flexivel": "eletro",
    "cabo de cobre": "eletro", "fio eletrico": "eletro", "fio de cobre": "eletro",
    "fio rigido": "eletro", "fio flexivel": "eletro", "fiacao": "eletro",
    "tomada": "eletro", "interruptor": "eletro",
    "disjuntor": "eletro", "reator": "eletro", "fusivel": "eletro",
    "extensao eletrica": "eletro", "conduite": "eletro", "eletroduto": "eletro",

    "iluminacao": "iluminacao", "lampada": "iluminacao", "luminaria": "iluminacao",
    "lampadas": "iluminacao", "refletor": "iluminacao", "spot": "iluminacao",

    "eletrodomestico": "eletrodomestico", "eletrodomesticos": "eletrodomestico",
    "eletronico": "eletrodomestico", "ar condicionado": "eletrodomestico",
    "ventilador": "eletrodomestico", "geladeira": "eletrodomestico",
    "refrigerador": "eletrodomestico", "microondas": "eletrodomestico",
    "micro-ondas": "eletrodomestico", "televisao": "eletrodomestico",
    "televisor": "eletrodomestico", "tv": "eletrodomestico", "freezer": "eletrodomestico",
    "fogao": "eletrodomestico", "forno": "eletrodomestico", "liquidificador": "eletrodomestico",

    "tinta": "tinta", "tintas": "tinta", "verniz": "tinta", "pintura": "tinta",
    "solvente": "tinta", "esmalte": "tinta", "primer": "tinta", "thinner": "tinta",
    "material para pintura": "tinta",

    "ferragem": "ferramentas", "ferragens": "ferramentas",
    "ferramenta": "ferramentas", "ferramentas": "ferramentas",
    "parafuso": "ferramentas", "prego": "ferramentas",

    "disco de corte": "ferramentas", "disco de desbaste": "ferramentas",
    "disco diamantado": "ferramentas", "broca": "ferramentas", "brocas": "ferramentas",
    "bits": "ferramentas", "ponteira": "ferramentas", "lixa": "ferramentas",
    "serra copo": "ferramentas", "lamina de serra": "ferramentas",
    "acessorios para ferramentas": "ferramentas",

    "construcao": "construcao", "material de construcao": "construcao",
    "vidro": "construcao", "vidros": "construcao",
    "cimento": "construcao", "argamassa": "construcao",
    "rejunte": "construcao", "reboco": "construcao", "revestimento": "construcao",

    "vergalhao": "construcao", "cal hidratada": "construcao", "cal virgem": "construcao",
    "gesso": "construcao", "drywall": "construcao", "bloco de concreto": "construcao",
    "bloco ceramico": "construcao", "cumeeira": "construcao", "saibro": "construcao",
    "chapisco": "construcao", "massa corrida": "construcao", "concreto": "construcao",
    "tela soldada": "construcao", "arame recozido": "construcao",

    "hidraulico": "hidraulico", "material hidraulico": "hidraulico", "encanamento": "hidraulico",
    "tubo": "hidraulico", "tubos": "hidraulico",

    "conexao hidraulica": "hidraulico", "conexoes hidraulicas": "hidraulico",
    "conexao pvc": "hidraulico", "conexoes pvc": "hidraulico",
    "conexao soldavel": "hidraulico", "conexao roscavel": "hidraulico",

    "registro de gaveta": "hidraulico", "registro de pressao": "hidraulico",
    "registro de esfera": "hidraulico", "registro hidraulico": "hidraulico",
    "torneira": "hidraulico", "valvula": "hidraulico", "bomba dagua": "hidraulico", "bomba": "hidraulico",

    "pneu": "pneu", "pneumatico": "pneu", "pneus": "pneu", "camara de ar": "pneu",
    "peca automotiva": "autopeca", "auto peca": "autopeca", "autopeca": "autopeca",
    "autopecas": "autopeca", "peca automotiva nova": "autopeca", "acessorio automotivo": "autopeca",
    "lubrificante": "autopeca", "oleo lubrificante": "autopeca",

    "viatura": "autopeca", "automotor": "autopeca", "automotivo": "autopeca",

    "alimento": "alimento", "alimentos": "alimento", "alimenticio": "alimento",
    "genero alimenticio": "alimento", "generos alimenticios": "alimento",
    "merenda": "alimento", "hortifruti": "alimento", "cesta basica": "alimento",

    "material de escritorio": "escritorio", "expediente": "escritorio", "papelaria": "escritorio",
    "material de expediente": "escritorio", "caneta": "escritorio",
    "papel a4": "escritorio", "papel oficio": "escritorio", "resma": "escritorio",
    "grampeador": "escritorio",

    "epi": "epi", "uniforme": "epi", "capacete": "epi", "mascara": "epi",
    "seguranca do trabalho": "epi",
    "equipamento de protecao": "epi", "protecao individual": "epi",
    "luva de seguranca": "epi", "luva de protecao": "epi", "luva de raspa": "epi",
    "luva de procedimento": "epi", "luva cirurgica": "epi", "luva descartavel": "epi",
    "bota de seguranca": "epi", "botina de seguranca": "epi",
    "protetor auricular": "epi", "oculos de protecao": "epi", "colete refletivo": "epi",

    "luvas descartaveis": "epi", "luva de vinil": "epi", "luvas de vinil": "epi",
    "luva de latex": "epi", "luvas de latex": "epi", "luva nitrilica": "epi",
    "luvas nitrilicas": "epi", "luvas de seguranca": "epi", "luvas de procedimento": "epi",
    "extintor": "epi", "extintor de incendio": "epi", "mangueira de incendio": "epi",
    "combate a incendio": "epi", "sinalizacao de emergencia": "epi", "placa de sinalizacao": "epi",
    "cone de sinalizacao": "epi", "luz de emergencia": "epi", "protetor facial": "epi",

    "informatica": "informatica", "computador": "informatica", "notebook": "informatica",
    "monitor": "informatica", "impressora": "informatica", "periferico": "informatica",
    "toner": "informatica", "cartucho": "informatica", "mouse": "informatica",
    "teclado": "informatica", "suprimentos de informatica": "informatica",
    "equipamentos de informatica": "informatica",

    "cabo de rede": "informatica", "cabo rede": "informatica",
    "cabo de internet": "informatica", "cabo internet": "informatica",
    "cabo ethernet": "informatica", "cabo lan": "informatica",
    "cabo cat5": "informatica", "cabo cat6": "informatica", "cabo cat 6": "informatica",
    "cabo utp": "informatica", "utp": "informatica",
    "rj45": "informatica", "rj-45": "informatica", "patch cord": "informatica",
    "patch panel": "informatica", "cabeamento estruturado": "informatica",
    "infraestrutura de rede": "informatica", "fibra optica": "informatica",
    "cabo hdmi": "informatica", "hdmi": "informatica", "cabo usb": "informatica",
    "cabo vga": "informatica",

    "mobiliario": "mobiliario", "movel": "mobiliario", "moveis": "mobiliario",
    "cadeira": "mobiliario", "mesa": "mobiliario", "armario": "mobiliario",
    "estante": "mobiliario", "longarina": "mobiliario",

    "medico": "medicamento", "ortopedico": "medicamento", "hospitalar": "medicamento",
    "odontologico": "medicamento", "material medico": "medicamento", "artigo medico": "medicamento",
    "material medico-hospitalar": "medicamento", "cama hospitalar": "medicamento",
    "andador": "medicamento", "muleta": "medicamento", "cadeira de rodas": "medicamento",
    "maca": "medicamento", "seringa": "medicamento", "gaze": "medicamento",
    "estetoscopio": "medicamento", "ortese": "medicamento", "protese": "medicamento",

    "sutura": "medicamento", "fio de sutura": "medicamento", "fio cirurgico": "medicamento",
    "agulha cirurgica": "medicamento", "bisturi": "medicamento",

    "medicamento": "farmaco", "medicamentos": "farmaco", "remedio": "farmaco", "farmaco": "farmaco",
    "comprimido": "farmaco", "ampola": "farmaco", "capsula": "farmaco", "antibiotico": "farmaco",
    "analgesico": "farmaco", "dipirona": "farmaco", "paracetamol": "farmaco", "soro fisiologico": "farmaco",

    "maquina de lavar": "eletrodomestico", "lavadora de roupas": "eletrodomestico",
    "lava-loucas": "eletrodomestico", "lava loucas": "eletrodomestico",
    "secadora de roupas": "eletrodomestico", "bebedouro": "eletrodomestico",
    "purificador de agua": "eletrodomestico", "cafeteira": "eletrodomestico",
    "climatizador": "eletrodomestico", "exaustor": "eletrodomestico",
    "aspirador de po": "eletrodomestico", "ferro de passar": "eletrodomestico",
    "batedeira": "eletrodomestico", "fritadeira": "eletrodomestico",
    "sanduicheira": "eletrodomestico", "caixa de som": "eletrodomestico",

    "camera": "informatica", "camera fotografica": "informatica", "camara de video": "informatica",
    "camera de seguranca": "informatica", "webcam": "informatica",
    "cartao de memoria": "informatica", "pen drive": "informatica", "pendrive": "informatica",
    "hd externo": "informatica", "roteador": "informatica", "nobreak": "informatica",
    "estabilizador": "informatica", "scanner": "informatica", "projetor": "informatica",
    "tablet": "informatica", "headset": "informatica", "fone de ouvido": "informatica",
    "datashow": "informatica", "switch de rede": "informatica",

    "mochila": "escritorio", "caderno": "escritorio", "lapis": "escritorio",
    "apontador": "escritorio", "borracha escolar": "escritorio", "cola branca": "escritorio",
    "cola bastao": "escritorio", "tesoura": "escritorio", "grampo": "escritorio",
    "clips": "escritorio", "pasta suspensa": "escritorio", "envelope": "escritorio",
    "etiqueta adesiva": "escritorio", "quadro branco": "escritorio", "carimbo": "escritorio",
    "calculadora": "escritorio", "material escolar": "escritorio", "kit escolar": "escritorio",
    "papel sulfite": "escritorio", "sulfite": "escritorio",

    "poltrona": "mobiliario", "sofa": "mobiliario", "arquivo de aco": "mobiliario",
    "beliche": "mobiliario", "colchao": "mobiliario", "roupeiro": "mobiliario",
    "guarda-roupa": "mobiliario", "prateleira": "mobiliario", "estacao de trabalho": "mobiliario",

    "vassoura": "limpeza", "rodo": "limpeza", "balde": "limpeza", "esponja": "limpeza",
    "pano de chao": "limpeza", "saco de lixo": "limpeza", "lixeira": "limpeza",
    "desengordurante": "limpeza", "papel toalha": "limpeza", "hipoclorito": "limpeza",
    "cera liquida": "limpeza",

    "cafe": "alimento", "acucar": "alimento", "arroz": "alimento", "feijao": "alimento",
    "leite": "alimento", "farinha de trigo": "alimento", "macarrao": "alimento",
    "biscoito": "alimento", "bolacha": "alimento", "agua mineral": "alimento",
    "achocolatado": "alimento", "oleo de soja": "alimento",

    "areia": "construcao", "brita": "construcao", "tijolo": "construcao", "telha": "construcao",
    "betoneira": "construcao",

    "furadeira": "ferramentas", "parafusadeira": "ferramentas", "esmerilhadeira": "ferramentas",
    "lixadeira": "ferramentas", "martelo": "ferramentas", "marreta": "ferramentas",
    "alicate": "ferramentas", "chave de fenda": "ferramentas", "trena": "ferramentas",
    "chave inglesa": "ferramentas", "chave allen": "ferramentas", "torquesa": "ferramentas",
    "serra tico tico": "ferramentas", "esmeril": "ferramentas", "soprador termico": "ferramentas",
    "arame": "ferramentas", "fechadura": "ferramentas", "cadeado": "ferramentas",
    "cabo de aco": "ferramentas", "escada": "ferramentas", "carrinho de mao": "ferramentas",
    "dobradica": "ferramentas", "serra circular": "ferramentas", "serrote": "ferramentas",
    "enxada": "ferramentas", "picareta": "ferramentas",

    "mangueira": "hidraulico", "caixa dagua": "hidraulico", "caixa de agua": "hidraulico",
    "sifao": "hidraulico", "cano": "hidraulico",

    "filtro de linha": "eletro", "benjamin": "eletro", "plugue": "eletro",
    "eletrocalha": "eletro", "quadro de distribuicao": "eletro",
    "haste de aterramento": "eletro", "fita isolante": "eletro",

    "respirador": "epi", "abafador de ruido": "epi", "avental": "epi",
    "touca descartavel": "epi", "jaleco": "epi",

    "termometro": "medicamento", "oximetro": "medicamento", "aparelho de pressao": "medicamento",
    "esfigmomanometro": "medicamento", "atadura": "medicamento", "esparadrapo": "medicamento",
    "algodao hidrofilo": "medicamento", "curativo": "medicamento", "nebulizador": "medicamento",
    "glicosimetro": "medicamento", "colar cervical": "medicamento",

    "fralda descartavel": "medicamento", "fralda geriatrica": "medicamento",

    "rolo de pintura": "tinta", "massa corrida": "tinta", "massa acrilica": "tinta",
    "selador": "tinta",

    "bateria automotiva": "autopeca", "filtro de oleo": "autopeca",
    "pastilha de freio": "autopeca", "amortecedor": "autopeca",
    "vela de ignicao": "autopeca", "correia dentada": "autopeca",

    "papel para impressao": "escritorio", "papel de impressao": "escritorio",
    "papel termico": "escritorio", "bobina termica": "escritorio", "bobina de papel": "escritorio",
    "papel fotografico": "escritorio", "papel almaco": "escritorio", "papel cartao": "escritorio",
    "papel kraft": "escritorio", "papel couche": "escritorio", "papel verge": "escritorio",
    "caderneta": "escritorio", "material grafico": "escritorio", "materiais graficos": "escritorio",
    "banner": "escritorio", "pincel atomico": "escritorio", "marca texto": "escritorio",
    "fita adesiva": "escritorio", "fita crepe": "escritorio", "pasta catalogo": "escritorio",
    "pasta az": "escritorio", "bloco de anotacoes": "escritorio", "livro ata": "escritorio",
    "pincel marcador": "escritorio", "cola escolar": "escritorio", "giz de cera": "escritorio",
    "caneta esferografica": "escritorio", "lapiseira": "escritorio", "grampeador": "escritorio",
    "perfurador": "escritorio", "prancheta": "escritorio", "pasta arquivo": "escritorio",

    "sabao em po": "limpeza", "sabao liquido": "limpeza", "sabao em barra": "limpeza",
    "alcool em gel": "limpeza", "alcool gel": "limpeza", "limpa vidro": "limpeza",
    "limpador multiuso": "limpeza", "desodorizador sanitario": "limpeza",
    "pano multiuso": "limpeza", "esponja de aco": "limpeza", "cera para piso": "limpeza",
    "pano de limpeza": "limpeza", "agua sanitaria": "limpeza",

    "sal refinado": "alimento", "sal de cozinha": "alimento", "oleo de cozinha": "alimento",
    "extrato de tomate": "alimento", "molho de tomate": "alimento", "cafe soluvel": "alimento",
    "cafe em po": "alimento", "po de cafe": "alimento", "tempero completo": "alimento",
    "farinha de mandioca": "alimento", "leite em po": "alimento", "leite condensado": "alimento",
    "fuba": "alimento", "amido de milho": "alimento",

    "cabo pp": "eletro", "cabo paralelo": "eletro", "soquete": "iluminacao",
    "lampada led": "iluminacao", "lampada fluorescente": "iluminacao", "painel led": "iluminacao",

    "toner": "informatica", "cartucho de tinta": "informatica", "cartucho de toner": "informatica",

    "protetor facial": "epi", "luva nitrilica": "epi", "sapato de seguranca": "epi",
    "perneira": "epi", "cinto de seguranca": "epi",

    "luva de procedimento": "epi",
    "mascara cirurgica": "medicamento", "avental cirurgico": "medicamento",
    "compressa de gaze": "medicamento", "cateter": "medicamento", "escalpe": "medicamento",
}

_CHAVES = sorted(PALAVRA_TO_CATEGORIA.keys(), key=len, reverse=True)

def palavra_para_categoria(palavra):
    p = _norm(palavra)
    if not p:
        return None
    if p in CODIGOS:
        return p
    if p in PALAVRA_TO_CATEGORIA:
        return PALAVRA_TO_CATEGORIA[p]

    for chave in _CHAVES:
        if chave in p or p in chave:
            return PALAVRA_TO_CATEGORIA[chave]
    return None

def palavras_para_categorias(palavras):
    out = set()
    for w in (palavras or []):
        c = palavra_para_categoria(w)
        if c:
            out.add(c)
    return out

TERMOS_AMBIGUOS_VOCAB = {

    "poste", "porta", "portas", "corda", "corrente", "chapa", "cobertura", "container", "conteiner",
    "lona", "palco", "guia", "vaso", "tampas", "fiel", "agricolas", "alavanca", "transformador",
    "emulsao", "sulfato", "peca", "pecas",

    "bola", "caneca", "colher", "trofeu", "artesanato", "adesivo", "bobina", "bobinas", "pedestal",
    "documento", "grafico", "impresso", "quadro",

    "recipiente", "estacao", "licenca", "internet", "extensao", "suprimentos", "turbidimetro",
    "copo", "saco", "toalha", "lixa", "banco", "caixa", "ergonomico", "aditivo", "colorimetro",

    "registro", "base", "terminal",
}

_VOCAB_DB = {}
_VOCAB_EXTRA = {}
_PALAVRA_EFETIVA = dict(PALAVRA_TO_CATEGORIA)
_CHAVES_EFETIVAS = list(_CHAVES)

def _rebuild_efetiva():
    global _PALAVRA_EFETIVA, _CHAVES_EFETIVAS
    m = dict(PALAVRA_TO_CATEGORIA)
    m.update(_VOCAB_DB)
    m.update(_VOCAB_EXTRA)
    _PALAVRA_EFETIVA = m
    _CHAVES_EFETIVAS = sorted(m.keys(), key=len, reverse=True)

def registrar_vocabulario_extra(mapa):
    global _VOCAB_EXTRA
    novo = {}
    for termo, cat in (mapa or {}).items():
        t = _norm(termo)
        c = (cat or "").strip().lower()
        if not t or c not in CODIGOS:
            continue
        if " " not in t and t in TERMOS_AMBIGUOS_VOCAB:
            continue
        novo[t] = c
    if novo != _VOCAB_EXTRA:
        _VOCAB_EXTRA = novo
        _rebuild_efetiva()
    return len(_VOCAB_EXTRA)

def carregar_vocabulario_db(cfg):
    global _VOCAB_DB
    try:
        from agente_utils import sb_get

        rows, _off = [], 0
        while True:
            _b = sb_get(cfg, "vocabulario_categoria?status=eq.ativo&select=termo,categoria"
                             f"&order=termo.asc&limit=1000&offset={_off}") or []
            rows += _b
            if len(_b) < 1000:
                break
            _off += 1000
        novo = {}
        for r in rows:
            t = _norm(r.get("termo") or "")
            c = (r.get("categoria") or "").strip().lower()

            if t and c in CODIGOS and t not in TERMOS_AMBIGUOS_VOCAB:
                novo[t] = c
        _VOCAB_DB = novo
        _rebuild_efetiva()
    except Exception:
        pass
    return len(_VOCAB_DB)

_RE_FRASE_CACHE: dict[str, "re.Pattern"] = {}

def _frase_regex(chave):
    r = _RE_FRASE_CACHE.get(chave)
    if r is None:
        partes = []
        for t in chave.split():
            e = re.escape(t)
            if len(t) <= 2:
                partes.append(e)
            elif t.endswith(("al", "el", "ol", "ul")):

                partes.append(re.escape(t[:-1]) + r"(?:l|is)")
            elif t.endswith("il"):
                partes.append(re.escape(t[:-1]) + r"(?:l|s|eis)")
            elif t.endswith("ao"):
                partes.append(re.escape(t[:-2]) + r"(?:ao|oes|aes|aos)")
            elif t.endswith("m"):
                partes.append(re.escape(t[:-1]) + r"(?:m|ns)")
            elif t.endswith(("r", "z", "s")):
                partes.append(e + r"(?:es)?")
            else:
                partes.append(e + r"s?")
        r = re.compile(r"\b" + r"\s+".join(partes) + r"\b")
        _RE_FRASE_CACHE[chave] = r
    return r

def _classificar_com(objeto, palavra_map, chaves):
    o = _norm(objeto)
    o = re.sub(r"\bsem\s+\w+", " ", o)
    frases_matched = []
    out = set()
    for chave in chaves:
        if " " in chave:

            if chave in o or _frase_regex(chave).search(o):
                out.add(palavra_map[chave])
                frases_matched.append(chave)
    for chave in chaves:
        if " " in chave:
            continue
        if any(re.search(r"\b" + re.escape(chave) + r"(s|es)?\b", fr) for fr in frases_matched):
            continue
        if re.search(r"\b" + re.escape(chave) + r"(s|es)?\b", o):
            out.add(palavra_map[chave])
    return out

def termo_rescata(termo, categoria, objeto):
    t = _norm(termo)
    c = (categoria or "").strip().lower()
    if not t or c not in CODIGOS:
        return False
    m = dict(PALAVRA_TO_CATEGORIA)
    m[t] = c
    chaves = sorted(m.keys(), key=len, reverse=True)
    return c in _classificar_com(objeto, m, chaves)

def objeto_para_categorias(objeto):
    cats = _classificar_com(objeto, _PALAVRA_EFETIVA, _CHAVES_EFETIVAS)
    return _suprimir_consumivel_se_continente(objeto, cats)

_CONTINENTES = {"porta", "suporte", "dispenser", "organizador", "saboneteira", "porta-objetos",
                "porta-sabao", "porta-detergente"}
_CONSUMIVEIS = {"limpeza", "cosmetico", "alimento", "farmaco", "medicamento"}

def _suprimir_consumivel_se_continente(objeto, cats):
    if not cats or not (cats & _CONSUMIVEIS):
        return cats
    tokens = _norm(objeto).split()
    head = tokens[0] if tokens else ""
    if head in _CONTINENTES or head.startswith("porta-"):
        return cats - _CONSUMIVEIS
    return cats

CATEGORIAS_FORM_TO_CANONICA = {

    "eletrico": "eletro", "iluminacao": "iluminacao", "eletrodomesticos": "eletrodomestico",

    "ferramentas": "ferramentas", "hidraulico": "hidraulico", "construcao": "construcao",
    "pneus": "pneu", "autopecas": "autopeca", "automotivo": "autopeca",
    "tintas": "tinta",
    "papelaria": "escritorio",
    "limpeza": "limpeza", "cosmeticos": "cosmetico",
    "tech": "informatica",
    "moveis": "mobiliario",
    "saude_ortopedico": "medicamento",
    "alimentos": "alimento",
    "embalagens": "descartavel", "festas": "descartavel", "epi": "epi",

    "descartaveis": "descartavel",
    "outros": None,
}

def form_para_canonicas(categorias_form):
    out = set()
    for c in (categorias_form or []):
        canon = CATEGORIAS_FORM_TO_CANONICA.get((c or "").strip().lower())
        if canon:
            out.add(canon)
    return out

ESCOPO_FRASE_POR_FORM = {
    "eletrico":         "material elétrico predial (cabos, disjuntores, tomadas)",
    "iluminacao":       "iluminação (lâmpadas, luminárias, refletores)",

    "ferramentas":      ("ferragens, ferramentas manuais E ELÉTRICAS (furadeira, parafusadeira, "
                         "esmerilhadeira, lixadeira, alicate, chave, martelo) e ACESSÓRIOS de "
                         "ferramenta (disco de corte, disco diamantado, broca, bit, lixa, serra)"),
    "hidraulico":       "material hidráulico (tubos, conexões, registros, torneiras)",
    "papelaria":        "papelaria e material de expediente (papel, canetas, pastas, arquivo)",
    "limpeza":          "material de limpeza",
    "cosmeticos":       "higiene pessoal (sabonete, shampoo)",
    "tech":             "periféricos e suprimentos de informática (mouse, teclado, cabos, pendrive, cartucho, toner)",
    "descartaveis":     "descartáveis (copos, luvas, sacos de lixo, embalagens)",
    "epi":              "EPI e uniformes",
    "construcao":       "materiais de construção",
    "tintas":           "tintas, vernizes e material de pintura",
    "moveis":           "móveis",
    "eletrodomesticos": "eletrodomésticos de linha",
    "pneus":            "pneus e câmaras de ar",
    "autopecas":        "peças e acessórios automotivos",
    "alimentos":        "gêneros alimentícios",
    "saude_ortopedico": "artigos médicos e ortopédicos (não fármacos)",
    "embalagens":       "embalagens",
    "festas":           "descartáveis de festa",
}

_ROTULOS_ATRIBUTO = {
    "classe", "sistema", "tipo", "material", "aspecto", "velocidade", "temperatura",
    "capacidade", "grau", "nivel", "modo", "forma", "faixa", "indice", "teor", "prazo",
    "quantidade", "unidade", "padrao", "caracteristica", "caracteristicas", "componentes",
    "apresentacao", "composicao", "acabamento", "dimensoes", "potencia", "tensao",
}

def nome_produto_do_item(descricao, max_palavras=5) -> str:
    d = (descricao or "").strip()
    if not d:
        return ""
    d = re.split(r"[,;]", d)[0]
    i = d.find(":")
    if i > 0:
        toks = d[:i].split()
        if len(toks) > 1:
            toks = toks[:-1]
            if len(toks) > 1 and _norm(toks[-1]) in _ROTULOS_ATRIBUTO:
                toks = toks[:-1]
        d = " ".join(toks)
    return " ".join(d.split()[:max_palavras]).strip(" .-–:")

def escopo_texto_compor(categorias_form, excecoes_texto="", keywords_por_categoria=None):
    kws = keywords_por_categoria or {}
    frases = []
    for c in sorted(set(categorias_form or [])):
        c = (c or "").strip()
        if not c:
            continue
        base = ESCOPO_FRASE_POR_FORM.get(c.lower(), c)
        lista = [str(k).strip() for k in (kws.get(c) or kws.get(c.lower()) or []) if str(k).strip()]
        if lista:
            base += (" — desta categoria vendo EXCLUSIVAMENTE: " + ", ".join(lista)
                     + " (qualquer outro produto desta categoria está FORA)")
        frases.append(base)
    partes = []
    if frases:
        partes.append("Vendo material de consumo padrão de catálogo: " + "; ".join(frases) + ".")
    return "\n".join(partes)

def categorias_com_fallback(cfg, texto, confianca_min=0.6):
    cats = objeto_para_categorias(texto)
    if cats:
        return cats
    if not (texto or "").strip() or cfg is None:
        return set()
    try:
        from agente_utils import call_deepseek, log
        resp = call_deepseek("classificar_categoria_produto",
                             {"descricao": str(texto)[:1200]}, timeout=60) or {}
        cat = resp.get("categoria")
        conf = float(resp.get("confianca") or 0)
        if cat in CODIGOS and conf >= confianca_min:
            log(f"[categoria-fallback] DeepSeek classificou '{str(texto)[:60]}…' → "
                f"{cat} (conf {conf:.2f}) — hueco do dicionário")
            return {cat}
    except Exception:
        pass
    return set()

def categoria_comum_lote(descricoes):
    cats = [c for c in (objeto_para_categorias(d or "") for d in (descricoes or [])) if c]
    if not cats:
        return None
    return set.intersection(*cats)
