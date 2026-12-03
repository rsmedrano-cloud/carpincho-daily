"""Lo visual: logo, tapa y fotos, preparados para un Kaleido 3 de 6,13" (300 ppi en blanco y negro, 150 en color)."""
from __future__ import annotations

import io
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFont, ImageOps

from . import sources

ASSETS = Path(__file__).parent / "assets"
ORIGINAL = ASSETS / "carpincho-original.png"
FRAKTUR = ASSETS / "UnifrakturMaguntia-Book.ttf"
SERIF_B = ASSETS / "OldStandard-Bold.ttf"
SERIF_I = ASSETS / "OldStandard-Italic.ttf"

# El nombre del diario en la cabecera y la tapa (config/sources.yaml → diario.nombre).
NOMBRE = "Carpincho Daily"

TINTA = (24, 20, 16)
PAPEL = (243, 234, 210)


def _jpeg(img: Image.Image, q: int = 78) -> bytes:
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=q, optimize=True, progressive=False)
    return buf.getvalue()


def logo(width: int = 320) -> bytes:
    """El carpincho como grabado: gris, contraste alto, el papel casi blanco (nítido a 300 ppi)."""
    img = Image.open(ORIGINAL).convert("L")
    w, h = img.size
    img = img.crop((int(w * 0.10), int(h * 0.11), int(w * 0.92), int(h * 0.68)))
    img = ImageOps.autocontrast(img, cutoff=1)
    img = ImageEnhance.Brightness(img).enhance(1.12)
    img = ImageEnhance.Contrast(img).enhance(1.25)
    img.thumbnail((width, width * 2))
    return _jpeg(img, 85)


def _centrado(d: ImageDraw.ImageDraw, y: int, text: str, font, W: int, fill=TINTA) -> int:
    box = d.textbbox((0, 0), text, font=font)
    d.text(((W - (box[2] - box[0])) // 2 - box[0], y), text, font=font, fill=fill)
    return y + (box[3] - box[1])


def _envolver(d: ImageDraw.ImageDraw, texto: str, font, ancho: int) -> list[str]:
    lineas, linea = [], ""
    for w in texto.split():
        prueba = f"{linea} {w}".strip()
        if d.textlength(prueba, font=font) <= ancho:
            linea = prueba
        else:
            if linea:
                lineas.append(linea)
            linea = w
    return lineas + ([linea] if linea else [])


def cabecera(W: int = 1600) -> bytes:
    """Cabecera en una sola imagen ancha (logo + nombre): KOReader la achica al ancho de página
    en vez de agrandarla por DPI, así nunca tapa nada. PNG en grises: texto nítido."""
    f = ImageFont.truetype(str(FRAKTUR), 200)
    medir = ImageDraw.Draw(Image.new("L", (1, 1)))
    caja = medir.textbbox((0, 0), NOMBRE, font=f)
    tw, th = caja[2] - caja[0], caja[3] - caja[1]
    H = int(th * 1.9)
    lg = Image.open(io.BytesIO(logo(600))).convert("L")
    lg.thumbnail((W, H))
    gap = 40
    total = lg.width + gap + tw
    if total > W:  # achicar el texto si no entra
        f = ImageFont.truetype(str(FRAKTUR), int(200 * (W - lg.width - gap) / tw * 0.97))
        caja = medir.textbbox((0, 0), NOMBRE, font=f)
        tw, th = caja[2] - caja[0], caja[3] - caja[1]
        total = lg.width + gap + tw
    c = Image.new("L", (W, H), 255)
    x = (W - total) // 2
    c.paste(lg, (x, (H - lg.height) // 2))
    d = ImageDraw.Draw(c)
    d.text((x + lg.width + gap - caja[0], (H - th) // 2 - caja[1]), NOMBRE, font=f, fill=0)
    buf = io.BytesIO()
    c.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def tapa(fecha: str, numero: int, titular: str, adentro: list[tuple[str, str]] = (),
         W: int = 1236, H: int = 2472, pie: str = "") -> bytes:
    """La tapa, en la proporción del Reader C (824x1648, 1:2) y más grande, para que KOReader la achique
    y llene la pantalla. Cabecera, el carpincho en color, el titular y qué hay adentro."""
    c = Image.new("RGB", (W, H), PAPEL)
    d = ImageDraw.Draw(c)
    m = 70
    y = 80
    y = _centrado(d, y, NOMBRE, ImageFont.truetype(str(FRAKTUR), 168), W) + 50
    d.line((m, y, W - m, y), fill=TINTA, width=4)
    y += 18
    y = _centrado(d, y, f"{fecha}  ·  N.º {numero}", ImageFont.truetype(str(SERIF_I), 46), W) + 28
    d.line((m, y, W - m, y), fill=TINTA, width=3)
    d.line((m, y + 9, W - m, y + 9), fill=TINTA, width=3)
    y += 50

    f_tit = ImageFont.truetype(str(SERIF_B), 64)
    f_sec = ImageFont.truetype(str(SERIF_B), 34)
    f_item = ImageFont.truetype(str(SERIF_I), 38)
    tit = _envolver(d, titular, f_tit, W - 2 * m)[:3]
    items = [(sec.upper(), _envolver(d, t, f_item, W - 2 * m)[:2]) for sec, t in adentro[:4]]
    f_pie = ImageFont.truetype(str(SERIF_I), 34)
    pie_l = _envolver(d, f"“{pie}”", f_pie, W - 2 * m - 40)[:3] if pie else []
    alto_abajo = len(tit) * 82 + 60 + sum(48 + 50 * len(l) + 20 for _, l in items)
    alto_abajo += (60 + 46 * len(pie_l)) if pie_l else 0

    ilus = Image.open(ORIGINAL).convert("RGB")
    ilus.thumbnail((W - 2 * m, H - y - alto_abajo - 60))
    x = (W - ilus.width) // 2
    c.paste(ilus, (x, y))
    d.rectangle((x - 2, y - 2, x + ilus.width + 1, y + ilus.height + 1), outline=TINTA, width=3)
    y += ilus.height + 50
    for ln in tit:
        y = _centrado(d, y, ln, f_tit, W) + 22
    y += 20
    for sec, lineas in items:
        d.line((m, y, W - m, y), fill=TINTA, width=2)
        y += 14
        y = _centrado(d, y, sec, f_sec, W) + 16
        for ln in lineas:
            y = _centrado(d, y, ln, f_item, W) + 14
        y += 10
    if pie_l:  # un pensamiento de ducha al pie, como el chiste de la tapa
        d.line((m, y, W - m, y), fill=TINTA, width=4)
        d.line((m, y + 8, W - m, y + 8), fill=TINTA, width=2)
        y += 30
        for ln in pie_l:
            y = _centrado(d, y, ln, f_pie, W) + 12
    return _jpeg(c, 82)


def foto(url: str, width: int = 800) -> bytes | None:
    """Foto de una nota: achicada, en color (el Kaleido la muestra), liviana."""
    try:
        img = Image.open(io.BytesIO(sources.get(url, timeout=15)))
        img.load()
    except Exception:
        return None
    if img.width < 300 or img.height < 150:
        return None
    if img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
    img.thumbnail((width, int(width * 0.75)))
    return _jpeg(img, 72)
