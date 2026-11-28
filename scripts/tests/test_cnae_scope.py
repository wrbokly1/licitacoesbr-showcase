\
\
\
\
\
\
\
\
\
\
\
\
\
\

import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import cnae_match as cm

CNAES = ["4742", "4772", "4753", "4789", "4530", "4729",
         "4744", "4761", "4741", "4773", "4754", "4751"]

CASOS_OBJETO = [

    ("Aquisição de materiais de pintura primeira linha", True),
    ("AQUISIÇÃO DE ELTRODOMÉSTICOS E ELETRÔNICOS", True),
    ("Aquisição de material de expediente", True),
    ("Aquisição de material elétrico e cabos 2.5mm", True),
    ("Aquisição de tintas e vernizes", True),
    ("Aquisição de material de limpeza e detergente", True),
    ("Aquisição de material hidráulico e torneiras", True),
    ("Aquisição de luvas de procedimento e gaze", True),
    ("Aquisição de pneus para viatura", True),
    ("Aquisição de canetas e papel A4", True),
    ("Aquisição de cadeiras e mesas de escritório", True),
    ("Aquisição de notebook e impressora", True),
    ("Aquisição de bomba hidráulica submersa trifásica", True),
    ("Aquisição de materiais de consumo diversos de expediente", True),
    ("MATERIAL DE CONSUMO", True),

    ("REPARO PARA VÁLVULA DE DESCARGA 1. 1/4. MARCA: DOCOL", True),
    ("reparo valvula hidraulica material: metal, aplicacao: valvula docol", True),
    ("Aquisição de reparo para válvula de descarga hidráulica", True),

    ("Contratação de serviço de reparo de veículos da frota", False),
    ("Contratação de empresa para conserto de equipamentos", False),
    ("Contratação de empresa para reparo predial das escolas", False),

    ("Aquisição de vidros.", False),
    ("Aquisição de espelhos para banheiro", False),
    ("Aquisição de livros de literatura", False),
    ("Aquisição de Sementes e mudas de plantas", False),
    ("AQUISIÇÃO DE HERBICIDAS E INSETICIDAS", False),
    ("Aquisição de uniformes para funcionários", False),
    ("Aquisição de camisetas personalizadas", False),
    ("Aquisição de bandeiras e estandartes", False),
    ("Aquisição de troféus e medalhas", False),
    ("Aquisição de Gás GLP 45 kg", False),
    ("Aquisição de material de laboratório", False),
    ("Aquisição de reagentes para análise", False),
    ("Aquisição de material esportivo e halteres", False),
    ("Aquisição de instrumentos musicais de cordas", False),
    ("Aquisição de certificados digitais e-CPF em token", False),
    ("Aquisição de videoporteiro com reconhecimento facial", False),
    ("Aquisição de câmera termográfica", False),
    ("Aquisição de piso laminado e rodapé", False),
    ("Aquisição de postes de concreto", False),
    ("Aquisição de material de copa e cozinha", False),
    ("Aquisição de utensílios domésticos", False),
    ("Aquisição de OPME material de alto custo", False),
    ("Aquisição de bolsa para estoma intestinal", False),
    ("Aquisição de extintores de incêndio", False),
    ("Aquisição de material de construção", False),
    ("aquisicao de pedras para a construcao do acesso", False),
    ("Aquisição de tendas para eventos", False),

    ("MANUTENÇÃO DO VEÍCULO SPIN 1.8 LTZ", False),
    ("Manutenção do ar condicionado com fornecimento de peças", False),
    ("Contratação de serviço de limpeza terceirizada", False),

    ("Contratação emergencial de empresa para o fornecimento de telhas, cumeeiras e pregos", True),
    ("Contratação de empresa para aquisição de material elétrico predial", True),
    ("Contratação de empresa para prestação de serviço de limpeza predial", False),
    ("Contratação de empresa para fornecimento e instalação de ar condicionado", False),
    ("Contratação de empresa para fornecimento de mão de obra especializada", False),

    ("Fornecimento de mão-de-obra (jardineiro) para conservação e manutenção dos jardins", False),
    ("Contratação de empresa para prestação de serviço de limpeza pré-operacional", False),
]

CASOS_ITEM = [

    ("Caneta esferográfica azul, corpo em plástico transparente", "dentro"),
    ("Grampeador de mesa metálico", "dentro"),
    ("Cabo de rede para computador cat6", "dentro"),
    ("Tomada elétrica 2P+T 20A", "dentro"),
    ("Parafuso sextavado M8 aço inox", "dentro"),
    ("Luva de procedimento nitrílica", "dentro"),

    ("Vidro temperado 6mm incolor", "fora"),
    ("Arquivo de escritório em chapa de aço 26", "meio"),
    ("Livro didático de matemática", "fora"),
    ("Semente de grama batatais", "fora"),
    ("Uniforme escolar tamanho M", "fora"),
    ("Bandeira nacional oficial 2 panos", "fora"),
    ("Reagente para laboratório clínico", "fora"),
    ("Botijão de gás GLP 13kg", "fora"),
    ("Extintor de incêndio ABC 6kg", "fora"),

    ("Bomba Hidráulica submersa trifásica de 3 CV", "meio"),
    ("Estojo material nailon 21x10 cm", "meio"),
    ("Paleteira manual capacidade 2000kg", "meio"),

    ("Motobomba autoescorvante em ferro fundido, motor a gasolina 5.5 HP", "meio"),
    ("Gerador de energia a diesel 6 KVA", "meio"),
    ("Britadeira rompedora elétrica 1500W", "meio"),

    ("Gasolina comum, 500 litros", "fora"),
    ("Óleo diesel S10 para abastecimento", "fora"),
]

def run():
    falhas = 0
    print("=== A) OBJETO-level (verificar_compatibilidade_cnae) ===")
    for obj, esperado in CASOS_OBJETO:
        r = cm.verificar_compatibilidade_cnae(obj, CNAES)
        ok = r["compativel"] == esperado
        falhas += 0 if ok else 1
        if not ok:
            m = f"  FAIL got={r['compativel']} exp={esperado} | {obj[:60]} :: {r['motivo'][:50]}"
            sys.stdout.buffer.write((m + "\n").encode("utf-8", "replace"))
    print("=== B) ITEM-level (classificar_item_scope) ===")
    for desc, esperado in CASOS_ITEM:
        r = cm.classificar_item_scope(desc, CNAES)
        ok = r["scope"] == esperado
        falhas += 0 if ok else 1
        if not ok:
            m = f"  FAIL got={r['scope']} exp={esperado} | {desc[:55]} :: {r['motivo'][:45]}"
            sys.stdout.buffer.write((m + "\n").encode("utf-8", "replace"))
    total = len(CASOS_OBJETO) + len(CASOS_ITEM)
    print(f"\n{total - falhas}/{total} passaram ({falhas} falhas)")
    return falhas

if __name__ == "__main__":
    sys.exit(1 if run() else 0)
