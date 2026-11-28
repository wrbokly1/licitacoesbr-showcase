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
\
\

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from categoria_canonica import objeto_para_categorias

falhas = 0

def check(nome, got, esperado):
    global falhas
    ok = got == esperado
    falhas += 0 if ok else 1
    print(f"  {'OK  ' if ok else 'FAIL'} {nome}: got={got!r} esperado={esperado!r}")

def cats_efetivas(desc_item, objeto_opp):

    cats = set(objeto_para_categorias(desc_item or ""))
    if not cats:
        cats |= set(objeto_para_categorias(objeto_opp or ""))
    return cats

DESC_TINTA = "Tinta para impressora, base álcool, cor preta, aplicação em impressora, carga tipo refil"

print("== 1) o caso de Operador: o objeto genérico NÃO entra ==")
cats_item = set(objeto_para_categorias(DESC_TINTA))
cats_opp = set(objeto_para_categorias("Material de expediente"))
check("o ítem mapeia informatica", "informatica" in cats_item, True)
check("o objeto da opp mapeia escritorio (papelaria)", "escritorio" in cats_opp, True)
efet = cats_efetivas(DESC_TINTA, "Material de expediente")
check("escritorio NÃO entra nas efetivas (era o que trazia a Leonora)",
      "escritorio" in efet, False)
check("informatica continua", "informatica" in efet, True)

print("\n== 2) NÃO regride: ítem sem categoria segue usando o objeto da opp ==")

pobre = "Item conforme termo de referência"
check("descrição pobre não mapeia nada", objeto_para_categorias(pobre), set())
efet2 = cats_efetivas(pobre, "Aquisição de material de limpeza")
check("aí o objeto da opp SALVA a categoria", len(efet2) > 0, True)

print("\n== 3) o objeto da opp nunca ADICIONA quando o ítem já tem categoria ==")
for desc, obj in [(DESC_TINTA, "Aquisição de produtos de limpeza em geral"),
                  ("Lâmpada LED Tubular T8 18W bivolt", "Material de expediente"),
                  ("Cabo elétrico flexível 2,5mm 750V", "Aquisição de material de limpeza")]:
    so_item = set(objeto_para_categorias(desc))
    check(f"{desc[:30]!r} não herda cats da opp", cats_efetivas(desc, obj), so_item)

print()
if falhas:
    print(f"❌ {falhas} FALHAS")
    sys.exit(1)
print("TODOS OK")
