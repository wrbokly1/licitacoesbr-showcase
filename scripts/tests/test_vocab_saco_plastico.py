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
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from categoria_canonica import objeto_para_categorias

falhas = []

def ok(cond, label):
    print(("  OK   " if cond else "  FALHA ") + label)
    if not cond:
        falhas.append(label)

print("1) os 2 objetos REAIS que morreram passam a classificar")
for obj in ("Aquisição de Sacos Plásticos", "Aquisição de SACO PLÁSTICO 15 X 25 CM"):
    ok("descartavel" in objeto_para_categorias(obj), f"{obj[:44]} → descartavel")

print("\n2) 🔑 `saco` solto continua ambíguo — a entrada nova não pode arrastar tudo")
for obj in ("Aquisição de saco de cimento CP-II", "Aquisição de areia ensacada 20kg",
            "Aquisição de saco de ráfia para grãos"):
    got = objeto_para_categorias(obj)
    ok("descartavel" not in got, f"{obj[:40]} NÃO é descartavel (veio {got or 'set()'})")

print("\n3) o que já funcionava não regride")
for obj, esperada in (("Aquisição de saco de lixo 100L", "limpeza"),
                      ("Aquisição de sacolas plásticas", "descartavel"),
                      ("Aquisição de copos descartáveis", "descartavel"),
                      ("Aquisição de lâmpadas LED tubular T8", "iluminacao")):
    ok(esperada in objeto_para_categorias(obj), f"{obj[:40]} → {esperada}")

print("\n" + ("TODOS OK" if not falhas else f"{len(falhas)} FALHA(S): {falhas}"))
sys.exit(1 if falhas else 0)
