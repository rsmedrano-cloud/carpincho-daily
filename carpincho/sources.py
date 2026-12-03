"""Fuentes: feeds, mercados, GitHub, GitLab. Todo lo que sale de acá es dato, no texto del modelo."""
from __future__ import annotations

import hashlib
import html
import json
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

import io
from collections import Counter

import feedparser
from pypdf import PdfReader
import trafilatura

# Algunos sitios (varios diarios y sociedades literarias) rechazan clientes que no parecen navegador.
UA = "Mozilla/5.0 (X11; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0 carpincho-daily/0.1"


# Wikimedia pide que los programas se identifiquen como programas (y bloquea a los que dicen ser navegadores).
UA_BOT = "CarpinchoDaily/0.1 (personal e-reader newspaper, a few requests per day; non-commercial) Python-urllib"
WIKIMEDIA = re.compile(r"^https://([a-z-]+\.)?(wikipedia|wikiquote|wikimedia)\.org/")


def get(url: str, timeout: int = 20) -> bytes:
    ua = UA_BOT if WIKIMEDIA.match(url) else UA
    url = urllib.parse.quote(url, safe=":/?#[]@!$&'()*+,;=%~")  # tildes y eñes (p. ej. la palabra del día de la RAE)
    for intento in range(2):
        req = urllib.request.Request(url, headers={"User-Agent": ua})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as ex:
            if ex.code != 429 or intento:
                raise
            espera = ex.headers.get("Retry-After", "")
            time.sleep(min(int(espera), 60) if espera.isdigit() else 20)  # "más despacio": una vez y de nuevo
    raise RuntimeError("inalcanzable")


def get_json(url: str):
    return json.loads(get(url))


@dataclass
class Article:
    title: str
    url: str
    source: str
    summary: str = ""
    published: datetime | None = None
    lang: str = "en"
    paragraphs: list[str] = field(default_factory=list)
    bajada: str = ""
    image_url: str = ""
    image: bytes | None = None
    lado: str = ""          # oficialista | opositor (Argentina)
    datos: str = ""         # línea extra: estrellas, lenguaje, versión…
    volanta: str = ""       # si la nota lleva una volanta propia ("Tolkien, por ahí")

    @property
    def words(self) -> int:
        return sum(len(p.split()) for p in self.paragraphs)

    @property
    def minutes(self) -> int:
        return max(1, round(self.words / 230))

    @property
    def slug(self) -> str:
        return "a" + hashlib.sha1(self.url.encode()).hexdigest()[:10]


def strip_html(s: str) -> str:
    s = re.sub(r"<[^>]+>", " ", s or "")
    return re.sub(r"\s+", " ", html.unescape(html.unescape(s))).strip()  # hay feeds con doble escape


# --- Exclusiones duras (config/interests.yaml) ---

def excluido(a: Article, reglas: dict[str, list[str]]) -> str | None:
    texto = f"{a.title} {a.summary}".lower()
    for nombre, patrones in reglas.items():
        for p in patrones:
            if re.search(p, texto):
                return nombre
    return None


# --- Feeds y texto completo ---

def feed(url: str, source: str, n: int = 10, lang: str = "en") -> list[Article]:
    parsed = feedparser.parse(get(url))
    out = []
    for e in parsed.entries[:n]:
        when = None
        if getattr(e, "published_parsed", None):
            when = datetime(*e.published_parsed[:6], tzinfo=timezone.utc)
        img = ""
        for m in (e.get("media_content") or []) + (e.get("media_thumbnail") or []):
            if m.get("url"):
                img = m["url"]
                break
        out.append(Article(
            title=strip_html(e.get("title", "")), url=e.get("link", ""), source=source,
            summary=re.sub(r"\s*The post .{0,300}? appeared first on .{0,80}?\.?$", "",
                           strip_html(e.get("summary", "")))[:600], published=when, lang=lang, image_url=img,
        ))
    return out


def _pdf_parrafos(data: bytes) -> list[str]:
    """Texto de un PDF académico en párrafos: sin encabezados repetidos, sin números de página,
    sin cortes de palabra y sin la bibliografía."""
    paginas = [(p.extract_text() or "").splitlines() for p in PdfReader(io.BytesIO(data)).pages]
    repetidas = Counter(l.strip() for pag in paginas for l in set(pag) if l.strip())
    umbral = max(3, len(paginas) * 0.3)
    lineas = [l.rstrip() for pag in paginas for l in pag
              if l.strip() and repetidas[l.strip()] < umbral and not re.fullmatch(r"\s*\d{1,4}\s*", l)]
    corte = next((i for i in range(len(lineas) - 1, len(lineas) // 2, -1)
                  if re.fullmatch(r"\s*(references|works cited|bibliography|referencias|bibliografía)\s*",
                                  lineas[i], re.I)), None)
    if corte:
        lineas = lineas[:corte]
    largos = sorted(len(l) for l in lineas) or [80]
    tipico = largos[int(len(largos) * 0.7)]
    parrafos, actual = [], ""
    for l in lineas:
        l = l.strip()
        if actual.endswith("-") and l[:1].islower():
            actual = actual[:-1] + l
        else:
            actual = f"{actual} {l}".strip()
        if len(l) < tipico * 0.75 and re.search(r"[.?!:\"”’)]$", l):
            parrafos.append(actual)
            actual = ""
    if actual:
        parrafos.append(actual)
    parrafos = [p for p in parrafos if len(p.split()) > 3]
    # Arrancar en la introducción (lo anterior es ficha: revista, ISSN, licencia, abstract, keywords).
    for i, p in enumerate(parrafos[:12]):
        m = re.search(r"\b(?:1\.?\s*)?(Introduction|Introducción)\b", p)
        if m:
            parrafos = [p[m.start():]] + parrafos[i + 1:]
            break
    # Cortar las declaraciones finales.
    fin = next((i for i, p in enumerate(parrafos) if i > len(parrafos) // 2 and re.match(
        r"(Author Contributions|Funding|Conflicts? of Interest|Acknowledg|Declarations?|Data Availability"
        r"|Ethical|Notes on contributor)", p)), None)
    return parrafos[:fin] if fin else parrafos


def extract(article: Article, min_words: int = 250) -> bool:
    """Texto completo limpio y la foto principal. False si no alcanza (paywall, página vacía).
    Si la página es la ficha de un artículo académico (abstract + PDF), lee el PDF."""
    try:
        raw = get(article.url).decode("utf-8", errors="replace")
    except Exception:
        try:
            raw = trafilatura.fetch_url(article.url)
        except Exception:
            return False
    if not raw:
        return False
    text = trafilatura.extract(raw, include_comments=False, include_tables=False,
                               include_links=False, favor_precision=True)
    if not text:
        return False
    article.paragraphs = [p.strip() for p in text.split("\n") if p.strip()]
    pdf = re.search(r'citation_pdf_url"\s+content="([^"]+)"', raw)
    if pdf and (article.words < 2000 or re.search(r"\babstract\b", text[:400], re.I)):
        try:
            parrafos = _pdf_parrafos(get(html.unescape(pdf.group(1)), timeout=60))
            if sum(len(p.split()) for p in parrafos) > article.words:
                article.paragraphs = parrafos
        except Exception:
            pass
    sin_titulo = not article.title or article.title == article.url  # una punta: solo el link
    if not article.image_url or sin_titulo:
        try:
            meta = trafilatura.extract_metadata(raw)
        except Exception:
            meta = None
        if meta:
            article.image_url = article.image_url or meta.image or ""
            if sin_titulo and meta.title:
                article.title = meta.title.strip()
                article.source = meta.sitename or article.source
                article.summary = article.summary or meta.description or ""
    return article.words >= min_words


# --- Nicho: descubrimiento vía un resumen periódico que junta links (p. ej. «Tolkien Gleanings») ---

NO_LEER = ("amazon.", "youtube.", "youtu.be", "patreon.", "ebay.", "bookshop.", "jurn.link",
           "gutenberg", "facebook.", "twitter.", "x.com", "instagram.", "wikipedia.")


def gleanings(feed_url: str, entregas: int = 2, titulo: str = "", marca: str = "") -> list[Article]:
    """Los links del cuerpo de las últimas entregas de un blog-resumen (ensayos, entrevistas, tesis).

    titulo: solo los posts cuyo título lo contiene. marca: un texto que aparece justo antes y justo
    después del cuerpo en el HTML (p. ej. el link a la categoría); sin marca se usa la página entera."""
    out = []
    posts = [a for a in feed(feed_url, "resumen", n=15) if titulo.lower() in a.title.lower()][:entregas]
    for post in posts:
        try:
            html_ = get(post.url).decode("utf-8", errors="replace")
        except Exception:
            continue
        if marca:
            i = html_.find(marca)
            j = html_.find(marca, i + len(marca)) if i >= 0 else -1
            cuerpo = html_[i:j] if j > i else ""
        else:
            cuerpo = html_
        for url, texto in re.findall(r'<a href="(https?://[^"]+)"[^>]*>(.*?)</a>', cuerpo, flags=re.S):
            texto = strip_html(texto).strip("“”\"' ")
            if len(texto) < 12 or any(d in url for d in NO_LEER):
                continue
            dom = urllib.parse.urlparse(url).netloc.removeprefix("www.")
            out.append(Article(title=texto, url=url, source=dom, lang="en", published=post.published))
    return out


# --- Argentina: las dos veredas ---

STOP = set("""de la el en y a los las del que por con un una para se su al lo como más sus es
tras ante sobre entre sin hasta desde pero qué cómo cuál quién este esta esto ese esa fue son
ser hay tiene van dijo según vs ya no si le les nos mi tu""".split())


def _tokens(t: str) -> set[str]:
    return {w for w in re.findall(r"[a-záéíóúñü0-9]{4,}", t.lower()) if w not in STOP}


def sin_repetir(arts: list[Article], comunes: int = 2) -> list[Article]:
    """Saca titulares que comparten `comunes` palabras o más con uno anterior (dos sobre la recesión, uno)."""
    out, vistos = [], []
    for x in arts:
        tk = _tokens(x.title) - {"economía", "argentina", "gobierno", "milei"}
        if all(len(tk & v) < comunes for v in vistos):
            out.append(x)
            vistos.append(tk)
    return out


def veredas(oficialistas: list[Article], opositores: list[Article], pares: int = 2) -> list[tuple[Article, Article, set]]:
    """Empareja notas de los dos lados por palabras en común del titular y la bajada.
    Sin LLM: es una aproximación; el LLM después elige el tema y confirma que es el mismo."""
    cand = []
    for a in oficialistas:
        ta = _tokens(a.title) | _tokens(a.summary[:200])
        for b in opositores:
            tb = _tokens(b.title) | _tokens(b.summary[:200])
            comun = ta & tb
            if len(comun) >= 2:
                cand.append((len(comun) / len(ta | tb), a, b, comun))
    cand.sort(key=lambda c: -c[0])
    out, usados, temas = [], set(), []
    for _, a, b, comun in cand:
        if a.url in usados or b.url in usados or any(len(comun & t) >= 2 for t in temas):
            continue
        out.append((a, b, comun))
        usados |= {a.url, b.url}
        temas.append(comun)
        if len(out) == pares:
            break
    return out


# --- Mercados (números por código, nunca por el modelo) ---

def market() -> dict:
    out = {"dolares": [], "riesgo": None}
    try:
        for d in get_json("https://dolarapi.com/v1/dolares"):
            if d.get("casa") in ("oficial", "blue", "bolsa", "contadoconliqui", "cripto"):
                out["dolares"].append({
                    "nombre": {"bolsa": "MEP", "contadoconliqui": "CCL"}.get(d["casa"], d["nombre"]),
                    "compra": d.get("compra"), "venta": d.get("venta"),
                })
    except Exception as e:  # noqa: BLE001
        out["error"] = str(e)
    try:
        out["riesgo"] = get_json(
            "https://api.argentinadatos.com/v1/finanzas/indices/riesgo-pais/ultimo").get("valor")
    except Exception:
        pass
    return out


# --- GitHub (vía gh, ya autenticado) ---

def gh(path: str, *args: str, accept: str | None = None):
    cmd = ["gh", "api", "-X", "GET", path, *args]
    if accept:
        cmd += ["-H", f"Accept: {accept}"]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as ex:  # sin gh instalado (o colgado): la sección sale vacía
        print(f"  ✗ gh {path}: {ex}", file=sys.stderr)
        return None
    if r.returncode != 0:
        return None
    return r.stdout if accept and "html" in accept else json.loads(r.stdout or "null")


def proyectos(grupos: dict, dias: int, estrellas_min: int, excluir_topics: list[str],
              extra: int = 0) -> list[Article]:
    """Repos nuevos por grupo de topics (cupo por grupo), los más estrellados. El cuerpo es su README."""
    desde = (date.today() - timedelta(days=dias)).isoformat()
    fuera = set(excluir_topics)
    out: list[Article] = []
    tomados: set[str] = set()
    for grupo, g in grupos.items():
        vistos: dict[str, dict] = {}
        for t in g["temas"]:
            res = gh("search/repositories", "-f", f"q=topic:{t} created:>{desde} stars:>={estrellas_min}",
                     "-f", "sort=stars", "-f", "order=desc", "-f", "per_page=8") or {}
            for r in res.get("items", []):
                vistos.setdefault(r["full_name"], r)
        n = 0
        for r in sorted(vistos.values(), key=lambda r: -r["stargazers_count"]):
            if (r.get("fork") or r.get("archived") or r["full_name"] in tomados
                    or fuera & set(r.get("topics") or [])):
                continue
            readme = gh(f"repos/{r['full_name']}/readme", accept="application/vnd.github.html") or ""
            texto = trafilatura.extract(f"<html><body>{readme}</body></html>", favor_recall=True) or ""
            paras = [p.strip() for p in texto.split("\n") if p.strip()]
            if sum(len(p.split()) for p in paras) < 120:
                continue
            out.append(Article(
                title=r["name"], url=r["html_url"], source=f"GitHub · {r['full_name']}",
                summary=r.get("description") or "", lang="en", paragraphs=paras[:60],
                image_url=f"https://opengraph.githubassets.com/1/{r['full_name']}",
                datos=f"{grupo} · ★ {r['stargazers_count']} · {r.get('language') or '—'} · creado {r['created_at'][:10]}",
            ))
            tomados.add(r["full_name"])
            n += 1
            if n == g["cupo"] + extra:  # extra: candidatas de más para que elija el LLM
                break
    return out


def releases(repos: list[str], dias: int = 7) -> list[dict]:
    """Lo que salió de lo que corrés."""
    desde = (datetime.now(timezone.utc) - timedelta(days=dias)).isoformat()
    out = []
    for repo in repos:
        r = gh(f"repos/{repo}/releases/latest")
        if r and (r.get("published_at") or "") >= desde:
            out.append({"repo": repo.split("/")[1], "tag": r["tag_name"], "fecha": r["published_at"][:10],
                        "url": r["html_url"]})
    return sorted(out, key=lambda x: x["fecha"], reverse=True)


# --- Taller: lo de ayer en un proyecto de GitLab, vía glab (ya autenticado) ---

def taller(project: str, hours: int = 24) -> dict:
    since = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
    pid = urllib.parse.quote(project, safe="")

    def api(path: str):
        r = subprocess.run(["glab", "api", f"projects/{pid}/{path}"],
                           capture_output=True, text=True, timeout=60)
        return json.loads(r.stdout) if r.returncode == 0 and r.stdout.strip() else []

    q = urllib.parse.urlencode({"updated_after": since, "scope": "all", "per_page": 100})
    mrs = api(f"merge_requests?{q}")
    merged = [m for m in mrs if m.get("state") == "merged" and (m.get("merged_at") or "") >= since]
    issues = api(f"issues?{q}")
    closed = [i for i in issues if i.get("state") == "closed" and (i.get("closed_at") or "") >= since]
    opened = [i for i in issues if (i.get("created_at") or "") >= since]
    commits = api("repository/commits?" + urllib.parse.urlencode(
        {"since": since, "all": "true", "per_page": 100}))
    return {
        "merged": [m["title"] for m in merged],
        "closed": [i["title"] for i in closed],
        "opened": [i["title"] for i in opened],
        "commits": len(commits),
    }
