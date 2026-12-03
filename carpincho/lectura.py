"""Qué se leyó de verdad: las estadísticas de KOReader (por Syncthing) cruzadas con el mapa de cada edición.

KOReader guarda, por libro (identificado con un MD5 parcial del archivo), cada página leída con su
duración y el total de páginas de ese momento. El mapa de la edición dice cuánto texto tiene cada parte,
así que la página p de N cae en la parte que contiene la fracción p/N del texto. Es aproximado (las fotos
ocupan páginas), pero alcanza para separar notas terminadas de abandonadas y salteadas.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path

from .estado import CASA

# La carpeta de ajustes de KOReader sincronizada desde el lector (Syncthing, solo recibir).
STATS = CASA / "koreader" / "statistics.sqlite3"
MAPAS = CASA / "mapas"
MIN_SEG = 4  # menos que esto es pasar de página, no leer


def md5_parcial(path: Path) -> str:
    """El mismo MD5 parcial que KOReader (util.partialMD5): 1 KiB en 0, 1K, 4K, 16K… hasta 1024·4^10."""
    m = hashlib.md5()
    with open(path, "rb") as f:
        for i in range(-1, 11):
            f.seek(0 if i < 0 else 1024 << (2 * i))
            b = f.read(1024)
            if not b:
                break
            m.update(b)
    return m.hexdigest()


def _paginas(db: sqlite3.Connection, md5: str) -> tuple[dict[int, int], int] | None:
    fila = db.execute("SELECT id FROM book WHERE md5 = ?", (md5,)).fetchone()
    if not fila:
        return None
    filas = db.execute("SELECT page, duration, total_pages FROM page_stat_data WHERE id_book = ?", (fila[0],)).fetchall()
    if not filas:
        return None
    total = Counter(t for _, _, t in filas).most_common(1)[0][0]  # el total con el que más se leyó
    leidas: dict[int, int] = defaultdict(int)
    for p, dur, t in filas:
        if t and dur >= MIN_SEG:
            leidas[round(p * total / t)] += dur  # llevar todo a la misma escala de páginas
    return leidas, total


def notas(desde: date | None = None) -> list[dict]:
    """Una fila por nota publicada y abierta en KOReader: cobertura (0 a 1), segundos y estado."""
    if not STATS.exists() or not MAPAS.exists():
        return []
    db = sqlite3.connect(f"file:{STATS}?mode=ro", uri=True)
    out = []
    for archivo in sorted(MAPAS.glob("*.json")):
        mapa = json.loads(archivo.read_text())
        if not mapa.get("md5") or (desde and date.fromisoformat(mapa["dia"]) < desde):
            continue
        r = _paginas(db, mapa["md5"])
        if not r:
            continue
        leidas, total = r
        chars = sum(p["chars"] for p in mapa["partes"]) or 1
        ini = 0
        for parte in mapa["partes"]:
            fin = ini + parte["chars"]
            if parte.get("url"):
                p0, p1 = int(ini / chars * total) + 1, max(int(ini / chars * total) + 1, round(fin / chars * total))
                rango = range(p0, p1 + 1)
                vistas = [p for p in rango if p in leidas]
                cobertura = len(vistas) / len(rango)
                # Terminada: leyó casi todo, o llegó al final habiéndole dedicado tiempo.
                llego = any(p in leidas for p in rango[-max(1, len(rango) // 5):])
                estado = ("terminada" if cobertura >= 0.75 or (llego and cobertura >= 0.5) else
                          "empezada" if cobertura >= 0.15 else "salteada")
                out.append({"dia": mapa["dia"], "numero": mapa["numero"], "fuente": parte["fuente"],
                            "seccion": parte["seccion"], "titulo": parte["titulo"], "url": parte["url"],
                            "cobertura": round(cobertura, 2), "segundos": sum(leidas[p] for p in vistas),
                            "estado": estado})
            ini = fin
    return out


def historial(dias: int = 30, minimo: int = 3) -> str:
    """Resumen para el LLM: qué fuentes y secciones termina, empieza y deja. Vacío si hay pocos datos."""
    ns = notas(date.today() - timedelta(days=dias))
    if len(ns) < minimo:
        return ""
    por: dict[str, Counter] = defaultdict(Counter)
    for n in ns:
        por[n["fuente"]][n["estado"]] += 1
        por["sección " + n["seccion"]][n["estado"]] += 1
    lineas = []
    for k, c in sorted(por.items(), key=lambda kv: -sum(kv[1].values())):
        tot = sum(c.values())
        lineas.append(f"- {k}: de {tot}, {c['terminada']} terminadas, {c['empezada']} empezadas y dejadas, "
                      f"{c['salteada']} salteadas")
    terminadas = [n["titulo"] for n in ns if n["estado"] == "terminada"][-8:]
    if terminadas:
        lineas.append("Últimas que terminó: " + " · ".join(f"«{t}»" for t in terminadas))
    return "\n".join(lineas)
