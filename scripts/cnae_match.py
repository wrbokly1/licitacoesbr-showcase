import re
import unicodedata

def _normalizar(texto):
    if not texto:
        return ""
    txt = unicodedata.normalize("NFKD", str(texto))
    txt = "".join(c for c in txt if not unicodedata.combining(c))
    return re.sub(r"[-–—/]+", " ", txt.lower())

SERVICO_PATTERNS = [

    "prestacao de servico", "prestação de serviço",
    "prestacao de servicos", "prestação de serviços",
    "execucao de servico", "execução de serviço",
    "execucao de obra", "execução de obra",
    "contratacao de servico", "contratação de serviço",
    "contratacao de servicos", "contratação de serviços",
    "contratacao de empresa", "contratação de empresa",
    "contratacao de empresas", "contratação de empresas",
    "empresa para limpeza", "empresa para vigilancia", "empresa para vigilância",
    "empresa especializada", "empresa especializada em",
    "contratacao global", "contratação global",
    "servico especializado", "serviço especializado",
    "servico de", "serviço de",
    "servico para", "serviço para",
    "servicos graficos", "serviços gráficos",
    "servicos de pessoa", "serviços de pessoa",
    "servicos de terceiros", "serviços de terceiros",
    "pecas e servicos", "peças e serviços",
    "produtos e servicos", "produtos e serviços",
    "fornecimento e instalacao", "fornecimento e instalação",
    "compra e instalacao", "compra e instalação",
    "outros servicos", "outros serviços",
    "outros service", "outros service",
    "registro de precos para a contratacao", "registro de preços para a contratação",

    "chamada publica", "chamada pública",
    "agricultura familiar",

    "servico de manutencao", "serviço de manutenção",
    "servicos de manutencao", "serviços de manutenção",
    "contratacao de manutencao", "contratação de manutenção",
    "manutencao mecanica", "manutenção mecânica",
    "manutencao predial", "manutenção predial",
    "manutencao corretiva", "manutenção corretiva",
    "manutencao preventiva", "manutenção preventiva",
    "manutencao do veiculo", "manutenção do veículo",
    "manutencao da rede", "manutenção da rede",
    "manutencao da impressora", "manutenção da impressora",
    "manutencao do ar condicionado", "manutenção do ar condicionado",
    "manutencao com fornecimento", "manutenção com fornecimento",
    "manutencao veicular", "manutenção veicular",
    "manutencao de camaras", "manutenção de câmaras",
    "manutencao de equipamentos", "manutenção de equipamentos",
    "manutencao em geral", "manutenção em geral",

    "conserto", "consertos", "conserto de",
    "servico de reparo", "serviço de reparo",
    "servicos de reparo", "serviços de reparo",
    "reparo predial", "reparo veicular", "reparos prediais",
    "mao de obra", "mão de obra",
    "revisao programada", "revisão programada",
    "revisao do veiculo", "revisão do veículo",
    "revisao mecanica", "revisão mecânica",
    "troca de oleo", "troca de óleo",
    "troca da correia", "troca de correia",
    "troca de pneu", "troca de pneus",
    "lubrificacao", "lubrificação",

    "servico de balanceamento", "serviço de balanceamento",
    "servico de alinhamento", "serviço de alinhamento",
    "pintura predial", "pintura veicular",
    "servico de pintura", "serviço de pintura",

    "servico de lavagem", "serviço de lavagem", "lavagem de veiculo", "lavagem de veículo",
    "lavanderia",

    "desinfeccao de enxoval", "desinfecção de enxoval",

    "servico de limpeza", "serviço de limpeza",
    "servicos de limpeza", "serviços de limpeza",
    "contratacao de limpeza", "contratação de limpeza",
    "limpeza terceirizada", "limpeza predial", "limpeza hospitalar",
    "limpeza urbana", "limpeza pública", "limpeza publica",
    "limpeza de imovel", "limpeza de imóvel", "limpeza de fossa",
    "empresa de limpeza", "empresas de limpeza",
    "higienizacao predial", "higienização predial",
    "servico de higienizacao", "serviço de higienização",
    "vigilancia", "vigilância", "seguranca patrimonial", "segurança patrimonial",
    "transporte de", "transporte escolar", "transporte de pacientes",
    "locacao de", "locação de", "aluguel de",
    "cessao de uso", "cessão de uso",
    "consultoria", "assessoria", "diagnostico", "diagnóstico",
    "auditoria", "perícia", "laudo tecnico", "laudo técnico",
    "treinamento", "capacitacao", "capacitação", "curso de",
    "cursos de", "palestra", "workshop", "oficina de",
    "elaboracao de", "elaboração de",
    "elaboracao do", "elaboração do",
    "projeto basico", "projeto básico", "projeto executivo",
    "engenharia especializada", "engenharia consultiva",
    "ppci", "alvara de bombeiros", "alvará de bombeiros",
    "fiscalizacao", "fiscalização", "gerenciamento de obra",

    "servico de reforma", "serviço de reforma",
    "contratacao de reforma", "contratação de reforma",
    "reforma predial", "reforma do predio", "reforma do prédio",
    "reforma da escola", "reforma do hospital", "reforma da unidade",
    "ampliacao predial", "ampliação predial",
    "servico de construcao", "serviço de construção",
    "obras e servicos", "obras e serviços",
    "edificacao predial", "edificação predial",

    "instalacao de piso", "instalação de piso",
    "instalacao eletrica", "instalação elétrica",
    "instalacao predial", "instalação predial",
    "confeccao e instalacao", "confecção e instalação",

    "atendimento psicologico", "atendimento psicológico",
    "atendimento medico", "atendimento médico",
    "atendimento odontologico", "atendimento odontológico",
    "atendimento de saude", "atendimento de saúde",
    "consultoria", "assessoria",
    "parecer tecnico", "parecer técnico",
    "laudo tecnico", "laudo técnico",
    "avaliacao tecnica", "avaliação técnica",
    "palestra", "treinamento", "capacitacao", "capacitação", "workshop",
    "curso de", "cursos de",

    "vigilancia", "vigilância", "seguranca patrimonial", "segurança patrimonial",
    "limpeza terceirizada", "limpeza de imovel", "limpeza de imóvel",
    "desinsetizacao", "desinsetização", "dedetizacao", "dedetização",
    "controle de pragas",

    "transporte escolar", "transporte de passageiros", "transporte de pacientes",
    "transporte de pessoas",
    "locacao de", "locação de",
    "aluguel de", "aluguel social",

    "confeccao de cracha", "confecção de crachá",
    "confeccao de uniforme", "confecção de uniforme",
    "confeccao de letreiros", "confecção de letreiros",
    "confeccao de adesivos", "confecção de adesivos",
    "confeccao de placa", "confecção de placa",
    "servicos graficos", "serviços gráficos",
    "impressao grafica", "impressão gráfica",
    "artes graficas", "artes gráficas",

    "licenca de software", "licença de software",
    "licenciamento de software",
    "licenciamento ambiental",
    "renovacao de licenca", "renovação de licença",
    "fornecimento de licenca", "fornecimento de licença",

    "sonorizacao", "sonorização",
    "cobertura fotografica", "cobertura fotográfica",
    "filmagem",

    "coleta de sangue", "coleta de material biologico", "coleta de material biológico",
    "analise clinica", "análise clínica",
    "exame laboratorial",

    "alimentacao preparada", "alimentação preparada",
    "fornecimento de alimentacao", "fornecimento de alimentação",
    "refeicao pronta", "refeição pronta",
    "marmita", "buffet", "catering",

    "obra de", "obra civil", "obras civis",
    "servico de obra", "serviço de obra",
    "execucao de obra", "execução de obra",

    "gestao de residuos", "gestão de resíduos",
    "coleta de residuos", "coleta de resíduos",
    "adesao a", "adesão a",
]

COMPRA_PATTERNS = [
    "aquisicao", "aquisição",
    "compra de", "compra parcelada", "compra emergencial",
    "fornecimento de material", "fornecimento de materiais",
    "fornecimento de produto", "fornecimento de produtos",
    "fornecimento de equipamento", "fornecimento de equipamentos",
    "fornecimento de bens",
    "fornecimento de insumo", "fornecimento de insumos",
    "fornecimento de peca", "fornecimento de peça",
    "fornecimento de pecas", "fornecimento de peças",
    "registro de precos para aquisicao", "registro de preços para aquisição",
    "aquisicao parcelada", "aquisição parcelada",
    "material de", "materiais de",
    "kit de", "kit para",
]

CNAE_PRODUTO_KEYWORDS = {

    "4530": ["peca", "pecas", "peça", "peças", "acessorio", "acessorios", "acessório", "acessórios",
             "autopeca", "autopecas", "pneu", "pneus", "pneumatico", "pneumaticos",
             "filtro", "filtros", "bateria", "baterias", "amortecedor", "amortecedores",
             "farol", "farois", "faróis", "lanterna", "lanternas", "freio", "freios",
             "embreagem", "junta", "juntas", "rolamento", "rolamentos",
             "correia", "correias", "vela", "velas", "fluido", "pastilha", "pastilhas",
             "disco", "discos", "veiculo", "veículo", "veiculos", "veículos",
             "automotivo", "automotivos", "automotiva", "automotivas"],
    "4729": ["alimento", "alimentos", "alimenticio", "alimentício", "alimenticios", "alimentícios",
             "generos alimenticios", "gêneros alimentícios", "arroz", "feijao", "feijão", "leite",
             "merenda", "merenda escolar", "cesta basica", "cesta básica", "cestas basicas",
             "cestas básicas", "genero alimenticio", "gênero alimentício"],
    "4741": ["tinta", "tintas", "verniz", "vernizes", "solvente", "solventes",
             "esmalte", "esmaltes", "thinner", "primer", "pincel", "pinceis", "pincéis",
             "material para pintura", "materiais para pintura"],
    "4742": ["material eletrico", "material elétrico", "materiais eletricos", "materiais elétricos",
             "material de iluminacao", "material de iluminação",
             "fio eletrico", "fio elétrico", "fios eletricos", "fios elétricos",
             "cabo eletrico", "cabo elétrico", "cabos eletricos", "cabos elétricos",
             "cabo", "cabos", "fio", "fios",
             "disjuntor", "disjuntores", "tomada", "tomadas",
             "interruptor", "interruptores", "lampada", "lâmpada", "lampadas", "lâmpadas",
             "luminaria", "luminárias", "reator", "reatores", "conduite", "conduites",
             "extensao eletrica", "extensão elétrica", "fita isolante", "led",
             "rede eletrica", "rede elétrica", "iluminacao publica", "iluminação pública",
             "iluminacao", "iluminação"],
    "4744": ["ferragem", "ferragens", "ferramenta", "ferramentas",
             "parafuso", "parafusos", "porca", "porcas", "arruela", "arruelas",
             "prego", "pregos", "rebite", "rebites",
             "alicate", "alicates", "martelo", "martelos", "furadeira", "furadeiras",
             "serra", "serras", "torneira", "torneiras",
             "registro", "registros", "valvula", "válvula", "valvulas", "válvulas",
             "cano", "canos", "conexao", "conexão", "conexoes", "conexões",
             "tubo de pvc", "tubos de pvc", "material hidraulico", "material hidráulico",
             "materiais hidraulicos", "materiais hidráulicos",
             "material para manutencao", "material para manutenção",
             "materiais para manutencao", "materiais para manutenção"],
    "4751": ["informatica", "informática", "computador", "computadores",
             "notebook", "notebooks", "monitor", "monitores",
             "teclado", "teclados", "mouse",
             "impressora", "impressoras", "toner", "toners", "cartucho", "cartuchos",
             "memoria ram", "memória ram", "memorias ram", "memórias ram",
             "roteador", "roteadores", "switch", "cabo de rede", "cabos de rede",
             "estabilizador", "estabilizadores",
             "nobreak", "nobreaks", "perifericos", "periféricos", "periferico", "periférico"],
    "4753": ["eletrodomestico", "eletrodoméstico", "eletrodomesticos", "eletrodomésticos",
             "geladeira", "geladeiras", "fogao", "fogão", "fogoes", "fogões",
             "microondas", "lavadora", "lavadoras", "secadora", "secadoras",
             "freezer", "freezers", "ar condicionado", "ares condicionados",
             "ventilador", "ventiladores", "televisor", "televisores", "televisao", "televisão",
             "liquidificador", "liquidificadores", "batedeira", "batedeiras",
             "cafeteira", "cafeteiras", "forno eletrico", "forno elétrico",
             "fornos eletricos", "fornos elétricos"],
    "4754": ["movel", "móvel", "moveis", "móveis", "mobiliario", "mobiliário",
             "cadeira", "cadeiras", "poltrona", "poltronas", "mesa", "mesas",
             "armario", "armário", "armarios", "armários", "estante", "estantes",

             "longarina", "longarinas", "sofa", "sofá", "sofas", "sofás",
             "cama", "camas", "colchao", "colchão", "colchoes", "colchões",
             "iluminacao", "iluminação"],
    "4761": ["papelaria", "papel sulfite", "papel a4", "papel oficio", "papel ofício",
             "papel", "papeis", "papéis", "caderno", "cadernos",
             "caneta", "canetas", "lapis", "lápis", "borracha", "borrachas",
             "regua", "régua", "reguas", "réguas", "tesoura", "tesouras",
             "cola", "marcador", "marcadores",
             "pasta", "pastas", "fichario", "fichário", "ficharios", "fichários",
             "agenda", "agendas", "envelope", "envelopes", "grampo", "grampos",
             "clipe", "clipes", "grampeador", "grampeadores",
             "perfurador", "perfuradores",
             "material escolar", "materiais escolares",
             "material de escritorio", "material de escritório",
             "materiais de escritorio", "materiais de escritório",
             "material de expediente", "materiais de expediente",
             "material didatico", "material didático",
             "material de papelaria", "materiais de papelaria"],
    "4772": ["cosmetico", "cosmético", "cosmeticos", "cosméticos",
             "perfumaria", "perfume", "perfumes",
             "shampoo", "sabonete", "sabonetes",
             "creme dental", "cremes dentais", "escova de dente", "escovas de dente",
             "papel higienico", "papel higiênico", "papeis higienicos", "papéis higiênicos",
             "absorvente", "absorventes", "fralda", "fraldas",
             "desodorante", "desodorantes", "hidratante", "hidratantes",
             "higiene pessoal", "produtos de higiene", "material de higiene",
             "materiais de higiene"],
    "4773": ["artigo medico", "artigo médico", "artigos medicos", "artigos médicos",
             "ortopedico", "ortopédico", "ortopedicos", "ortopédicos",
             "muleta", "muletas", "andador", "andadores", "cadeira de rodas",
             "bengala", "bengalas", "curativo", "curativos",
             "gaze", "gazes", "atadura", "ataduras",
             "esparadrapo", "esparadrapos",
             "termometro", "termômetro", "termometros", "termômetros",
             "estetoscopio", "estetoscópio", "estetoscopios", "estetoscópios",
             "luva", "luvas", "luva de procedimento", "luvas de procedimento",
             "mascara cirurgica", "máscara cirúrgica", "mascaras cirurgicas", "máscaras cirúrgicas",
             "mascara descartavel", "máscara descartável",
             "seringa", "seringas", "agulha", "agulhas",
             "maca", "macas",
             "kit primeiros socorros", "material hospitalar", "materiais hospitalares",
             "material medico", "material médico", "materiais medicos", "materiais médicos",
             "material descartavel", "material descartável",

             "luva cirurgica", "luva cirúrgica"],
    "4789": ["saneante", "saneantes",
             "desinfetante", "desinfetantes",
             "detergente", "detergentes",
             "agua sanitaria", "água sanitária",
             "sabao", "sabão", "saboes", "sabões",
             "alcool em gel", "álcool em gel", "alcool gel", "álcool gel",
             "alcool 70", "álcool 70", "alcool", "álcool",
             "vassoura", "vassouras", "rodo", "rodos", "balde", "baldes",
             "pano de chao", "pano de chão", "panos de chao", "panos de chão",
             "material de limpeza", "materiais de limpeza",
             "produto de limpeza", "produtos de limpeza",
             "limpeza", "higienizacao", "higienização",
             "amaciante", "amaciantes", "lava-roupas", "lava roupas",
             "limpa-vidros", "limpa vidros", "limpador", "limpadores",
             "multiuso", "desengordurante", "desengordurantes",
             "desincrustante", "desincrustantes",
             "sabonete liquido", "sabonete líquido",
             "papel toalha", "papeis toalha", "papéis toalha",
             "saco de lixo", "sacos de lixo", "saco para lixo", "sacos para lixo",
             "lixeira", "lixeiras"],

}

INCOMPATIVEIS_ESPECIFICOS = {

    "gas comprimido": "Gás comprimido (CNAE 4784-9)",
    "gas liquefeito": "Gás liquefeito (CNAE 4784-9)",
    "gas glp": "Gás GLP (CNAE 4784-9)",
    "gas de cozinha": "Gás de cozinha (CNAE 4784-9)",
    "botijao": "Gás em botijão (CNAE 4784-9)",
    "botijoes": "Gás em botijão (CNAE 4784-9)",
    "gases especiais": "Gases especiais (CNAE 4784-9)",

    "gasolina comum": "Combustível (CNAE 4731)",
    "gasolina aditivada": "Combustível (CNAE 4731)",
    "oleo diesel": "Combustível (CNAE 4731)",
    "óleo diesel": "Combustível (CNAE 4731)",
    "diesel s10": "Combustível (CNAE 4731)",
    "diesel s-10": "Combustível (CNAE 4731)",
    "combustivel": "Combustível (CNAE 4731)",
    "combustível": "Combustível (CNAE 4731)",
    "arla 32": "Aditivo diesel ARLA (CNAE 4731 — fora)",

    "medicamento": "Medicamento (CNAE 4771 farmácia)",
    "remedio": "Remédio (CNAE 4771)",
    "remédio": "Remédio (CNAE 4771)",

    "papel higienico": "Higiene pessoal (CNAE 4772-5/00 — não é saneante; Operador não cobre)",
    "papel higiênico": "Higiene pessoal (CNAE 4772-5/00 — não é saneante; Operador não cobre)",
    "higiene pessoal": "Higiene pessoal (CNAE 4772-5/00 — fora)",
    "shampoo": "Cosmético/higiene pessoal (CNAE 4772 — fora)",
    "sabonete": "Cosmético/higiene pessoal (CNAE 4772 — fora)",
    "creme dental": "Cosmético/higiene pessoal (CNAE 4772 — fora)",
    "pasta de dente": "Cosmético/higiene pessoal (CNAE 4772 — fora)",
    "desodorante": "Cosmético/higiene pessoal (CNAE 4772 — fora)",
    "perfumaria": "Perfumaria (CNAE 4772 — fora)",

    "inseticida": "Controle de pragas/domisanitário (registro ANVISA — fora; não é limpeza)",
    "inseticidas": "Controle de pragas/domisanitário (ANVISA — fora)",
    "cipermetrina": "Inseticida piretroide (controle de pragas ANVISA — fora)",
    "imiprotrina": "Inseticida piretroide (controle de pragas ANVISA — fora)",
    "raticida": "Controle de pragas (ANVISA — fora)",
    "formicida": "Controle de pragas (ANVISA — fora)",
    "cupinicida": "Controle de pragas (ANVISA — fora)",
    "larvicida": "Controle de pragas (ANVISA — fora)",
    "controle de pragas": "Controle de pragas (ANVISA — fora)",
    "dedetizacao": "Dedetização (controle de pragas — fora)",
    "dedetização": "Dedetização (controle de pragas — fora)",

    "cimento": "Material de construção pesado (CNAE 4744-0/05)",
    "tijolo": "Material de construção (CNAE 4744-0/05)",
    "areia para construcao": "Construção (CNAE 4744-0/05)",
    "brita para construcao": "Construção (CNAE 4744-0/05)",
    "pedra para construcao": "Construção (CNAE 4744-0/05)",
    "porcelanato": "Material de construção/revestimento (CNAE 4744-0/05)",
    "material de construcao": "Material de construção genérico (fora — só ferragens/hidráulico)",
    "materiais de construcao": "Material de construção genérico (fora)",
    "poste de concreto": "Poste de concreto (construção pesada)",
    "postes de concreto": "Poste de concreto (construção pesada)",
    "piso laminado": "Piso/revestimento (construção 4744-0/05)",
    "portao de garagem": "Portão (serralheria/construção)",
    "telha": "Telha (construção 4744-0/05)",
    "telhas": "Telha (construção 4744-0/05)",

    "placa de forro": "Forro (construção 4744-0/05)",
    "placas de forro": "Forro (construção 4744-0/05)",
    "capacho": "Capacho/tapete (têxtil/decoração — fora)",
    "capachos": "Capacho/tapete (têxtil/decoração — fora)",
    "para a construcao": "Obra/construção (CNAE 4744-0/05 — fora; allowlist protege ferragens)",
    "para construcao": "Obra/construção (CNAE 4744-0/05 — fora; allowlist protege ferragens)",

    "tenda": "Tendas/eventos (fora do escopo)",
    "tendas": "Tendas/eventos (fora do escopo)",

    "vidro": "Vidraçaria (CNAE 4743 — fora do escopo de Operador)",
    "vidros": "Vidraçaria (CNAE 4743 — fora do escopo de Operador)",
    "espelho": "Vidraçaria/espelho (CNAE 4743 — fora)",
    "espelhos": "Vidraçaria/espelho (CNAE 4743 — fora)",
    "vidracaria": "Vidraçaria (CNAE 4743 — fora)",

    "livro": "Livraria (CNAE 4761-0/01 — Operador tem papelaria /03, não livros)",
    "livros": "Livraria (CNAE 4761-0/01 — Operador tem papelaria /03, não livros)",
    "literatura": "Livraria/literatura (CNAE 4761-0/01 — fora)",

    "semente": "Sementes/agro (CNAE 4623 — fora)",
    "sementes": "Sementes/agro (CNAE 4623 — fora)",
    "muda de planta": "Mudas/agro (CNAE 4623 — fora)",
    "mudas de planta": "Mudas/agro (CNAE 4623 — fora)",
    "herbicida": "Defensivo agrícola (CNAE 4683 — fora)",
    "herbicidas": "Defensivo agrícola (CNAE 4683 — fora)",
    "inseticida agricola": "Defensivo agrícola (CNAE 4683 — fora)",
    "fungicida": "Defensivo agrícola (CNAE 4683 — fora)",
    "adubo": "Adubo/fertilizante (CNAE 4683 — fora)",
    "adubos": "Adubo/fertilizante (CNAE 4683 — fora)",
    "fertilizante": "Fertilizante (CNAE 4683 — fora)",
    "fertilizantes": "Fertilizante (CNAE 4683 — fora)",
    "espalhante adesivo": "Defensivo agrícola (CNAE 4683 — fora)",

    "uniforme": "Têxtil/vestuário (CNAE 4781 — fora)",
    "uniformes": "Têxtil/vestuário (CNAE 4781 — fora)",
    "camiseta": "Têxtil/vestuário (CNAE 4781 — fora)",
    "camisetas": "Têxtil/vestuário (CNAE 4781 — fora)",
    "camisa polo": "Têxtil/vestuário (CNAE 4781 — fora)",
    "camisas polo": "Têxtil/vestuário (CNAE 4781 — fora)",
    "vestuario": "Têxtil/vestuário (CNAE 4781 — fora)",
    "farda": "Têxtil/fardamento (CNAE 4781 — fora)",
    "fardamento": "Têxtil/fardamento (CNAE 4781 — fora)",
    "roupa de inverno": "Têxtil/vestuário (CNAE 4781 — fora)",
    "roupas de inverno": "Têxtil/vestuário (CNAE 4781 — fora)",

    "bandeira": "Bandeiras/brindes (fora do escopo)",
    "bandeiras": "Bandeiras/brindes (fora do escopo)",
    "estandarte": "Bandeiras/estandartes (fora)",
    "estandartes": "Bandeiras/estandartes (fora)",
    "flamula": "Bandeiras/flâmulas (fora)",
    "flamulas": "Bandeiras/flâmulas (fora)",
    "distintivo": "Distintivos/insígnias (fora)",
    "distintivos": "Distintivos/insígnias (fora)",
    "insignia": "Insígnias (fora)",
    "insignias": "Insígnias (fora)",
    "brinde": "Brindes/premiações (fora)",
    "brindes": "Brindes/premiações (fora)",
    "premiacao": "Premiações/troféus (fora)",
    "premiacoes": "Premiações/troféus (fora)",
    "medalha": "Medalhas/honrarias (fora)",
    "medalhas": "Medalhas/honrarias (fora)",
    "moldura": "Molduras/honrarias (fora)",
    "molduras": "Molduras/honrarias (fora)",
    "honraria": "Honrarias (fora)",
    "honrarias": "Honrarias (fora)",
    "trofeu": "Troféus (fora)",
    "trofeus": "Troféus (fora)",
    "porta diploma": "Porta-diploma/honrarias (fora)",
    "moeda institucional": "Moedas institucionais (fora)",
    "moedas institucionais": "Moedas institucionais (fora)",

    "reagente": "Laboratório/reagentes (CNAE 4644 — fora)",
    "reagentes": "Laboratório/reagentes (CNAE 4644 — fora)",
    "laboratorio": "Material de laboratório (CNAE 4644 — fora)",
    "laboratorial": "Material de laboratório (CNAE 4644 — fora)",
    "laboratoriais": "Material de laboratório (CNAE 4644 — fora)",
    "produto quimico": "Químico industrial (CNAE 4684 — fora, ≠ saneante)",
    "produtos quimicos": "Químico industrial (CNAE 4684 — fora, ≠ saneante)",
    "material quimico": "Químico industrial (CNAE 4684 — fora)",
    "meio de cultura": "Laboratório/meio de cultura (fora)",

    "material esportivo": "Material esportivo (CNAE 4763 — fora)",
    "itens esportivos": "Material esportivo (CNAE 4763 — fora)",
    "halter": "Fitness/musculação (CNAE 4763 — fora)",
    "halteres": "Fitness/musculação (CNAE 4763 — fora)",
    "musculacao": "Fitness/musculação (CNAE 4763 — fora)",

    "instrumento musical": "Instrumentos musicais (CNAE 4756 — fora)",
    "instrumentos musicais": "Instrumentos musicais (CNAE 4756 — fora)",

    "caixa acustica": "Áudio/AV (fora)",
    "microfone": "Áudio/AV (fora)",
    "microfones": "Áudio/AV (fora)",
    "videoconferencia": "Videoconferência/AV (fora)",
    "video conferencia": "Videoconferência/AV (fora)",
    "videomonitoramento": "Videomonitoramento/CFTV (fora)",
    "videoporteiro": "Videoporteiro/CFTV (fora)",
    "camera termografica": "Câmera termográfica/instrumentação (fora)",
    "equipamento de audio": "Áudio/AV (fora)",
    "equipamentos de audio": "Áudio/AV (fora)",

    "certificado digital": "Certificado digital/TI (CNAE 6209 — fora)",
    "certificados digitais": "Certificado digital/TI (CNAE 6209 — fora)",
    "e-cpf": "Certificado digital (fora)",
    "e-cnpj": "Certificado digital (fora)",
    "licenca de software": "Licença de software/TI (fora)",
    "licenca de aplicacao": "Licença de software/TI (fora)",
    "licencas de aplicacao": "Licença de software/TI (fora)",

    "copa e cozinha": "Copa/cozinha/utensílios (fora)",
    "utensilio domestico": "Utensílios domésticos (fora)",
    "utensilios domesticos": "Utensílios domésticos (fora)",
    "garrafa termica": "Garrafa térmica/copa (fora)",
    "colher descartavel": "Descartáveis copa/cozinha (fora)",
    "colheres descartaveis": "Descartáveis copa/cozinha (fora)",

    "opme": "OPME/órtese-prótese (fora)",
    "bolsa para estoma": "Bolsa de estoma/OPME (fora)",
    "bolsa de estoma": "Bolsa de estoma/OPME (fora)",
    "estoma intestinal": "Bolsa de estoma/OPME (fora)",
    "capa esteril": "Capa estéril/OPME (fora)",

    "extintor": "Extintores/segurança (fora — sem CNAE EPI)",
    "extintores": "Extintores/segurança (fora — sem CNAE EPI)",
    "salvamento e resgate": "Salvamento/resgate (fora)",
    "material de salvamento": "Salvamento/resgate (fora)",
}

def _has_pattern(text, pattern):
    if " " in pattern:

        parts = [re.escape(p) + r"\w*" for p in pattern.split()]
        regex = r"\b" + r"\s+".join(parts) + r"\b"
        return bool(re.search(regex, text))
    return bool(re.search(r"\b" + re.escape(pattern) + r"\w*\b", text))

def _detectar_servico(obj_norm):
    found = [p for p in SERVICO_PATTERNS if _has_pattern(obj_norm, p)]
    return found

def _detectar_compra(obj_norm):
    return [p for p in COMPRA_PATTERNS if _has_pattern(obj_norm, p)]

CNAE_QUE_LIBERA = {
    "papel higienico": "4772-5/00",
    "papel higiênico": "4772-5/00",
    "higiene pessoal": "4772-5/00",
    "shampoo": "4772-5/00",
    "sabonete": "4772-5/00",
    "creme dental": "4772-5/00",
    "pasta de dente": "4772-5/00",
    "desodorante": "4772-5/00",
    "perfumaria": "4772-5/00",
}

def _so_digitos(codigo):
    return re.sub(r"\D", "", str(codigo or ""))

def _detectar_incompativel(obj_norm, subcodigos=None):
    tem = subcodigos or set()
    out = []
    for kw, label in INCOMPATIVEIS_ESPECIFICOS.items():
        if not _has_pattern(obj_norm, kw):
            continue
        exige = CNAE_QUE_LIBERA.get(kw)
        if exige and _so_digitos(exige) in tem:
            continue
        out.append((kw, label))
    return out

def _detectar_cnae_match(obj_norm, prefixos_empresa):
    matches = []
    for prefixo in prefixos_empresa:
        kws = CNAE_PRODUTO_KEYWORDS.get(prefixo, [])
        found = [k for k in kws if _has_pattern(obj_norm, k)]
        if found:
            matches.append((prefixo, found))
    return matches

def _match_por_perfil(obj_norm, perfil_matching, vende_servicos):
    inc = [_normalizar(k) for k in (perfil_matching.get("keywords_incluir") or []) if k]
    exc = [_normalizar(k) for k in (perfil_matching.get("keywords_excluir") or []) if k]
    hit_inc = [k for k in inc if k and k in obj_norm]
    hit_exc = [k for k in exc if k and k in obj_norm]

    if not vende_servicos:
        servico_match = _detectar_servico(obj_norm)
        if servico_match and not hit_inc:
            return _result(False, [], list(servico_match)[:3],
                           f"SERVIÇO detectado ('{next(iter(servico_match))}') e o cliente não vende serviços.",
                           0.85)
    if hit_exc and not hit_inc:
        return _result(False, [], hit_exc[:5],
                       f"Keywords de EXCLUSÃO do perfil do cliente: {', '.join(hit_exc[:5])}.",
                       0.8)
    if hit_inc:
        return _result(True, [], hit_inc[:8],
                       f"Match no perfil do cliente via keywords: {', '.join(hit_inc[:5])}.",
                       min(1.0, 0.5 + 0.1 * len(hit_inc)))
    return _result(True, [], [],
                   "Sem match claro no perfil do cliente — dúvida (revisar).", 0.5)

def verificar_compatibilidade_cnae(objeto, cnaes_empresa, *, vende_servicos=False,
                                   perfil_matching=None):
    obj_norm = _normalizar(objeto)
    if not obj_norm:
        return _result(True, [], [], "Objeto vazio — não validado", 0.0)

    if perfil_matching:
        return _match_por_perfil(obj_norm, perfil_matching, vende_servicos)
    if vende_servicos:
        return _result(True, [], [],
                       "Empresa vende serviços e ainda não tem perfil de matching — "
                       "gate produto/serviço não aplica (dúvida).", 0.4)

    prefixos = set()
    subcodigos = set()
    for c in cnaes_empresa or []:
        codigo = c["cnae_codigo"] if isinstance(c, dict) else str(c)
        digits = re.sub(r"\D", "", codigo or "")
        if len(digits) >= 4:
            prefixos.add(digits[:4])
            subcodigos.add(digits)
    if not prefixos:
        return _result(True, [], [], "Empresa sem CNAEs cadastrados — pulando validação", 0.0)

    servico_match = _detectar_servico(obj_norm)
    compra_match = _detectar_compra(obj_norm)
    cnae_matches = _detectar_cnae_match(obj_norm, prefixos)
    primer_80 = obj_norm[:80]

    if servico_match:
        serv_first = next((p for p in servico_match if p in primer_80), None)
        if serv_first:

            servico_nucleo_forte = (
                'servico de', 'serviço de', 'servicos de', 'serviços de',
                'prestacao de servico', 'prestação de serviço',
                'mao de obra', 'mão de obra',
                'execucao de', 'execução de',
                'locacao de', 'locação de', 'aluguel de',
                'consultoria', 'assessoria', 'auditoria',
                'treinamento', 'capacitacao', 'capacitação',
                'projeto basico', 'projeto básico', 'projeto executivo',
                'manutencao mecanica', 'manutenção mecânica',
                'manutencao veicular', 'manutenção veicular',
                'manutencao do veiculo', 'manutenção do veículo',
                'manutencao do ar condicionado', 'manutenção do ar condicionado',
                'manutencao corretiva', 'manutenção corretiva',
                'manutencao preventiva', 'manutenção preventiva',
                'limpeza terceirizada', 'higienizacao predial', 'higienização predial',
                'vigilancia', 'vigilância',
                'reforma predial', 'obra civil',
                'lavagem', 'lavanderia',
            )
            servico_fortes_overridable = (
                'contratacao de empresa', 'contratação de empresa',
                'empresa especializada',
                'empresa para limpeza',
                'pecas e servicos', 'peças e serviços',
                'servicos', 'serviços',
                'transporte', 'construcao', 'construção',
                'curso de', 'cursos de',
                'instalacao de piso', 'instalação de piso',
            )
            eh_nucleo_forte = any(s in primer_80 for s in servico_nucleo_forte)
            eh_forte_overridable = any(s in primer_80 for s in servico_fortes_overridable)

            verbos_compra = ('aquisicao', 'aquisição', 'compra de',
                             'fornecimento de material', 'fornecimento de materiais',
                             'fornecimento de produto', 'fornecimento de produtos',
                             'fornecimento de peca', 'fornecimento de peças',
                             'fornecimento de bens', 'fornecimento de insumo')
            tem_verbo_compra = any(v in obj_norm for v in verbos_compra)

            _suprimento_bens = bool(re.search(
                r"\b(?:para|em)\s+(?:o\s+|a\s+)?(?:fornecimento|aquisicao|compra)\s+d[eao]", obj_norm))
            _cosinal_servico = any(s in obj_norm for s in (
                'instalacao', 'mao de obra', 'prestacao de servico', 'manutencao',
                'servico de', 'servicos de', 'fornecimento e instalacao', 'montagem',
            ))
            _neutralizar_bens = eh_forte_overridable and _suprimento_bens and not _cosinal_servico

            if eh_nucleo_forte:

                return _result(False, [], [serv_first],
                               f"SERVIÇO detectado ('{serv_first}') — Operador é comerciante (vende mercadoria, não executa serviço).",
                               0.9)

            if eh_forte_overridable and not _neutralizar_bens and not (tem_verbo_compra and cnae_matches):

                return _result(False, [], [serv_first],
                               f"SERVIÇO detectado ('{serv_first}') — Operador é comerciante (vende mercadoria, não executa serviço).",
                               0.85)

            if cnae_matches:

                kws_flat = [k for _, kws in cnae_matches for k in kws]
                origem = "aquisição + CNAE" if tem_verbo_compra else "match CNAE"
                return _result(True,
                               [m[0] for m in cnae_matches], kws_flat,
                               f"Match em CNAE(s) {','.join(m[0] for m in cnae_matches)} via keywords: {', '.join(kws_flat[:5])} (override de '{serv_first}' por {origem}).",
                               min(1.0, 0.5 + 0.1 * len(kws_flat)))
            elif _neutralizar_bens:

                return _result(True, [], [serv_first],
                               f"Suprimento de bens ('{serv_first}' + fornecimento/aquisição de mercadoria) — category gate decide.",
                               0.4)
            else:

                return _result(False, [], [serv_first],
                               f"Possível serviço ('{serv_first}') sem match CNAE — revisar.",
                               0.6)

        if not compra_match:
            return _result(False, [], servico_match[:2],
                           f"Objeto contém menção a serviço ('{servico_match[0]}') sem verbo claro de aquisição.",
                           0.7)

    if cnae_matches:

        kws_flat = [k for _, kws in cnae_matches for k in kws]
        return _result(True,
                       [m[0] for m in cnae_matches], kws_flat,
                       f"Match em CNAE(s) {','.join(m[0] for m in cnae_matches)} via keywords: {', '.join(kws_flat[:5])}.",
                       min(1.0, 0.5 + 0.1 * len(kws_flat)))

    incomp_match = _detectar_incompativel(obj_norm, subcodigos)
    if incomp_match:
        kw, label = incomp_match[0]
        return _result(False, [], [kw],
                       f"Provável CNAE incompatível detectado: {label}",
                       0.9)

    if compra_match:
        return _result(True, [], compra_match[:2],
                       f"Compra detectada ('{compra_match[0]}') sem match CNAE específico — DeepSeek/Operador revisa.",
                       0.4)

    if _parece_ficha_de_produto(objeto or ""):
        return _result(True, [], [],
                       "Objeto é a ficha do produto (atributo: valor) sem verbo de compra — "
                       "o gate de categoria decide.",
                       0.35)

    return _result(False, [], [],
                   "Objeto sem sinais claros de compra nem serviço — revisar manualmente.",
                   0.5)

_FICHA_PAR = re.compile(r"[a-zà-ú][a-zà-ú\s]{2,28}:\s*[^\s,;]", re.I)

def _parece_ficha_de_produto(objeto: str) -> bool:
    txt = (objeto or "").strip()
    if not (10 <= len(txt) <= 320):
        return False
    if len(_FICHA_PAR.findall(txt)) < 2:
        return False

    return not re.search(r"servi[çc]o|presta[çc][ãa]o|m[ãa]o de obra|manuten[çc][ãa]o|"
                         r"instala[çc][ãa]o|loca[çc][ãa]o", txt, re.I)

def classificar_item_scope(descricao, cnaes_empresa):
    on = _normalizar(descricao)
    if not on:
        return {"scope": "meio", "familia": None, "motivo": "descrição vazia"}
    prefixos = set()
    subcodigos = set()
    for c in cnaes_empresa or []:
        codigo = c["cnae_codigo"] if isinstance(c, dict) else str(c)
        digits = re.sub(r"\D", "", codigo or "")
        if len(digits) >= 4:
            prefixos.add(digits[:4])
            subcodigos.add(digits)
    allow = _detectar_cnae_match(on, prefixos) if prefixos else []
    if allow:
        return {"scope": "dentro", "familia": None,
                "motivo": f"CNAE {','.join(p for p, _ in allow)}"}
    incomp = _detectar_incompativel(on, subcodigos)
    if incomp:
        kw, label = incomp[0]
        return {"scope": "fora", "familia": label, "motivo": f"denylist: {label}"}
    return {"scope": "meio", "familia": None, "motivo": "ambíguo — mantém (nem allowlist nem denylist)"}

def _result(compativel, cnaes_match, keywords, motivo, confianca):
    return {
        "compativel": compativel,
        "cnaes_match": cnaes_match,
        "keywords_encontradas": keywords,
        "motivo": motivo,
        "confianca": round(confianca, 2),
    }

if __name__ == "__main__":
    cnaes_operador = [
        {"cnae_codigo": "4742-3/00", "cnae_descricao": "Material elétrico"},
        {"cnae_codigo": "4744-0/01", "cnae_descricao": "Ferragens"},
        {"cnae_codigo": "4761-0/03", "cnae_descricao": "Papelaria"},
        {"cnae_codigo": "4773-3/00", "cnae_descricao": "Artigos médicos"},
        {"cnae_codigo": "4789-0/05", "cnae_descricao": "Saneantes"},
        {"cnae_codigo": "4530-7/03", "cnae_descricao": "Peças automotivas"},
        {"cnae_codigo": "4530-7/05", "cnae_descricao": "Pneumáticos"},
        {"cnae_codigo": "4751-2/01", "cnae_descricao": "Informática"},
        {"cnae_codigo": "4753-9/00", "cnae_descricao": "Eletrodomésticos"},
        {"cnae_codigo": "4754-7/01", "cnae_descricao": "Móveis"},
        {"cnae_codigo": "4729-6/99", "cnae_descricao": "Alimentos"},
        {"cnae_codigo": "4741-5/00", "cnae_descricao": "Tintas"},
        {"cnae_codigo": "4772-5/00", "cnae_descricao": "Cosméticos"},
    ]

    casos = [

        ("Aquisição de 100 cadernos universitários", True),
        ("Material elétrico — fios e cabos 2.5mm", True),
        ("Aquisição de muletas e atadura", True),
        ("Material de limpeza — detergente e álcool 70", True),
        ("Aquisição de Pneus para Fiat Pálio", True),
        ("Aquisicao de seringas de insulina", True),
        ("Aquisição de farol/sineleira traseira para veículo Jeep", True),
        ("AQUISIÇÃO DE PEÇAS PARA A MANUTENÇÃO DE VEICULOS", True),
        ("Aquisição de itens de segurança (EPI) merendeiras", True),
        ("Aquisição de macas hospitalares com elevação de perna", True),
        ("Aquisicao de material eletrico basico", True),
        ("Aquisição de fornos elétricos de bancada", True),
        ("Contratação de empresa especializada para a aquisição parcelada de material de expediente", True),

        ("Contratação de palestra alusiva ao Dia dos Enfermeiros", False),
        ("Contratacao de servico especializado em gestao de residuos", False),
        ("Serviço de lavanderia", False),
        ("OUTROS SERVIÇOS DE TERCEIROS - PESSOA JURÍDICA", False),
        ("PRESTAÇÃO DE SERVIÇO", False),
        ("REF SERVICO DE ATENDIMENTO PSICOLOGICO", False),
        ("Servicos Graficos para os ESFs", False),
        ("Manutenção do ar condicionado com fornecimento de peças", False),
        ("Manutenção mecânica com fornecimento de peças para o veículo", False),
        ("Contratacao global de empresa para prestacao de servico", False),
        ("CONTRATAÇÃO DE 02 ASSINATURAS ANUAIS DE JORNAL", False),
        ("REFERENTE AO SERVICO DE CONFECCAO DE CRACHAS", False),
        ("MANUTENÇÃO VEICULAR COM FORNECIMENTO DE PEÇAS (ONIX)", False),
        ("Coleta de sangue para análise", False),
        ("TRANSPORTE DE PACIENTES", False),
        ("TRANSPORTE ESCOLAR", False),
        ("Instalação de piso Paver no estacionamento", False),
        ("Mao de obra para manutencao do veiculo Van", False),
        ("REF SERVICO DE DESINSETIZACAO NOS PREDIOS PUBLICOS", False),
        ("PRESTAÇÃO DE SERVIÇO DE SONORIZAÇÃO DURANTE O ENCONTRO", False),
        ("Contratação de empresa para fornecimento (renovação) da licença do software", False),
        ("Confecção de placas e adesivos de identificação", False),
        ("CONTRATACAO DE EMPRESA ESPECIALIZADA EM ARTES GRAFICAS PARA CONFECCAO", False),
        ("COBERTURA FOTOGRÁFICA", False),
        ("ALUGUEL SOCIAL", False),
        ("CONTRATAÇÃO DE EMPRESA ESPECIALIZADA PARA EMISSÃO DE PARECER TÉCNICO", False),
        ("execucao de servicos de reforma de parada", False),
        ("MANUTENÇÃO DO VEÍCULO SPIN 1.8 LTZ AT", False),
        ("AUTORIZA contratação de SESC/FECOMÉRCIO", False),

        ("Aquisição de Gás Comprimido", False),
        ("Aquisição de medicamento para distribuição", False),
        ("A aquisição de materiais de construção diversos", False),
        ("aquisicao de pedras para a construcao do acesso", False),
        ("Aquisição de material de consumo, piso porcelanato", False),

        ("Aquisição de tendas", False),
        ("MATERIAIS DIVERSOS", False),

        ("MATERIAL DE CONSUMO", True),
        ("DIVERSOS", False),
    ]

    print("=== Tests cnae_match v2 (PRODUTO vs SERVIÇO) ===\n")
    falhas = 0
    for obj, esperado in casos:
        r = verificar_compatibilidade_cnae(obj, cnaes_operador)
        ok = r["compativel"] == esperado
        falhas += 0 if ok else 1
        marca = "OK  " if ok else "FAIL"
        print(f"  {marca} compat={r['compativel']!s:5} (esperado={esperado!s:5}) conf={r['confianca']:.2f} | {obj[:70]}")
        if not ok:
            print(f"       motivo: {r['motivo']}")
    print(f"\n{len(casos) - falhas}/{len(casos)} passaram ({falhas} falhas)")
