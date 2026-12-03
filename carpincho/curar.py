"""La curaduría con el LLM: ordenar candidatas, revisar cada nota ya leída (y escribirle la bajada),
confirmar las dos veredas, escribir la portada, elegir el mate y las puntas.

Reglas para el modelo: nunca escribe URLs, nunca inventa cifras; elige por índice. Si algo falla,
quien llama sigue con el orden de los feeds (la edición sale igual).
"""
from __future__ import annotations

import sys

from . import llm, puntas
from .mate import MUSICA_CIENCIA
from .sources import Article

REGLAS = (
    "Escribís en castellano rioplatense sobrio, de diario (sin voseo forzado, sin exclamaciones, sin emojis). "
    "Nunca escribas URLs. No inventes cifras, nombres ni hechos: si das un número, tiene que estar textual "
    "en el material. Respondé solo con el JSON pedido."
)


def log(msg: str) -> None:
    print(msg, file=sys.stderr)


def _resumen(a: Article) -> str:
    r = a.summary or " ".join(a.paragraphs[:2])
    return ((a.datos + " · ") if a.datos else "") + r[:280]


class Curador:
    def __init__(self, base: str, perfil: str, historial: str = "", nombre: str = "Carpincho Daily",
                 pais: str = "Argentina"):
        self.base, self.pais = base, pais
        leido = (f"\n\nLo que hizo con las ediciones de las últimas semanas (estadísticas del e-reader; "
                 f"pesa más que el perfil cuando se contradicen):\n{historial}") if historial else ""
        self.sistema = (f"Sos el editor de {nombre}, un diario personal para un solo lector.\n\n"
                        f"El lector:\n{perfil}{leido}\n\n{REGLAS}")

    def _chat(self, usuario: str, esquema: dict, temp: float = 0.3) -> dict:
        return llm.chat(self.base, self.sistema, usuario, esquema, temp)

    # --- 1. Ordenar candidatas por título y resumen (barato: todavía no se bajó nada) ---
    def ordenar(self, seccion: str, consigna: str, cands: list[Article], hasta: int) -> list[Article]:
        if not cands:
            return []
        lista = "\n".join(f"[{i}] {a.source} — {a.title}\n    {_resumen(a)}" for i, a in enumerate(cands))
        r = self._chat(
            f"Sección «{seccion}». {consigna}\n\nCandidatas:\n{lista}\n\n"
            f"Devolvé en 'elegidas' hasta {hasta} índices, de la que más le serviría al lector a la que menos. "
            "Dejá afuera lo que no le interesa o lo que odia, aunque sobren lugares.",
            {"type": "object", "properties": {"elegidas": {"type": "array", "items": {"type": "integer"}}},
             "required": ["elegidas"]})
        vistos, out = set(), []
        for i in r.get("elegidas", []):
            if isinstance(i, int) and 0 <= i < len(cands) and i not in vistos:
                vistos.add(i)
                out.append(cands[i])
        return out

    # --- 2. Revisar una nota ya leída: ¿sirve?, ¿dónde empieza de verdad?, bajada ---
    def revisar(self, a: Article) -> bool:
        primeros = "\n".join(f"<{i}> {p[:500]}" for i, p in enumerate(a.paragraphs[:6]))
        resto = " ".join(a.paragraphs[6:14])[:1800]
        r = self._chat(
            f"Nota: «{a.title}» ({a.source}, {a.minutes} min).\n\nPrimeros párrafos, numerados:\n{primeros}\n\n"
            f"Sigue:\n{resto}\n\n"
            "1) 'sirve': false si leída por dentro es algo que el lector odia (psicologización en bolsa, "
            "patrocinado, lista, autoayuda, puro anuncio, un README vacío) o si el texto está roto; true si no.\n"
            "2) 'arranca': índice del primer párrafo que ya es la nota (saltear biografía del autor, "
            "créditos, avisos, epígrafes sueltos); casi siempre 0.\n"
            "3) 'bajada': dos o tres oraciones (máximo 50 palabras) que digan de qué trata y por qué vale "
            "la pena leerla. Sin repetir el título, sin 'en esta nota'.",
            {"type": "object", "properties": {
                "sirve": {"type": "boolean"}, "motivo": {"type": "string"},
                "arranca": {"type": "integer"}, "bajada": {"type": "string"}},
             "required": ["sirve", "arranca", "bajada"]})
        if not r.get("sirve", True):
            log(f"  – fuera (LLM: {r.get('motivo', '')[:60]}): {a.title[:60]}")
            return False
        k = r.get("arranca", 0)
        if isinstance(k, int) and 0 < k < min(5, len(a.paragraphs) - 3):
            a.paragraphs = a.paragraphs[k:]
        while len(a.paragraphs) > 4 and len(a.paragraphs[0].split()) < 4 and a.paragraphs[0][-1:] not in ".:!?\"”":
            a.paragraphs = a.paragraphs[1:]  # títulos sueltos al principio ("Introduction")
        b = (r.get("bajada") or "").strip()
        if b and "http" not in b:
            a.bajada = b
        return True

    # --- 3. Las dos veredas: confirmar que cada par habla de lo mismo y ponerle nombre al tema ---
    def veredas(self, pares: list[tuple[Article, Article]], hasta: int = 2) -> list[tuple[Article, Article]]:
        if not pares:
            return []
        lista = "\n".join(f"[{i}] A ({a.source}): {a.title}\n    B ({b.source}): {b.title}"
                          for i, (a, b) in enumerate(pares))
        r = self._chat(
            f"Pares de notas de {self.pais}, A cerca del gobierno y B desde la oposición:\n{lista}\n\n"
            f"Devolvé hasta {hasta} pares que traten de verdad el mismo tema político o económico, el más "
            "relevante primero, con un 'tema' de dos a cinco palabras (ej.: «Reforma laboral», «Presupuesto 2027»).",
            {"type": "object", "properties": {"pares": {"type": "array", "items": {
                "type": "object", "properties": {"i": {"type": "integer"}, "tema": {"type": "string"}},
                "required": ["i", "tema"]}}}, "required": ["pares"]})
        out = []
        for p in r.get("pares", [])[:hasta]:
            i = p.get("i")
            if isinstance(i, int) and 0 <= i < len(pares) and pares[i] not in out:
                a, b = pares[i]
                tema = (p.get("tema") or "").strip()[:40]
                if tema:
                    a.volanta = b.volanta = tema
                out.append(pares[i])
        return out

    # --- 5. Portada: la principal, el titular y el día en dos líneas ---
    def portada(self, notas: list[tuple[str, Article]]) -> dict:
        lista = "\n".join(f"[{i}] {sec} · {a.source} · {a.minutes} min{' · con foto' if a.image else ''} — {a.title}\n    {a.bajada or a.summary[:200]}"
                          for i, (sec, a) in enumerate(notas))
        r = self._chat(
            f"Las notas de la edición de hoy:\n{lista}\n\n"
            "1) 'principal': índice de la nota para abrir la portada: la mejor lectura larga del día (ocho minutos o "
            f"más), de tecnología o para pensar, no política de {self.pais}; mejor si tiene foto.\n"
            "2) 'titular': el titular de portada para esa nota, en castellano, de seis a doce palabras, "
            "fiel a la nota.\n"
            "3) 'resumen': dos oraciones (máximo 60 palabras) que cuenten qué trae la edición, nombrando "
            "dos o tres notas por su tema, no por su fuente.",
            {"type": "object", "properties": {
                "principal": {"type": "integer"}, "titular": {"type": "string"}, "resumen": {"type": "string"}},
             "required": ["principal", "titular", "resumen"]}, temp=0.5)
        i = r.get("principal")
        if not (isinstance(i, int) and 0 <= i < len(notas)):
            i = next((k for k, (_, a) in enumerate(notas) if a.image), 0)
        return {"principal": notas[i][1], "titular": (r.get("titular") or notas[i][1].title).strip(),
                "resumen": (r.get("resumen") or "").strip()}

    # --- 6. La página del mate: efemérides de música y ciencia, pensamientos de ducha ---
    def mate(self, crudo: dict, vistas: set[str]) -> dict:
        todas = crudo.get("efemerides") or []
        efes = [e for e in todas if MUSICA_CIENCIA.search(e["texto"] + " " + e["pista"])] or todas
        # Primero los hechos, después nacimientos y muertes; 90 renglones entran sobrado.
        efes = efes[:60]
        lista_e = "\n".join(f"[{i}] {e['anio']}: {e['texto'][:110]}" for i, e in enumerate(efes))
        ds = [d for d in crudo.get("duchas") or [] if d["url"] not in vistas]
        lista_d = "\n".join(f"[{i}] {d['texto']}" for i, d in enumerate(ds))
        r = self._chat(
            f"Efemérides de hoy:\n{lista_e}\n\nPensamientos de ducha (de una comunidad en inglés):\n{lista_d}\n\n"
            "1) 'efemerides': UN solo índice: la efeméride de música, ciencia o tecnología más interesante "
            "para contar a la mañana (mejor un hito o una figura grande que una curiosidad menor).\n"
            "2) 'duchas': los índices de TODOS los pensamientos de ducha que sirven: graciosos, absurdos o "
            "pensativos. Dejá afuera solo política, quejas, odio y chistes que necesiten contexto.",
            {"type": "object", "properties": {
                "efemerides": {"type": "array", "items": {"type": "integer"}},
                "duchas": {"type": "array", "items": {"type": "integer"}}},
             "required": ["efemerides", "duchas"]}, temp=0.5)
        ie = [i for i in dict.fromkeys(r.get("efemerides", [])) if isinstance(i, int) and 0 <= i < len(efes)]
        idd = [i for i in dict.fromkeys(r.get("duchas", [])) if isinstance(i, int) and 0 <= i < len(ds)]
        if (efes and not ie) or (ds and not idd):
            raise ValueError("el LLM no eligió nada para el mate")
        return {**crudo, "efemerides": [efes[ie[0]]] if ie else [],
                "duchas": sorted((ds[i] for i in idd), key=lambda d: -d["votos"])[:3]}  # el humor lo votan ellos

    # --- 7. Puntas: titulares secos del día, en castellano, sin repetir ---
    def puntas(self, ps: list[dict], n: int = 10) -> list[dict]:
        if not ps:
            return []
        lista = "\n".join(f"[{i}] {p['hora'] or 'ayer'} · {p['fuente']}{' · ' + p['tema'] if p.get('tema') else ''}: "
                          f"{p['texto'][:260]}" for i, p in enumerate(ps))
        r = self._chat(
            f"Alertas y hechos del último día (cables de Telegram y el resumen de Wikipedia):\n{lista}\n\n"
            f"Elegí hasta {n}: los titulares de lo que está pasando en el mundo y en la economía de {self.pais} "
            "(conflictos, geopolítica, desastres, mercados, decisiones de gobierno). El lector desconfía de los "
            "diarios porque toman partido: quiere el hecho seco y, si le interesa, investiga por su cuenta. "
            "Cada una, un tema distinto; si varias hablan de lo mismo, la más completa. Fuera publicidad, "
            "espectáculos, deportes y curiosidades.\n"
            "Para cada una, 'texto': el hecho en una sola oración de hasta 30 palabras. Si el original está en "
            "inglés, traducilo fiel, sin adjetivos ni nada que no diga; cifras, nombres y lugares tal cual. Si ya "
            "está en castellano, no lo reescribas: recortalo usando sus mismas palabras.",
            {"type": "object", "properties": {"elegidas": {"type": "array", "items": {
                "type": "object", "properties": {"i": {"type": "integer"}, "texto": {"type": "string"}},
                "required": ["i", "texto"]}}}, "required": ["elegidas"]})
        out, vistos = [], set()
        for e in r.get("elegidas", []):
            i = e.get("i")
            if isinstance(i, int) and 0 <= i < len(ps) and i not in vistos:
                vistos.add(i)
                p, texto = ps[i], (e.get("texto") or "").strip()
                if not texto or "http" in texto or (p.get("lang") == "es" and not puntas.fiel(texto, p["texto"])):
                    texto = puntas.primera_oracion(p["texto"])
                out.append({**p, "texto": texto})
        if not out:
            raise ValueError("el LLM no eligió puntas")
        return puntas.orden(out[:n])
