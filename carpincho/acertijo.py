"""El acertijo del día, para la página del mate (la respuesta va al final de la edición).

Rota según el día de la semana entre tres tipos, todos con la respuesta verificada:
- acertijo: uno clásico de config/acertijos.yaml, en orden y sin repetir;
- cifras: llegar a un número con seis dados (como en «Cifras y letras»), generado y resuelto por fuerza bruta,
  elegido para que salga con tres o cuatro números, o sea, de cabeza;
- secuencia: ¿qué número sigue?, generada a partir de una regla conocida.
Todo sale de una semilla con la fecha: si la edición se rearma el mismo día, el acertijo es el mismo.
"""
from __future__ import annotations

import random
from datetime import date
from pathlib import Path

import yaml

ACERTIJOS = Path(__file__).resolve().parent.parent / "config" / "acertijos.yaml"
# lunes a domingo
ROTACION = ["cifras", "acertijo", "secuencia", "acertijo", "cifras", "acertijo", "secuencia"]


def clasico(publicadas: dict[str, str]) -> dict | None:
    """El primero de la lista que no salió; si salieron todos, el que salió hace más tiempo."""
    lista = yaml.safe_load(ACERTIJOS.read_text()) or []
    if not lista:
        return None
    a = min(lista, key=lambda x: (publicadas.get(f"acertijo:{x['id']}", ""), lista.index(x)))
    return {"tipo": "acertijo", "titulo": "El acertijo", "enunciado": a["enunciado"].strip(),
            "respuesta": a["respuesta"].strip(), "explicacion": a.get("explicacion", "").strip(),
            "url": f"acertijo:{a['id']}"}


# --- Cifras -------------------------------------------------------------------------------------------
_PREC = {"+": 1, "−": 1, "×": 2, "÷": 2}


def _juntar(x, ex, px, y, ey, py, op):
    """Arma 'x op y' con los paréntesis justos."""
    p = _PREC[op]
    izq = ex if px >= p else f"({ex})"
    der = ey if py > p or (py == p and op in "+×") else f"({ey})"
    return f"{izq} {op} {der}", p


def _alcanzables(nums: list[int], hasta: int = 4) -> dict[int, tuple[str, int]]:
    """Para cada valor que se alcanza con a lo sumo 'hasta' de los números: la expresión más corta y cuántos usa."""
    n = len(nums)
    f: dict[int, dict[int, tuple[str, int]]] = {1 << i: {v: (str(v), 3)} for i, v in enumerate(nums)}
    mejor: dict[int, tuple[str, int]] = {v: (str(v), 1) for v in nums}
    mascaras = sorted((m for m in range(1, 1 << n) if 1 < bin(m).count("1") <= hasta), key=lambda m: bin(m).count("1"))
    for m in mascaras:
        vals: dict[int, tuple[str, int]] = {}
        a = (m - 1) & m
        while a:
            b = m ^ a
            if a < b:  # cada partición una vez
                for u, eu in f[a].items():
                    for w, ew in f[b].items():
                        (x, (ex, px)), (y, (ey, py)) = ((u, eu), (w, ew)) if u >= w else ((w, ew), (u, eu))
                        cands = [(x + y, "+"), (x * y, "×")]
                        if x > y:
                            cands.append((x - y, "−"))
                        if y > 1 and x % y == 0:
                            cands.append((x // y, "÷"))
                        for v, op in cands:
                            if v not in vals:
                                vals[v] = _juntar(x, ex, px, y, ey, py, op)
            a = (a - 1) & m
        f[m] = vals
        c = bin(m).count("1")
        for v, (e, _) in vals.items():
            if v not in mejor or mejor[v][1] > c:
                mejor[v] = (e, c)
    return mejor


def cifras(rng: random.Random) -> dict:
    while True:
        grandes = rng.sample([25, 50, 75, 100], rng.choice([1, 2]))
        nums = sorted(grandes + rng.sample(list(range(1, 11)) * 2, 6 - len(grandes)), reverse=True)
        mejor = _alcanzables(nums)
        objetivos = sorted(v for v, (_, c) in mejor.items() if 101 <= v <= 499 and c in (3, 4) and v % 10)
        if objetivos:
            break
    t = rng.choice(objetivos)
    expr, c = mejor[t]
    return {"tipo": "cifras", "titulo": "Cifras",
            "enunciado": f"Llegá a {t} con estos números: {' · '.join(map(str, nums))}. Valen la suma, la resta, "
                         "la multiplicación y la división exacta; cada número se usa una vez como mucho y no hace "
                         "falta usarlos todos.",
            "respuesta": f"{expr} = {t}",
            "explicacion": f"Alcanza con {c} de los seis números. Puede haber otros caminos."}


# --- Secuencias ---------------------------------------------------------------------------------------
def _primos(desde: int, n: int) -> list[int]:
    out, k = [], max(2, desde)
    while len(out) < n:
        if all(k % d for d in range(2, int(k ** 0.5) + 1)):
            out.append(k)
        k += 1
    return out


def secuencia(rng: random.Random) -> dict:
    tipo = rng.randrange(7)
    if tipo == 0:
        a, d, s = rng.randint(1, 9), rng.randint(1, 4), rng.randint(1, 3)
        t = [a]
        for k in range(6):
            t.append(t[-1] + d + k * s)
        regla = f"Las diferencias crecen de a {s}: +{d}, +{d + s}, +{d + 2 * s}… y la que sigue es +{d + 5 * s}."
    elif tipo == 1:
        m, c, a = rng.choice([2, 3]), rng.choice([-1, 1, 2, 3]), rng.randint(1, 4)
        t = [a]
        for _ in range(6):
            t.append(t[-1] * m + c)
        regla = f"Cada número es el anterior por {m}, {'más' if c > 0 else 'menos'} {abs(c)}."
    elif tipo == 2:
        a, d1, b, d2 = rng.randint(1, 9), rng.randint(2, 5), rng.randint(20, 40), -rng.randint(1, 3)
        t = [a + (k // 2) * d1 if k % 2 == 0 else b + (k // 2) * d2 for k in range(7)]
        regla = (f"Son dos secuencias intercaladas: en los lugares impares sube de a {d1} ({a}, {a + d1}, …) y en "
                 f"los pares baja de a {-d2} ({b}, {b + d2}, …).")
    elif tipo == 3:
        k0, c = rng.randint(1, 4), rng.choice([-1, 1, 2, 3])
        t = [(k0 + i) ** 2 + c for i in range(7)]
        regla = f"Son los cuadrados ({k0 ** 2}, {(k0 + 1) ** 2}, {(k0 + 2) ** 2}…) {'más' if c > 0 else 'menos'} {abs(c)}."
    elif tipo == 4:
        a, b = rng.randint(1, 5), rng.randint(2, 7)
        t = [a, b]
        while len(t) < 7:
            t.append(t[-1] + t[-2])
        regla = "Cada número es la suma de los dos anteriores (como la de Fibonacci, con otro arranque)."
    elif tipo == 5:
        s, sm, m = rng.randint(1, 5), rng.randint(1, 4), rng.choice([2, 3])
        t = [s]
        for k in range(6):
            t.append(t[-1] + sm if k % 2 == 0 else t[-1] * m)
        regla = f"Alterna dos operaciones: sumar {sm} y multiplicar por {m}."
    else:
        t = _primos(rng.randint(5, 40), 7)
        regla = "Son números primos consecutivos: solo se dividen por 1 y por sí mismos."
    return {"tipo": "secuencia", "titulo": "¿Qué número sigue?",
            "enunciado": ", ".join(map(str, t[:6])) + ", …",
            "respuesta": str(t[6]), "explicacion": regla}


def del_dia(dia: date, publicadas: dict[str, str]) -> dict | None:
    rng = random.Random(dia.toordinal())
    tipo = ROTACION[dia.weekday()]
    if tipo == "acertijo":
        return clasico(publicadas) or cifras(rng)
    return cifras(rng) if tipo == "cifras" else secuencia(rng)
