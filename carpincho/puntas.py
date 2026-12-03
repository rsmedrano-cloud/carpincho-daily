"""Puntas: titulares secos de lo que pasa, para investigar por cuenta propia si algo llama la atención.

Dos fuentes, ninguna de ellas un diario con línea editorial:
- canales públicos de Telegram (la vista web t.me/s/CANAL, sin cuenta): alertas tipo cable, como Finanzas Argy
  o Insider Paper (las cuentas de X no se pueden leer sin login);
- el portal «Current events» de Wikipedia en inglés del día anterior: hechos en una línea, con la fuente
  citada y redactados con la regla de punto de vista neutral.
"""
from __future__ import annotations

import html
import json
import re
import urllib.parse
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from . import sources

ART = ZoneInfo("America/Argentina/Buenos_Aires")
# Emojis y banderas: el e-ink no los tiene en la fuente y saldrían como cuadraditos.
EMOJI = re.compile("[\U0001F000-\U0001FAFF\U00002600-\U000027BF\U0001F1E6-\U0001F1FF️‍⃣]+")
# Lo que agregan los canales tipo cable alrededor del titular.
RUIDO = re.compile(r"(?i)\bREAD:\s*\S+|Follow @\w+( for more( news)?)?|https?://\S+|"
                   r"^\s*(BREAKING|FLASH|JUST IN|URGENT|NEW|UPDATE)\s*[:\-–]\s*")
INVISIBLES = re.compile("[\u200b-\u200f\u2060\ufeff]")


def _pagina(canal: str, antes: str = "") -> list[tuple[str, str, str]]:
    """(post, fecha, html del texto) de una página de la vista web, de la más vieja a la más nueva."""
    u = f"https://t.me/s/{canal}" + (f"?before={antes}" if antes else "")
    b = sources.get(u, timeout=20).decode(errors="replace")
    out = []
    for blk in re.split(r'(?=<div class="tgme_widget_message_wrap)', b)[1:]:
        t = re.search(r'class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>', blk, re.S)
        d = re.search(r'datetime="([^"]+)"', blk)
        link = re.search(r'data-post="([^"]+)"', blk)
        if t and d and link:
            out.append((link.group(1), d.group(1), t.group(1)))
    return out


def telegram(canal: str, nombre: str, horas: int = 24, lang: str = "es", paginas: int = 6) -> list[dict]:
    desde = datetime.now(timezone.utc) - timedelta(hours=horas)
    posts, antes = [], ""
    for _ in range(paginas):  # cada página trae unos 20 mensajes; los canales muy activos necesitan varias
        pag = _pagina(canal, antes)
        posts += pag
        if not pag or datetime.fromisoformat(pag[0][1]) < desde:
            break
        antes = pag[0][0].rsplit("/", 1)[1]
    out, vistos = [], set()
    for post, fecha, cuerpo in posts:
        cuando = datetime.fromisoformat(fecha)
        texto = html.unescape(re.sub(r"<[^>]+>", "", re.sub(r"<br\s*/?>", " ", cuerpo)))
        texto = re.sub(r"\s+", " ", RUIDO.sub(" ", EMOJI.sub(" ", INVISIBLES.sub("", texto)).strip())).strip(" |-–")
        if (post in vistos or cuando < desde or len(texto) < 25
                or re.search(r"(?i)#publicidad|#sponsored|#ad\b", texto)):
            continue
        vistos.add(post)
        out.append({"texto": texto, "hora": cuando.astimezone(ART).strftime("%H:%M"), "cuando": cuando.isoformat(),
                    "fuente": nombre, "url": f"https://t.me/{post}", "lang": lang})
    return out


def _plano(w: str) -> str:
    w = re.sub(r"\{\{[^{}]*\}\}", "", w)
    w = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]*)\]\]", r"\1", w)
    w = re.sub(r"'{2,}", "", w)
    w = re.sub(r"<[^>]+>", "", w)
    return re.sub(r"\s+", " ", html.unescape(w)).strip()


FUERA_WIKI = {"Sports"}
CATEGORIA = re.compile(r"^'''([^']+)'''\s*$")
VINETA = re.compile(r"^(\*+)\s*(.*)$")
REF = re.compile(r"\[(https?://\S+) \(([^)]*)\)\]")


def wikipedia(dia: date) -> list[dict]:
    """Los hechos del portal «Current events» de ese día: cada viñeta final es una noticia con sus fuentes."""
    pagina = f"Portal:Current events/{dia.year} {dia:%B} {dia.day}"
    u = ("https://en.wikipedia.org/w/api.php?action=parse&prop=wikitext&format=json&page="
         + urllib.parse.quote(pagina))
    lineas = json.loads(sources.get(u, timeout=20))["parse"]["wikitext"]["*"].splitlines()
    out, cat, temas = [], "", {}
    for k, linea in enumerate(lineas):
        c = CATEGORIA.match(linea)
        if c:
            cat, temas = c.group(1).strip(), {}
            continue
        m = VINETA.match(linea)
        if not m or cat in FUERA_WIKI:
            continue
        nivel, cuerpo = len(m.group(1)), m.group(2)
        sig = VINETA.match(lineas[k + 1]) if k + 1 < len(lineas) else None
        if sig and len(sig.group(1)) > nivel:  # tiene hijos: es un tema, no una noticia
            temas = {n: t for n, t in temas.items() if n < nivel} | {nivel: _plano(cuerpo)}
            continue
        refs = REF.findall(cuerpo)
        texto = _plano(re.sub(r"\[https?://[^\]]*\]", "", cuerpo))
        if not refs or len(texto) < 30:
            continue
        tema = " / ".join(temas[n] for n in sorted(temas) if n < nivel)
        out.append({"texto": texto, "hora": "", "cuando": f"{dia.isoformat()}T00:00:00+00:00",
                    "fuente": "Wikipedia · " + _plano(refs[0][1]), "url": refs[0][0],
                    "tema": cat + (f" — {tema}" if tema else ""), "lang": "en"})
    return out


def juntar(canales: list[dict], horas: int = 24, wiki: date | None = None) -> list[dict]:
    """Todas las candidatas, las más nuevas primero (las de Wikipedia, del día anterior, quedan al final)."""
    todas = []
    for c in canales:
        try:
            todas += telegram(c["canal"], c["nombre"], horas, c.get("lang", "es"))
        except Exception as ex:  # noqa: BLE001
            print(f"  ✗ puntas/{c['canal']}: {ex}")
    if wiki:
        try:
            todas += wikipedia(wiki)
        except Exception as ex:  # noqa: BLE001
            print(f"  ✗ puntas/wikipedia: {ex}")
    return orden(todas)


def primera_oracion(texto: str) -> str:
    return re.split(r"(?<=[.!?])\s", texto)[0]


def fiel(recorte: str, original: str) -> bool:
    """¿El recorte usa las palabras del original? (para no dejar que el LLM reescriba lo que ya está en castellano)"""
    palabras = lambda s: [w for w in re.findall(r"\w+", s.lower()) if len(w) > 3]
    r, o = palabras(recorte), set(palabras(original))
    return bool(r) and sum(w in o for w in r) / len(r) >= 0.85


def orden(ps: list[dict]) -> list[dict]:
    """Primero las alertas con hora, de la más nueva a la más vieja; después los hechos de ayer de Wikipedia."""
    return sorted(ps, key=lambda p: (bool(p.get("hora")), p["cuando"]), reverse=True)
