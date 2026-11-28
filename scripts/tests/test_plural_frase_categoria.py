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
\
\
\
\
\
\

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.stdout.reconfigure(encoding="utf-8")

from categoria_canonica import objeto_para_categorias

falhas = 0

def check(nome, cond):
    global falhas
    falhas += 0 if cond else 1
    print(f"  {'OK  ' if cond else 'FAIL'} {nome}")

def tem(objeto, cat):
    return cat in objeto_para_categorias(objeto)

def nao_tem(objeto, cat):
    return cat not in objeto_para_categorias(objeto)

print("== 1) o caso real da Operador (as opps que morriam descartadas) ==")
check("materiais de escritório e almoxarifado → escritorio",
      tem("Aquisição de materiais de escritório e almoxarifado", "escritorio"))
check("Aquisiçãode materiais de escritorio. → escritorio",
      tem("Aquisiçãode materiais de escritorio.", "escritorio"))
check("sacos de lixo → limpeza",
      tem("Contratação de empresa para a aquisição de sacos de lixo de 250 litros", "limpeza"))

print("== 2) singular continua a funcionar (não se trocou um bug por outro) ==")
for obj, cat in (("Aquisição de material de escritório", "escritorio"),
                 ("material de expediente", "escritorio"),
                 ("aquisição de material elétrico", "eletro"),
                 ("material hidráulico", "hidraulico"),
                 ("material de construção", "construcao"),
                 ("equipamento de proteção individual", "epi")):
    check(f"singular '{obj[:34]}' → {cat}", tem(obj, cat))

print("== 3) plural das MESMAS chaves (o que estava partido) ==")
for obj, cat in (("aquisição de materiais elétricos", "eletro"),
                 ("materiais hidráulicos para a rede", "hidraulico"),
                 ("compra de materiais de construção", "construcao"),
                 ("equipamentos de proteção individual", "epi")):
    check(f"plural  '{obj[:34]}' → {cat}", tem(obj, cat))

print("== 4) ANTI-REGRESSÃO — os falsos positivos já corrigidos seguem corrigidos ==")

check("fortalecimento NÃO é construcao",
      nao_tem("Projeto de fortalecimento da rede odontológica", "construcao"))
check("estabelecimento NÃO é construcao",
      nao_tem("Serviços no estabelecimento de ensino", "construcao"))

check("'…com perfume' É cosmetico (o sinal existe)",
      tem("Aquisição de saco plástico com perfume", "cosmetico"))
check("'…sem perfume' deixa de ser cosmetico (negação funciona)",
      nao_tem("Aquisição de saco plástico sem perfume", "cosmetico"))
check("'telefone sem fio' NÃO é eletro por causa de 'fio'",
      nao_tem("Aquisição de telefone sem fio", "eletro"))

check("'Porta Sabão, Detergente e Esponja' NÃO é limpeza",
      nao_tem("Porta Sabão, Detergente e Esponja", "limpeza"))

print("== 5) a regex não inventa matches (a pluralização é do TOKEN, não solta) ==")
check("'materia prima' não vira 'material …'",
      nao_tem("Aquisição de matéria prima para a padaria", "escritorio"))
check("objeto vazio → nenhuma categoria", objeto_para_categorias("") == set())
check("objeto sem produto → nenhuma categoria",
      objeto_para_categorias("Contratação de serviço de consultoria jurídica") == set())

print()
print("TODOS OK" if falhas == 0 else f"{falhas} FALHA(S)")
sys.exit(1 if falhas else 0)
