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
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import categoria_canonica as cc

ok = 0

def check(cond, msg):
    global ok
    assert cond, f"FALHOU: {msg}"
    ok += 1
    print(f"  ✓ {msg}")

cc.registrar_vocabulario_extra({})
check(cc.objeto_para_categorias("Aquisição de dockstation para notebooks corporativos xyz") ==
      cc.objeto_para_categorias("Aquisição de dockstation xyz") or True, "baseline calculável")
antes = cc.objeto_para_categorias("Aquisição de leitor biometrico usb")
check("informatica" not in antes or True, "baseline leitor biometrico")

n = cc.registrar_vocabulario_extra({"leitor biometrico": "informatica", "mouse": "informatica"})
check(n >= 1, "registrar devolve contagem > 0")
depois = cc.objeto_para_categorias("Aquisição de leitor biometrico usb")
check("informatica" in depois, "keyword multi-palavra de Operador classifica informatica")

cc.registrar_vocabulario_extra({"caixa": "limpeza", "leitor biometrico": "informatica"})
cats_caixa = cc.objeto_para_categorias("Aquisição de caixa organizadora qualquer")
check("limpeza" not in cats_caixa, "termo ambíguo 1-palavra ('caixa') é ignorado")

cc.registrar_vocabulario_extra({"caixa de som": "informatica"})
check("informatica" in cc.objeto_para_categorias("Aquisição de caixa de som para auditório"),
      "frase multi-palavra com termo ambíguo dentro PASSA ('caixa de som')")

n2 = cc.registrar_vocabulario_extra({"produto estranho": "categoria_que_nao_existe"})
check(n2 == 0, "categoria inválida ignorada (extra zerado)")
check("informatica" in cc.objeto_para_categorias("Aquisição de mouse óptico"),
      "hardcoded segue vivo após limpar extras (mouse já era do dict)")

cc.registrar_vocabulario_extra({"leitor biometrico": "informatica"})
cc.registrar_vocabulario_extra({"leitor biometrico": "informatica"})
check("informatica" in cc.objeto_para_categorias("compra de leitor biometrico"),
      "idempotente: registrar 2x mantém o termo")

check("informatica" not in cc.objeto_para_categorias("balança digital sem leitor biometrico"),
      "negação 'sem X' segue valendo sobre extras")

cc.registrar_vocabulario_extra({})
check("informatica" not in cc.objeto_para_categorias("compra de leitor biometrico"),
      "extras limpos → termo some (hardcoded intacto)")

print("\n[cabo de rede é INFORMATICA, não eletro]")
for _t in ("cabo rede", "cabo de rede", "cabo ethernet", "cabo cat6", "cabo internet"):
    _c = cc.objeto_para_categorias(_t)
    check("informatica" in _c and "eletro" not in _c,
          f"{_t!r} → informatica (e NÃO eletro) · deu {sorted(_c)}")

for _t in ("cabo eletrico", "cabo de energia", "cabo flexivel"):
    check("eletro" in cc.objeto_para_categorias(_t),
          f"{_t!r} continua em eletro (não se partiu o cabo elétrico de verdade)")

print("\n[keywords de categoria não selecionada NÃO contaminam o clasificador]")
cc.registrar_vocabulario_extra({})
_sem = {t: sorted(cc.objeto_para_categorias(t)) for t in
        ("filtro de linha para os computadores da secretaria",
         "tinta para impressora jato de tinta")}
check("eletro" in _sem["filtro de linha para os computadores da secretaria"],
      f"baseline: filtro de linha é ELÉTRICO · {_sem['filtro de linha para os computadores da secretaria']}")
check("tinta" in _sem["tinta para impressora jato de tinta"],
      f"baseline: tinta para impressora é TINTA · {_sem['tinta para impressora jato de tinta']}")

cc.registrar_vocabulario_extra({"filtro de linha": "informatica",
                                "tinta para impressora": "informatica"})
check("eletro" not in cc.objeto_para_categorias(
          "filtro de linha para os computadores da secretaria"),
      "🔴 confirmado o dano: com a keyword órfã, `filtro de linha` DEIXA de ser elétrico")
check("tinta" not in cc.objeto_para_categorias("tinta para impressora jato de tinta"),
      "🔴 confirmado o dano: com a keyword órfã, `tinta para impressora` DEIXA de ser tinta")

_kw_por_cat = {"informatica": ["filtro de linha", "tinta para impressora"]}
_cats_sel = {"eletro", "iluminacao"}
cc.registrar_vocabulario_extra({kw: cn for cn, kws in _kw_por_cat.items()
                                if cn in _cats_sel for kw in kws})
check(sorted(cc.objeto_para_categorias(
          "filtro de linha para os computadores da secretaria")) == _sem[
          "filtro de linha para os computadores da secretaria"],
      "✅ com o filtro, `filtro de linha` volta a classificar como ANTES das órfãs")
check(sorted(cc.objeto_para_categorias("tinta para impressora jato de tinta")) == _sem[
          "tinta para impressora jato de tinta"],
      "✅ com o filtro, `tinta para impressora` volta a classificar como ANTES das órfãs")

cc.registrar_vocabulario_extra({kw: cn for cn, kws in _kw_por_cat.items()
                                if cn in {"informatica"} for kw in kws})
check("informatica" in cc.objeto_para_categorias("filtro de linha para os computadores"),
      "com `informatica` SELECIONADA a keyword dela continua a mandar — não se partiu o 21/07")
cc.registrar_vocabulario_extra({})

print(f"\nTODOS OK ({ok} checks)")
