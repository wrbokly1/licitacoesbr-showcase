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
\
\
\
\
\
\
\

import os
import sys

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from cnae_match import _parece_ficha_de_produto, verificar_compatibilidade_cnae

falhas = []

def ok(cond, label):
    print(("  ✓ " if cond else "  ✗ ") + label)
    if not cond:
        falhas.append(label)

CNAES = ['4789-0/05', '8219-9/99', '4772-5/00', '4754-7/03', '4744-0/01', '4751-2/01',
         '4741-5/00', '4761-0/03', '4789-0/99', '4742-3/00', '4744-0/99', '4744-0/03',
         '4753-9/00', '4754-7/01']

print("1) o caso real: a ficha do copo descartável")
COPO = "Copo plástico descartável, capacidade: 200ml, cor: branco/incolor"
ok(_parece_ficha_de_produto(COPO), "reconhece-se como ficha de produto")
r = verificar_compatibilidade_cnae(COPO, CNAES)
ok(r.get("compativel") is True, f"🔑 deixa de ser descartado (motivo: {r.get('motivo', '')[:60]})")
ok(float(r.get("confianca") or 1) <= 0.4,
   f"…com confiança BAIXA, não com certeza (veio {r.get('confianca')})")

print("\n2) os outros produtos que morriam na mesma zona (log real de 11-13/08)")
REAIS = [
    "Cofre Digital, Modelo: E6808E; Rádio Transceptor, Tipo: portátil; Escaninho, Material: aço",
    "Persiana vertical de tecido blackout bege /creme, altura: 1,60M, largura: 1,80M",

    "Bateria Leica GEB212 p/ Estação Total modelo T502/T506/T509 - ESPECIFICAÇÕES: Bateria de "
    "Li- 280117 Ion (on-lítio), 7.4V / 2.6Ah – COMPATIBILIDADE: Todas as Estações Totais da "
    "linha FlexLine e FlexLin",
]
for o in REAIS:
    ok(verificar_compatibilidade_cnae(o, CNAES).get("compativel") is True,
       f"passa: {o[:56]}")

print("\n3) 🔑 o gate continua a travar SERVIÇOS com a mesma forma")
SERVICOS = [
    "Prestação de serviços de controle integrado de vetores e pragas urbanas, tipo: contínuo",
    "Contratação de empresa especializada, objeto: manutenção de elevadores, prazo: 12 meses",
    "Serviços de Manutenção de equipamentos médicos, tipo: preventiva, local: hospital",

    "Locação de impressoras, franquia: 5000 páginas, prazo: 24 meses",
]
for o in SERVICOS:
    ok(_parece_ficha_de_produto(o) is False, f"não é ficha: {o[:52]}")

print("\n4) um edital narrado NÃO é ficha (senão passava tudo)")
NARRADOS = [
    "A presente demanda justifica-se pela necessidade dessa Organização Militar em adquirir "
    "materiais diversos conforme o Termo de Referência anexo, observadas as condições, "
    "quantidades e exigências estabelecidas neste instrumento e seus anexos, para atender as "
    "necessidades do órgão durante o exercício corrente, conforme detalhado a seguir: item 1",
    "MATERIAL FARMACOLÓGICO",
    "Câmeras Veiculares Frontais e Internas",
]
for o in NARRADOS:
    ok(_parece_ficha_de_produto(o) is False, f"não é ficha: {o[:52]}")

print("\n5) o «sem serviço de instalação» — a armadilha ao contrário")

QUADRO = "Quadro Branco Magnético de Vidro, com dimensões de 120 cm x 90 cm, sem serviço de instalação."
ok(_parece_ficha_de_produto(QUADRO) is False,
   "a ficha não reclama objetos que mencionam serviço — decide o PASO 3")

print("\n" + ("TODOS OK" if not falhas else f"{len(falhas)} FALHA(S): {falhas}"))
sys.exit(1 if falhas else 0)
