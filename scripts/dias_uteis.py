from __future__ import annotations

import datetime as dt
from typing import Iterable

FERIADOS_NACIONAIS: dict[int, set[dt.date]] = {
    2026: {
        dt.date(2026, 1, 1),
        dt.date(2026, 2, 16),
        dt.date(2026, 2, 17),
        dt.date(2026, 2, 18),
        dt.date(2026, 4, 3),
        dt.date(2026, 4, 21),
        dt.date(2026, 5, 1),
        dt.date(2026, 6, 4),
        dt.date(2026, 9, 7),
        dt.date(2026, 10, 12),
        dt.date(2026, 11, 2),
        dt.date(2026, 11, 15),
        dt.date(2026, 11, 20),
        dt.date(2026, 12, 25),
    },
    2027: {
        dt.date(2027, 1, 1),
        dt.date(2027, 2, 8),
        dt.date(2027, 2, 9),
        dt.date(2027, 2, 10),
        dt.date(2027, 3, 26),
        dt.date(2027, 4, 21),
        dt.date(2027, 5, 1),
        dt.date(2027, 5, 27),
        dt.date(2027, 9, 7),
        dt.date(2027, 10, 12),
        dt.date(2027, 11, 2),
        dt.date(2027, 11, 15),
        dt.date(2027, 11, 20),
        dt.date(2027, 12, 25),
    },
}

FERIADOS_ESTADUAIS: dict[str, dict[int, set[dt.date]]] = {
    "RS": {
        2026: {dt.date(2026, 9, 20)},
        2027: {dt.date(2027, 9, 20)},
    },
    "SP": {
        2026: {dt.date(2026, 7, 9)},
        2027: {dt.date(2027, 7, 9)},
    },
    "RJ": {
        2026: {dt.date(2026, 4, 23)},
        2027: {dt.date(2027, 4, 23)},
    },
    "MG": {
        2026: set(), 2027: set(),
    },
    "PR": {2026: set(), 2027: set()},
    "SC": {2026: set(), 2027: set()},
    "BA": {
        2026: {dt.date(2026, 7, 2)},
        2027: {dt.date(2027, 7, 2)},
    },
}

def feriados_da_uf(uf: str | None) -> set[dt.date]:
    if not uf:
        return set()
    por_ano = FERIADOS_ESTADUAIS.get(str(uf).strip().upper(), {})
    out: set[dt.date] = set()
    for datas in por_ano.values():
        out |= datas
    return out

def eh_feriado_nacional(d: dt.date) -> bool:
    return d in FERIADOS_NACIONAIS.get(d.year, set())

def eh_dia_util(d: dt.date, feriados_extras: Iterable[dt.date] | None = None) -> bool:
    if d.weekday() >= 5:
        return False
    if eh_feriado_nacional(d):
        return False
    if feriados_extras and d in set(feriados_extras):
        return False
    return True

def subtract_business_days(
    base: dt.date,
    n: int,
    feriados_extras: Iterable[dt.date] | None = None,
) -> dt.date:
    if n < 0:
        raise ValueError(f"n deve ser >= 0, recebido {n}")
    extras_set = set(feriados_extras) if feriados_extras else set()

    d = base

    while not eh_dia_util(d, extras_set):
        d -= dt.timedelta(days=1)

    restante = n
    while restante > 0:
        d -= dt.timedelta(days=1)
        if eh_dia_util(d, extras_set):
            restante -= 1
    return d

def add_business_days(
    base: dt.date,
    n: int,
    feriados_extras: Iterable[dt.date] | None = None,
) -> dt.date:
    if n < 0:
        raise ValueError(f"n deve ser >= 0, recebido {n}")
    extras_set = set(feriados_extras) if feriados_extras else set()

    d = base
    while not eh_dia_util(d, extras_set):
        d += dt.timedelta(days=1)

    restante = n
    while restante > 0:
        d += dt.timedelta(days=1)
        if eh_dia_util(d, extras_set):
            restante -= 1
    return d

def contar_dias_uteis_entre(
    inicio: dt.date,
    fim: dt.date,
    feriados_extras: Iterable[dt.date] | None = None,
) -> int:
    if fim < inicio:
        return -contar_dias_uteis_entre(fim, inicio, feriados_extras)
    extras_set = set(feriados_extras) if feriados_extras else set()
    count = 0
    d = inicio + dt.timedelta(days=1)
    while d <= fim:
        if eh_dia_util(d, extras_set):
            count += 1
        d += dt.timedelta(days=1)
    return count

def _smoke_test():
    print("=== Smoke test dias_uteis.py ===\n")

    base = dt.date(2026, 6, 15)
    result = subtract_business_days(base, 3)
    expected = dt.date(2026, 6, 10)
    assert result == expected, f"Caso 1: esperado {expected}, obteve {result}"
    print(f"[OK] Caso 1: {base} - 3 dias úteis = {result} (esperado {expected})")

    base = dt.date(2026, 6, 8)
    result = subtract_business_days(base, 3)
    expected = dt.date(2026, 6, 2)
    assert result == expected, f"Caso 2: esperado {expected}, obteve {result}"
    print(f"[OK] Caso 2: {base} - 3 dias úteis (pula fim de semana + CC 04/06) = {result}")

    base = dt.date(2026, 6, 10)
    result = subtract_business_days(base, 3)
    expected = dt.date(2026, 6, 5)
    assert result == expected, f"Caso 3: esperado {expected}, obteve {result}"
    print(f"[OK] Caso 3: {base} - 3 dias úteis (pula feriado Corpus Christi) = {result}")

    base = dt.date(2026, 6, 13)
    result = subtract_business_days(base, 3)

    expected = dt.date(2026, 6, 9)
    assert result == expected, f"Caso 4: esperado {expected}, obteve {result}"
    print(f"[OK] Caso 4: sábado {base} - 3 dias úteis = {result}")

    base = dt.date(2026, 6, 10)
    result = add_business_days(base, 3)
    expected = dt.date(2026, 6, 15)

    assert result == expected, f"Caso 5: esperado {expected}, obteve {result}"
    print(f"[OK] Caso 5: {base} + 3 dias úteis = {result}")

    inicio = dt.date(2026, 6, 1)
    fim = dt.date(2026, 6, 12)

    result = contar_dias_uteis_entre(inicio, fim)
    expected = 8
    assert result == expected, f"Caso 6: esperado {expected}, obteve {result}"
    print(f"[OK] Caso 6: dias úteis entre {inicio} e {fim} = {result}")

    extras = [dt.date(2026, 6, 8)]
    base = dt.date(2026, 6, 12)
    result = subtract_business_days(base, 3, feriados_extras=extras)

    expected = dt.date(2026, 6, 9)
    assert result == expected, f"Caso 7: esperado {expected}, obteve {result}"
    print(f"[OK] Caso 7: subtract com feriados extras = {result}")

    base = dt.date(2026, 6, 15)
    result = subtract_business_days(base, 0)
    assert result == base, f"Caso 8: esperado {base}, obteve {result}"
    print(f"[OK] Caso 8: n=0 retorna a própria data = {result}")

    base = dt.date(2026, 6, 13)
    result = subtract_business_days(base, 0)
    expected = dt.date(2026, 6, 12)
    assert result == expected, f"Caso 9: esperado {expected}, obteve {result}"
    print(f"[OK] Caso 9: n=0 em sábado ajusta para sexta = {result}")

    try:
        subtract_business_days(base, -1)
        raise AssertionError("Caso 10: deveria ter levantado ValueError")
    except ValueError:
        print(f"[OK] Caso 10: n=-1 levanta ValueError")

    print("\n=== Todos os 10 testes passaram ===")

if __name__ == "__main__":
    _smoke_test()
