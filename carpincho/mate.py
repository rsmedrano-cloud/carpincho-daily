"""La página del mate: lo liviano antes de la lectura dura.

Cita del día (Wikiquote en inglés y en castellano), palabra del día (RAE y Merriam-Webster),
efemérides (Wikipedia en castellano; el LLM elige las de música y ciencia) y pensamientos de ducha
(comunidad Showerthoughts de Lemmy: Reddit no deja leer desde el servidor sin credenciales).
Todo texto viene de la fuente; el LLM solo elige por índice. Cada pieza puede faltar sin romper nada.
"""
from __future__ import annotations

import html
import json
import re
import sys
import urllib.parse
from datetime import date

import feedparser

from . import sources

MESES_EN = ["January", "February", "March", "April", "May", "June", "July", "August", "September",
            "October", "November", "December"]


def log(msg: str) -> None:
    print(msg, file=sys.stderr)


def _wiki(texto: str) -> str:
    """Wikitexto a texto plano: enlaces, negritas, <br/>, comentarios."""
    t = re.sub(r"<!--.*?-->", "", texto, flags=re.S)
    t = re.sub(r"<br\s*/?>", " / ", t)
    t = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]*)\]\]", r"\1", t)
    t = re.sub(r"'{2,}", "", t)
    t = re.sub(r"<[^>]+>", "", t)
    return re.sub(r"\s+", " ", html.unescape(t)).strip(" /")


def _args(s: str) -> list[str]:
    """Parte los argumentos de una plantilla por '|' de primer nivel (respeta [[ ]] y {{ }})."""
    out, cur, prof = [], "", 0
    i = 0
    while i < len(s):
        par = s[i:i + 2]
        if par in ("[[", "{{"):
            prof += 1
            cur += par
            i += 2
            continue
        if par in ("]]", "}}"):
            prof -= 1
            cur += par
            i += 2
            continue
        if s[i] == "|" and prof == 0:
            out.append(cur)
            cur = ""
        else:
            cur += s[i]
        i += 1
    return out + [cur]


def _wikitexto(host: str, pagina: str) -> str:
    u = f"https://{host}/w/api.php?action=parse&prop=wikitext&format=json&page={urllib.parse.quote(pagina)}"
    return json.loads(sources.get(u, timeout=15))["parse"]["wikitext"]["*"]


def cita_en(dia: date) -> dict | None:
    w = _wikitexto("en.wikiquote.org", f"Wikiquote:Quote of the day/{MESES_EN[dia.month - 1]} {dia.day}, {dia.year}")
    q = re.search(r"\|\s*quote\s*=(.*?)\n\|\s*author\s*=(.*?)\n", w, re.S)
    return {"texto": _wiki(q.group(1)), "autor": _wiki(q.group(2)), "lang": "en"} if q else None


def cita_es(dia: date) -> dict | None:
    """es.wikiquote guarda una plantilla por día (Plantilla:MMDD) con un #switch por año."""
    w = _wikitexto("es.wikiquote.org", f"Plantilla:{dia:%m%d}")
    ramas = dict(re.findall(r"\|\s*(\d{4}|#default)\s*=\s*(\{\{CitaDía.*?\}\})\s*(?=\n\||\n\}\}|$)", w, re.S))
    rama = ramas.get(str(dia.year)) or ramas.get("#default") or (list(ramas.values())[-1] if ramas else None)
    if not rama:
        return None
    a = _args(rama[2:-2])
    if len(a) < 3:
        return None
    return {"texto": _wiki(a[1]), "autor": _wiki(a[2]), "quien": _wiki(a[4]) if len(a) > 4 and "=" not in a[4] else "",
            "lang": "es"}


def palabra_es() -> dict | None:
    portada = sources.get("https://dle.rae.es/", timeout=15).decode(errors="replace")
    m = re.search(r'<a href="/([^"?#]+)[^"]*" class="c-word-day__link"><span class="c-word-day__word">([^<]+)<', portada)
    if not m:
        return None
    ficha = sources.get("https://dle.rae.es/" + m.group(1), timeout=15).decode(errors="replace")
    ol = re.search(r'<ol class="c-definitions.*?</ol>', ficha, re.S)
    if not ol:
        return None
    acepciones = []
    for li in re.findall(r"<li[^>]*>(.*?)</li>", ol.group(0), re.S):
        li = re.split(r'<div class="c-word-list|Sinónimos y afines', li)[0]
        t = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", li))).strip()
        t = re.sub(r"\s+([.,;:])", r"\1", t)
        if t:
            acepciones.append(t)
    return {"palabra": html.unescape(m.group(2)), "acepciones": acepciones[:3]} if acepciones else None


def palabra_en() -> dict | None:
    f = feedparser.parse(sources.get("https://www.merriam-webster.com/wotd/feed/rss2", timeout=15))
    if not f.entries:
        return None
    e = f.entries[0]
    t = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", e.summary))).strip()
    m = re.search(r"is:\s*(.+?)\s*•\s*(\\.+?\\)\s*•\s*(\w+)\s+(.*?)\s*//\s*(.*?)\s*(?://|See the entry)", t)
    if not m:
        return None
    return {"palabra": m.group(1), "pron": m.group(2), "tipo": m.group(3),
            "definicion": m.group(4), "ejemplo": m.group(5)}


def efemerides(dia: date) -> list[dict]:
    u = f"https://api.wikimedia.org/feed/v1/wikipedia/es/onthisday/all/{dia:%m}/{dia:%d}"
    d = json.loads(sources.get(u, timeout=20))
    out = []
    for tipo, quien in (("events", ""), ("births", "Nace "), ("deaths", "Muere ")):
        for x in d.get(tipo, []):
            desc = " ".join(p.get("description", "") for p in x.get("pages", [])[:2])
            out.append({"anio": x.get("year"), "texto": quien + x.get("text", "").strip(), "pista": desc[:120]})
    return out


def duchas(n: int = 25) -> list[dict]:
    u = ("https://lemmy.world/api/v3/post/list?community_name=showerthoughts@lemmy.world"
         f"&sort=TopWeek&limit={n}")
    posts = json.loads(sources.get(u, timeout=15)).get("posts", [])
    out = []
    for p in posts:
        t = p["post"]["name"].strip()
        if p["counts"]["score"] >= 20 and 20 <= len(t) <= 220 and not p["post"].get("nsfw"):
            out.append({"texto": t, "url": p["post"]["ap_id"], "votos": p["counts"]["score"]})
    return out


MUSICA_CIENCIA = re.compile(r"(?i)músic|compositor|cantante|banda|álbum|disco|ópera|sinfon|guitarr|pianist|"
                            r"científic|físic|químic|matemátic|astrónom|biólog|inventor|ingenier|"
                            r"descubr|teorema|vacuna|telescopio|satélite|computador|ordenador|internet|espacial")


def juntar(dia: date) -> dict:
    """Todo lo crudo; quien llama elige (con o sin LLM) qué efemérides y qué pensamientos van."""
    partes = {"cita_en": cita_en, "cita_es": cita_es, "palabra_es": palabra_es, "palabra_en": palabra_en,
              "efemerides": efemerides, "duchas": duchas}
    out = {}
    for k, f in partes.items():
        try:
            out[k] = f(dia) if k in ("cita_en", "cita_es", "efemerides") else f()
        except Exception as ex:  # noqa: BLE001
            log(f"  ✗ mate/{k}: {ex}")
            out[k] = None
    return out


def sin_llm(crudo: dict, vistas: set[str]) -> dict:
    efes = [e for e in crudo.get("efemerides") or [] if MUSICA_CIENCIA.search(e["texto"] + " " + e["pista"])]
    ds = sorted((d for d in crudo.get("duchas") or [] if d["url"] not in vistas), key=lambda d: -d["votos"])
    return {**crudo, "efemerides": efes[:1], "duchas": ds[:3]}
