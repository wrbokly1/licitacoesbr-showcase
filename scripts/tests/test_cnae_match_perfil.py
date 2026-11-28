\
\
\
\

import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding="utf-8")

from cnae_match import verificar_compatibilidade_cnae

ok = 0
CNAES_OPERADOR = [{"cnae_codigo": "4741-5/00", "cnae_descricao": "tintas", "tipo": "principal"}]

r = verificar_compatibilidade_cnae("Aquisição de tintas para manutenção predial", CNAES_OPERADOR)
assert r["compativel"] is True, r
r2 = verificar_compatibilidade_cnae("Serviço de limpeza terceirizada com fornecimento de material", CNAES_OPERADOR)
assert r2["compativel"] is False and r2["confianca"] >= 0.6, r2
r3 = verificar_compatibilidade_cnae("", CNAES_OPERADOR)
assert r3["compativel"] is True
print("1) firma clássica intacta (aprova tinta, descarta serviço, vazio passa) OK"); ok += 1

PERFIL = {
    "keywords_incluir": ["papel a4", "toner", "material de escritorio"],
    "keywords_excluir": ["material de limpeza", "alimentacao"],
}
r = verificar_compatibilidade_cnae("Aquisição de papel A4 e toner para a secretaria",
                                   [], vende_servicos=False, perfil_matching=PERFIL)
assert r["compativel"] is True and r["confianca"] >= 0.6, r
assert "papel a4" in (r.get("keywords_encontradas") or []), r
print("2) perfil: incluir aprova (papel a4 + toner) OK"); ok += 1

r = verificar_compatibilidade_cnae("Aquisição de material de limpeza pesada",
                                   [], perfil_matching=PERFIL)
assert r["compativel"] is False and r["confianca"] >= 0.6, r
print("3) perfil: excluir descarta (material de limpeza) OK"); ok += 1

r = verificar_compatibilidade_cnae("Serviço de vigilância patrimonial 24h",
                                   [], vende_servicos=False, perfil_matching=PERFIL)
assert r["compativel"] is False, r
print("4) perfil: serviço descarta quando vende_servicos=False OK"); ok += 1

PERFIL_SERV = {"keywords_incluir": ["vigilancia", "portaria"], "keywords_excluir": []}
r = verificar_compatibilidade_cnae("Serviço de vigilância patrimonial 24h",
                                   [], vende_servicos=True, perfil_matching=PERFIL_SERV)
assert r["compativel"] is True and r["confianca"] >= 0.5, r
print("5) perfil: cliente de serviços aprova serviço com keyword OK"); ok += 1

r = verificar_compatibilidade_cnae("Aquisição de tratores agrícolas",
                                   [], perfil_matching=PERFIL)
assert r["compativel"] is True and abs(r["confianca"] - 0.5) < 0.01, r
print("6) perfil: sem match = dúvida 0.5 OK"); ok += 1

r = verificar_compatibilidade_cnae("Serviço de consultoria em RH",
                                   CNAES_OPERADOR, vende_servicos=True)
assert r["compativel"] is True and r["confianca"] < 0.5, r
print("7) vende_servicos sem perfil: gate não aplica OK"); ok += 1

print(f"\ntest_cnae_match_perfil: {ok}/7 — TODOS OK")
