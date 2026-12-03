"""EPUB3 a mano, formato bolsillo (6,13"): tapa, portada de diario, un tema contado desde las dos veredas,
secciones y notas. Tipografías y fotos embebidas. Sin librerías de EPUB."""
from __future__ import annotations

import json
import re
import uuid
import zipfile
from dataclasses import dataclass, field
from datetime import date
from html import escape as e
from pathlib import Path

from . import arte
from .lectura import md5_parcial
from .sources import Article

CSS = (Path(__file__).parent / "eink.css").read_text()
FUENTES = {
    "fonts/fraktur.ttf": arte.FRAKTUR,
    "fonts/oldstandard-bold.ttf": arte.SERIF_B,
    "fonts/oldstandard-italic.ttf": arte.SERIF_I,
    "fonts/oldstandard-regular.ttf": arte.ASSETS / "OldStandard-Regular.ttf",
}

DIAS = "lunes martes miércoles jueves viernes sábado domingo".split()
MESES = ("enero febrero marzo abril mayo junio julio agosto septiembre octubre "
         "noviembre diciembre").split()


def fecha_larga(d: date) -> str:
    return f"{DIAS[d.weekday()].capitalize()} {d.day} de {MESES[d.month - 1]} de {d.year}"


@dataclass
class Section:
    name: str
    slug: str
    articles: list[Article] = field(default_factory=list)


@dataclass
class Edition:
    day: date
    number: int
    headline: str
    resumen: str
    sections: list[Section]
    veredas: list[tuple[Article, Article]] = field(default_factory=list)
    releases: list[dict] = field(default_factory=list)
    market: dict = field(default_factory=dict)
    taller: dict = field(default_factory=dict)
    aviso: str = ""
    title: str = "Carpincho Daily"
    lema: str = "Lectura larga para la mañana"
    ciudad: str = ""                 # de qué hora son las puntas (diario.ciudad)
    veredas_titulo: str = "Argentina"  # la sección de las dos veredas (veredas.titulo)
    lados: dict = field(default_factory=lambda: dict(LADOS))
    principal: Article | None = None  # la elige el LLM; si no, la primera con foto
    mate: dict = field(default_factory=dict)  # la página liviana de antes de leer (mate.py)
    puntas: list[dict] = field(default_factory=list)  # alertas de Telegram (puntas.py)

    @property
    def lead(self) -> Article | None:
        if self.principal:
            return self.principal
        todas = [a for s in self.sections for a in s.articles]
        return next((a for a in todas if a.image), todas[0] if todas else None)


LADOS = {"oficialista": "Cerca del gobierno", "opositor": "Desde la oposición"}  # se pisan con veredas.lados


def page(title: str, body: str, lang: str = "es") -> str:
    return f"""<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" lang="{lang}" xml:lang="{lang}">
<head><meta charset="utf-8"/><title>{e(title)}</title>
<link rel="stylesheet" type="text/css" href="eink.css"/></head>
<body>
{body}
</body></html>
"""


def href(a: Article) -> str:
    return f"{a.slug}.xhtml"


def img(a: Article) -> str:
    return f"img/{a.slug}.jpg"


# --- Piezas de portada ---

def cabecera(ed: Edition) -> str:
    return (f'<div class="cabecera"><p class="cabecera-img"><img src="img/cabecera.png" alt="{e(ed.title)}"/></p>'
            f'<p class="lema">{e(ed.lema)}</p>'
            f'<p class="folio">{e(fecha_larga(ed.day))} · Año I · N.º {ed.number}</p></div>\n')


def recuadro_mercados(m: dict) -> str:
    ds = [d for d in m.get("dolares", []) if d.get("venta")]
    if not ds:
        return ""
    celdas = [f'<td>{e(d["nombre"])}</td><td class="n">{d["venta"]:,.0f}</td>'.replace(",", ".") for d in ds]
    if m.get("riesgo") is not None:
        celdas.append(f'<td>Riesgo país</td><td class="n">{m["riesgo"]}</td>')
    filas = "".join(f"<tr>{celdas[i]}{celdas[i + 1] if i + 1 < len(celdas) else '<td></td><td></td>'}</tr>"
                    for i in range(0, len(celdas), 2))
    return (f'<div class="recuadro"><p class="rotulo">Mercados · dólar a la venta</p>'
            f'<table class="cifras">{filas}</table></div>')


def recuadro_taller(t: dict) -> str:
    """Lo de ayer en un proyecto propio de GitLab (config: taller); t["titulo"] es su nombre."""
    titulo = (t or {}).get("titulo")
    if not titulo:
        return ""
    entro = "".join(f"<li>{e(x)}</li>" for x in (t.get("merged") or [])[:4])
    return (f'<div class="recuadro"><p class="rotulo">{e(titulo)}, ayer</p>'
            f'<p><b>{t.get("commits", 0)}</b> commits · <b>{len(t.get("merged") or [])}</b> MR mergeados · '
            f'<b>{len(t.get("closed") or [])}</b> issues cerrados · <b>{len(t.get("opened") or [])}</b> abiertos</p>'
            + (f"<ul>{entro}</ul>" if entro else "") + "</div>")


def recuadro_puntas(ed: Edition) -> str:
    if not ed.puntas:
        return ""
    items = "".join(f'<p class="punta">{"<b>" + e(p["hora"]) + "</b> " if p.get("hora") else ""}{e(p["texto"])} '
                    f'<span class="fuente-chica">({e(p["fuente"])})</span></p>' for p in ed.puntas)
    nota = (f'<p class="fuente-chica">{"Horas de " + e(ed.ciudad) + "; s" if ed.ciudad else "S"}'
            'in hora, lo de ayer según Wikipedia.</p>'
            if any(not p.get("hora") for p in ed.puntas) else "")
    return f'<div class="recuadro"><p class="rotulo">Puntas del día</p>{items}{nota}</div>'


def indice(ed: Edition) -> str:
    minutos = (sum(a.minutes for s in ed.sections for a in s.articles)
               + sum(a.minutes for p in ed.veredas for a in p))
    out = [f'<p class="rotulo-suelto">En esta edición · {minutos} min de lectura</p>']
    if ed.veredas:
        temas = " · ".join(e(a.volanta or a.title) for a, _ in ed.veredas)
        out.append(f'<p class="indice"><a href="argentina.xhtml"><b>{e(ed.veredas_titulo)}</b></a> — {temas}, '
                   f'contado desde las dos veredas</p>')
    for s in ed.sections:
        if s.articles:
            out.append(f'<p class="indice"><a href="{s.slug}.xhtml"><b>{e(s.name)}</b></a> — ' + " · ".join(
                f'<a href="{href(a)}">{e(a.title)}</a> ({a.minutes}′)' for a in s.articles) + "</p>")
    return "".join(out)


def mate_page(ed: Edition) -> str:
    m = ed.mate or {}
    partes = []
    citas = [c for c in (m.get("cita_es"), m.get("cita_en")) if c]
    if citas:
        partes.append('<p class="rotulo-suelto">La cita</p>' + "".join(
            f'<p class="cita" lang="{c["lang"]}">“{e(c["texto"])}”</p>'
            f'<p class="cita-autor">— {e(c["autor"])}' + (f', <i>{e(c["quien"])}</i>' if c.get("quien") else "") + "</p>"
            for c in citas))
    pe, pi = m.get("palabra_es"), m.get("palabra_en")
    if pe or pi:
        s = '<p class="rotulo-suelto">Palabras del día</p>'
        if pe:
            s += (f'<p class="palabra">{e(pe["palabra"])} <span class="fuente-chica">(RAE)</span></p>'
                  + "".join(f'<p class="acepcion">{e(a)}</p>' for a in pe["acepciones"]))
        if pi:
            s += (f'<p class="palabra" lang="en">{e(pi["palabra"])} <span class="pron">{e(pi["pron"])} · {e(pi["tipo"])}</span>'
                  f' <span class="fuente-chica">(Merriam-Webster)</span></p>'
                  f'<p class="acepcion" lang="en">{e(pi["definicion"])}</p>'
                  f'<p class="acepcion" lang="en"><i>{e(pi["ejemplo"])}</i></p>')
        partes.append(s)
    if m.get("efemerides"):
        partes.append('<p class="rotulo-suelto">Un día como hoy</p>' + "".join(
            f'<p class="efemeride"><b>{e(str(x["anio"]))}</b> {e(x["texto"][:1].upper() + x["texto"][1:])}</p>'
            for x in m["efemerides"]))
    if m.get("duchas"):
        partes.append('<p class="rotulo-suelto">Pensamientos de ducha</p>' + "".join(
            f'<p class="ducha" lang="en">{e(d["texto"])}</p>' for d in m["duchas"]))
    ac = m.get("acertijo")
    if ac:
        partes.append(f'<p class="rotulo-suelto">{e(ac["titulo"])}</p><p class="acertijo">{e(ac["enunciado"])}</p>'
                      '<p class="fuente-chica"><a href="solucion.xhtml">Respuesta al final de la edición →</a></p>')
    if not partes:
        return ""
    return page("Con el mate", '<p class="seccion">Con el mate</p>'
                '<p class="lema">Para despertar la cabeza antes de la lectura larga</p>' + "".join(partes))


def portada(ed: Edition) -> str:
    lead = ed.lead
    seccion = (lead.volanta if lead and lead.volanta else
               next((s.name for s in ed.sections if lead in s.articles), ""))
    cuerpo = ""
    if lead:
        foto = f'<p class="foto"><img src="{img(lead)}" alt=""/></p>' if lead.image else ""
        cuerpo = (f'<p class="volanta">{e(seccion)}</p>'
                  f'<p class="titular"><a href="{href(lead)}">{e(ed.headline or lead.title)}</a></p>{foto}'
                  f'<p class="copete">{e(lead.bajada or lead.summary)}</p>'
                  f'<p class="sigue"><a href="{href(lead)}">Leer la nota ({lead.minutes} min) →</a></p>')
    aviso = f'<p class="maqueta">{e(ed.aviso)}</p>' if ed.aviso else ""
    return page("Portada", f"""{cabecera(ed)}{aviso}
<div class="lead">{cuerpo}</div>
<div class="resumen"><p class="rotulo-suelto">El día en dos líneas</p><p class="copete">{e(ed.resumen)}</p></div>
{recuadro_mercados(ed.market)}
{recuadro_puntas(ed)}
{indice(ed)}""")


# --- Páginas interiores ---

def tapa_page() -> str:
    return page("Tapa", '<div class="tapa"><img src="img/tapa.jpg" alt="Tapa"/></div>')


def argentina_page(ed: Edition) -> str:
    pares = "".join(
        f'<div class="nota-portada"><p class="volanta">{e(a.volanta or f"Tema {i}")}</p>'
        f'<p class="titular-chico"><a href="{href(a)}">{e(a.title)}</a></p>'
        f'<p class="meta">{e(ed.lados.get(a.lado, a.lado))} · {e(a.source)} · {a.minutes} min</p>'
        f'<p class="titular-chico"><a href="{href(b)}">{e(b.title)}</a></p>'
        f'<p class="meta">{e(ed.lados.get(b.lado, b.lado))} · {e(b.source)} · {b.minutes} min</p></div>'
        for i, (a, b) in enumerate(ed.veredas, 1))
    return page(ed.veredas_titulo, f'<p class="seccion">{e(ed.veredas_titulo)}</p>'
                f'<p class="rotulo-suelto">Las dos veredas</p>{pares}')


def seccion_page(s: Section, releases: list[dict], taller: dict | None = None) -> str:
    items = "".join(
        f'<div class="nota-portada"><p class="titular-chico"><a href="{href(a)}">{e(a.title)}</a></p>'
        f'<p class="meta">{e(a.source)} · {a.minutes} min</p><p class="copete">{e(a.bajada or a.summary)}</p></div>'
        for a in s.articles)
    salio = ""
    if releases:
        salio = ('<div class="recuadro"><p class="rotulo">Salió, de lo que corrés</p><table class="cifras">'
                 + "".join(f'<tr><td>{e(r["repo"])}</td><td class="n">{e(r["tag"])}</td>'
                           f'<td class="n">{e(r["fecha"][5:])}</td></tr>' for r in releases) + "</table></div>")
    return page(s.name, f'<p class="seccion">{e(s.name)}</p>{recuadro_taller(taller or {})}{salio}{items}')


def nota_page(a: Article, section: str) -> str:
    cuerpo = []
    for i, p in enumerate(a.paragraphs):
        if i == 0 and len(p) > 1:
            cuerpo.append(f'<p class="primero"><span class="capitular">{e(p[0])}</span>{e(p[1:])}</p>')
        else:
            cuerpo.append(f"<p>{e(p)}</p>")
    foto = f'<p class="foto"><img src="{img(a)}" alt=""/></p>' if a.image else ""
    lado = f'{e(LADOS[a.lado])} · ' if a.lado in LADOS else ""
    datos = f'<p class="meta">{e(a.datos)}</p>' if a.datos else ""
    return page(a.title, f"""<div class="nota">
<p class="volanta">{e(a.volanta or section)}</p>
<h1>{e(a.title)}</h1>
<p class="meta">{lado}{e(a.source)} · {a.minutes} min de lectura</p>{datos}
{foto}
<p class="copete">{e(a.bajada or a.summary)}</p>
<div lang="{a.lang}" xml:lang="{a.lang}">{"".join(cuerpo)}</div>
<p class="fin">■</p>
<p class="fuente">Fuente original: {e(a.url)}</p>
</div>""", lang=a.lang)


# --- Armado ---

from .lectura import MAPAS  # noqa: E402


def guardar_mapa(ed: Edition, files: list[tuple[str, str, str]]) -> Path:
    """Qué hay en cada parte del libro y cuánto texto tiene: con esto, las estadísticas de KOReader
    (páginas leídas sobre el total) se traducen a notas leídas o abandonadas (ver lectura.py)."""
    notas = {href(a): (s.name, a) for s in ed.sections for a in s.articles}
    notas.update({href(x): (ed.veredas_titulo, x) for p in ed.veredas for x in p})
    partes = []
    for f, titulo, html_ in files:
        d = {"archivo": f, "titulo": titulo, "chars": len(re.sub(r"<[^>]+>", "", html_))}
        if f in notas:
            sec, a = notas[f]
            d.update({"url": a.url, "fuente": a.source, "seccion": sec, "minutos": a.minutes})
        partes.append(d)
    MAPAS.mkdir(parents=True, exist_ok=True)
    ruta = MAPAS / f"{ed.day.isoformat()}-{ed.number}.json"
    ruta.write_text(json.dumps(
        {"titulo": f"{ed.title} — {ed.day.isoformat()}", "numero": ed.number, "dia": ed.day.isoformat(),
         "partes": partes}, ensure_ascii=False, indent=1))
    return ruta


def build(ed: Edition, out: Path) -> Path:
    arte.NOMBRE = ed.title
    # Primero lo liviano (el mate, con el desayuno), después la portada con lo del día.
    files: list[tuple[str, str, str]] = [("tapa.xhtml", "Tapa", tapa_page())]
    toc: list[tuple[str, str, list[tuple[str, str]]]] = []
    pag_mate = mate_page(ed)
    if pag_mate:
        files.append(("mate.xhtml", "Con el mate", pag_mate))
        toc.append(("Con el mate", "mate.xhtml", []))
    files.append(("portada.xhtml", "Portada", portada(ed)))
    toc.append(("Portada", "portada.xhtml", []))
    if ed.veredas:
        files.append(("argentina.xhtml", ed.veredas_titulo, argentina_page(ed)))
        hijos = []
        for a, b in ed.veredas:
            for x in (a, b):
                files.append((href(x), x.title, nota_page(x, f"{ed.veredas_titulo} · las dos veredas")))
                hijos.append((f"{x.source}: {x.title}", href(x)))
        toc.append((ed.veredas_titulo, "argentina.xhtml", hijos))
    for s in ed.sections:
        if not s.articles:
            continue
        files.append((f"{s.slug}.xhtml", s.name, seccion_page(s, *((ed.releases, ed.taller) if s.slug == "github" else ([], None)))))
        for a in s.articles:
            files.append((href(a), a.title, nota_page(a, s.name)))
        toc.append((s.name, f"{s.slug}.xhtml", [(a.title, href(a)) for a in s.articles]))

    ac = (ed.mate or {}).get("acertijo")
    if ac:
        files.append(("solucion.xhtml", "Respuesta del acertijo", page("Respuesta", (
            f'<p class="seccion">Respuesta</p><p class="rotulo-suelto">{e(ac["titulo"])}</p>'
            f'<p class="acertijo">{e(ac["enunciado"])}</p>'
            f'<p class="palabra">{e(ac["respuesta"])}</p>'
            + (f'<p>{e(ac["explicacion"])}</p>' if ac.get("explicacion") else "")
            + '<p class="fuente-chica"><a href="mate.xhtml">← Volver al mate</a></p>'))))
        toc.append(("Respuesta del acertijo", "solucion.xhtml", []))
    ruta_mapa = guardar_mapa(ed, files)

    adentro = []
    if ed.veredas:
        adentro.append((f"{ed.veredas_titulo} · las dos veredas", ed.veredas[0][0].title))
    for s in ed.sections:
        if s.articles and s.articles[0] is not ed.lead:
            adentro.append((s.articles[0].volanta or s.name, s.articles[0].title))
    duchas = (ed.mate or {}).get("duchas") or []
    imagenes = {"img/tapa.jpg": arte.tapa(fecha_larga(ed.day), ed.number, ed.headline, adentro,
                                          pie=duchas[0]["texto"] if duchas else ""),
                "img/cabecera.png": arte.cabecera()}
    for a in [x for p in ed.veredas for x in p] + [a for s in ed.sections for a in s.articles]:
        if a.image:
            imagenes[img(a)] = a.image

    def li(t: str, h: str, hijos: list) -> str:
        sub = "".join(f'<li><a href="{hh}">{e(tt)}</a></li>' for tt, hh in hijos)
        return f'<li><a href="{h}">{e(t)}</a>' + (f"<ol>{sub}</ol>" if sub else "") + "</li>"
    nav_items = "".join(li(t, h, hijos) for t, h, hijos in toc)
    nav = page("Índice", f'<nav epub:type="toc" id="toc"><h1>Índice</h1><ol>{nav_items}</ol></nav>')

    n = 0
    def np(label, src, inner=""):
        nonlocal n
        n += 1
        return (f'<navPoint id="n{n}" playOrder="{n}"><navLabel><text>{e(label)}</text></navLabel>'
                f'<content src="{src}"/>{inner}</navPoint>')
    puntos = "".join(np(t, h, "".join(np(tt, hh) for tt, hh in hijos)) for t, h, hijos in toc)
    uid = f"urn:uuid:{uuid.uuid5(uuid.NAMESPACE_URL, f'carpincho-daily/{ed.day}/{ed.number}')}"
    ncx = (f'<?xml version="1.0" encoding="utf-8"?><ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" '
           f'version="2005-1"><head><meta name="dtb:uid" content="{uid}"/></head>'
           f'<docTitle><text>{e(ed.title)}</text></docTitle><navMap>{puntos}</navMap></ncx>')

    titulo = f"{ed.title} — {ed.day.isoformat()}"
    manifest = "".join(f'<item id="f{i}" href="{f}" media-type="application/xhtml+xml"/>'
                       for i, (f, _, _) in enumerate(files))
    for i, k in enumerate(imagenes):
        attrs = 'id="cover-img" properties="cover-image"' if k == "img/tapa.jpg" else f'id="i{i}"'
        tipo = "image/png" if k.endswith(".png") else "image/jpeg"
        manifest += f'<item {attrs} href="{k}" media-type="{tipo}"/>'
    manifest += "".join(f'<item id="font{i}" href="{k}" media-type="font/ttf"/>' for i, k in enumerate(FUENTES))
    spine = "".join(f'<itemref idref="f{i}"/>' for i in range(len(files)))
    opf = f"""<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="uid" xml:lang="es">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
<dc:identifier id="uid">{uid}</dc:identifier>
<dc:title>{e(titulo)}</dc:title><dc:language>es</dc:language>
<dc:creator>{e(ed.title)}</dc:creator><dc:date>{ed.day.isoformat()}</dc:date>
<dc:description>{e(ed.resumen)}</dc:description>
<meta property="dcterms:modified">{ed.day.isoformat()}T05:00:00Z</meta>
<meta name="cover" content="cover-img"/>
<meta name="calibre:series" content="{e(ed.title)}"/><meta name="calibre:series_index" content="{ed.number}"/>
</metadata>
<manifest>
<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>
<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>
<item id="css" href="eink.css" media-type="text/css"/>
{manifest}
</manifest>
<spine toc="ncx">{spine}</spine>
</package>"""

    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w") as z:
        z.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml",
                   '<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
                   '<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
                   "</rootfiles></container>", compress_type=zipfile.ZIP_DEFLATED)
        for name, data in [("content.opf", opf), ("nav.xhtml", nav), ("toc.ncx", ncx), ("eink.css", CSS)] + \
                          [(f, c) for f, _, c in files]:
            z.writestr(f"OEBPS/{name}", data, compress_type=zipfile.ZIP_DEFLATED)
        for k, data in imagenes.items():
            z.writestr(f"OEBPS/{k}", data, compress_type=zipfile.ZIP_STORED)
        for k, path in FUENTES.items():
            z.write(path, f"OEBPS/{k}", compress_type=zipfile.ZIP_DEFLATED)
    mapa = json.loads(ruta_mapa.read_text())
    mapa["md5"] = md5_parcial(out)  # así KOReader identifica el libro en sus estadísticas
    ruta_mapa.write_text(json.dumps(mapa, ensure_ascii=False, indent=1))
    return out
