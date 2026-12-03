"""carpincho edicion: junta, cura (LLM local con Ollama) y arma el EPUB del día."""
from __future__ import annotations

import argparse
import os
import re
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import date, timedelta
from zoneinfo import ZoneInfo
from pathlib import Path

import yaml

from . import acertijo, arte, curar, epub, estado, lectura, llm, mate, puntas, sources

RAIZ = Path(__file__).resolve().parent.parent
# La configuración: CARPINCHO_CONFIG si está (p. ej. para tener varios diarios); si no, la que escribe
# `carpincho iniciar` en ~/.config/carpincho-daily; si no hay, la del repo (config/).
_XDG = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "carpincho-daily"
CONFIG = Path(os.environ.get("CARPINCHO_CONFIG")
              or (_XDG if (_XDG / "sources.yaml").exists() else RAIZ / "config")).expanduser()


def log(msg: str) -> None:
    print(msg, file=sys.stderr)


def leer_feed(f: dict, n: int = 12) -> list[sources.Article]:
    try:
        return sources.feed(f["url"], f["fuente"], n=n, lang=f.get("lang", "en"))
    except Exception as ex:  # noqa: BLE001
        log(f"  ✗ {f['fuente']}: {ex}")
        return []


def texto_excluido(a: sources.Article, reglas: dict) -> str | None:
    muestra = " ".join(a.paragraphs[:3] + a.paragraphs[-3:]).lower()
    for nombre, patrones in reglas.items():
        if any(re.search(p, muestra) for p in patrones):
            return nombre
    return None


class Filtro:
    def __init__(self, intereses: dict, est: dict):
        self.reglas = intereses.get("excluir", {})
        self.reglas_texto = intereses.get("excluir_texto", {})
        self.estado = est
        self.usadas: set[str] = set()
        self.avisadas: set[str] = set()

    def _fuera(self, a: sources.Article, motivo: str) -> None:
        if a.url not in self.avisadas:
            self.avisadas.add(a.url)
            log(f"  – fuera ({motivo}): {a.title[:70]}")

    def disponibles(self, arts: list[sources.Article]) -> list[sources.Article]:
        """Lo que puede entrar antes de bajar nada: no usado hoy, no publicado antes, no excluido por título."""
        ok = []
        for a in arts:
            if a.url in self.usadas or estado.ya_salio(self.estado, a.url):
                continue
            motivo = sources.excluido(a, self.reglas)
            if motivo:
                self._fuera(a, motivo)
                continue
            ok.append(a)
        return ok

    def con_texto(self, arts: list[sources.Article], n: int, min_palabras: int = 250,
                  revisar=None, max_minutos: int = 0) -> list[sources.Article]:
        ok = []
        for a in self.disponibles(arts):
            if not sources.extract(a, min_palabras):
                log(f"  – fuera (sin texto, o menos de {min_palabras} palabras): {a.title[:60]}")
                continue
            if max_minutos and a.minutes > max_minutos:
                log(f"  – fuera (larga, {a.minutes} min): {a.title[:60]}")  # no se marca: otro día puede entrar
                continue
            motivo = texto_excluido(a, self.reglas_texto)
            if motivo:
                self._fuera(a, motivo)
                continue
            if revisar and not revisar(a):
                continue
            ok.append(a)
            self.usadas.add(a.url)
            if len(ok) == n:
                break
        return ok


def con_foto(a: sources.Article) -> None:
    if a.image_url:
        a.image = arte.foto(a.image_url)


def intercalar(listas: list[list]) -> list:
    """Una de cada fuente por turno, para que no gane siempre la primera."""
    out = []
    for i in range(max((len(x) for x in listas), default=0)):
        out += [x[i] for x in listas if i < len(x)]
    return out


class SinCurador:
    """Lo que pasa sin LLM: el orden de los feeds y los resúmenes de cada feed."""
    def ordenar(self, seccion, consigna, cands, hasta):
        return cands

    def revisar(self, a):
        return True

    def veredas(self, pares, hasta=2):
        return pares[:hasta]

    def mate(self, crudo, vistas):
        return mate.sin_llm(crudo, vistas)

    def puntas(self, ps, n=10):
        # Sin LLM no hay traducción: primero las alertas de Telegram, después Wikipedia, recortadas a una oración.
        alertas = [p for p in ps if p.get("hora")][:n * 2 // 3]
        elegidas = alertas + [p for p in ps if not p.get("hora")][:n - len(alertas)]
        return [{**p, "texto": puntas.primera_oracion(p["texto"])} for p in elegidas]

    def portada(self, notas):
        lead = next((a for _, a in notas if a.image), notas[0][1] if notas else None)
        return {"principal": lead, "titular": lead.title if lead else "Carpincho Daily",
                "resumen": "Edición armada sin LLM: la selección sigue el orden de los feeds y las bajadas son sus resúmenes."}


def res(fut, defecto, nombre: str = ""):
    """El resultado de una fuente; si se cayó, esa parte sale vacía y la edición sale igual."""
    if fut is None:
        return defecto
    try:
        return fut.result()
    except Exception as ex:  # noqa: BLE001
        log(f"  ✗ {nombre or getattr(fut, 'nombre', 'fuente')}: {type(ex).__name__}: {ex}")
        return defecto


class Seguro:
    """Envuelve al curador: si una llamada al LLM falla, esa parte sigue sin LLM y la edición sale igual."""
    def __init__(self, cur):
        self.cur, self.plan_b, self.caidas = cur, SinCurador(), 0

    def __getattr__(self, nombre):
        def f(*args, **kw):
            if self.caidas >= 2:  # Ollama caído: cada intento tarda minutos en fallar, mejor no insistir
                return getattr(self.plan_b, nombre)(*args, **kw)
            try:
                r = getattr(self.cur, nombre)(*args, **kw)
                self.caidas = 0
                return r
            except Exception as ex:  # noqa: BLE001 (una respuesta rara no tumba la edición)
                log(f"  ! LLM ({nombre}): {ex}")
                if isinstance(ex, (OSError, llm.SinLLM)):  # HTTP 5xx, túnel, timeout (no una respuesta rara)
                    self.caidas += 1
                    if self.caidas == 2:
                        log("  ! LLM: dos caídas seguidas, el resto de la edición sale sin LLM")
                return getattr(self.plan_b, nombre)(*args, **kw)
        return f


def armar(out: Path, cur, numero: int, aviso: str = "", hoy: date | None = None,
          marcar: bool = False) -> Path:
    src = yaml.safe_load((CONFIG / "sources.yaml").read_text())
    intereses = yaml.safe_load((CONFIG / "interests.yaml").read_text())
    filtro = Filtro(intereses, estado.cargar())
    gh = intereses.get("github") or {}
    arg = src.get("veredas") or src.get("argentina") or {}  # "argentina" es el nombre viejo
    lados = arg.get("lados") or arg.get("veredas") or {}
    tk = src.get("nicho") or src.get("tolkien") or {}       # "tolkien" es el nombre viejo
    nicho = tk.get("nombre", "Tolkien, por ahí")
    tl = src.get("taller") or {}
    diario = src.get("diario") or {}
    if diario.get("zona_horaria"):
        puntas.ART = ZoneInfo(diario["zona_horaria"])
    con_llm = not isinstance(cur.cur, SinCurador)

    with ThreadPoolExecutor(12) as pool:
        market = pool.submit(sources.market) if src.get("mercados") == "dolar_ar" else None
        taller = pool.submit(sources.taller, tl["gitlab"]) if tl.get("gitlab") else None
        proyectos = pool.submit(sources.proyectos, gh["grupos"], gh.get("dias", 21), gh.get("estrellas_min", 15),
                                gh.get("excluir_topics", []), 1 if con_llm else 0) if gh.get("grupos") else None
        releases = pool.submit(sources.releases, gh["corres"]) if gh.get("corres") else None
        gleanings = (pool.submit(sources.gleanings, tk["gleanings"], tk.get("entregas", 2),
                                 tk.get("gleanings_titulo", ""), tk.get("gleanings_marca", ""))
                     if tk.get("gleanings") else None)
        of = [pool.submit(leer_feed, f, 25) for f in lados.get("oficialista", [])]
        op = [pool.submit(leer_feed, f, 25) for f in lados.get("opositor", [])]
        crudo_mate = pool.submit(mate.juntar, hoy or date.today())
        cp = src.get("puntas", {})
        crudo_puntas = pool.submit(puntas.juntar, cp.get("telegram", []), cp.get("horas", 24),
                                   (hoy or date.today()) - timedelta(days=1) if cp.get("wikipedia") else None)
        secs = {s["slug"]: [pool.submit(leer_feed, f) for f in s["feeds"]] for s in src["secciones"]}

        # Las dos veredas: emparejar por palabras, el LLM confirma y nombra el tema, después texto completo.
        oficialistas = [a for f in of for a in f.result()]
        opositores = [a for f in op for a in f.result()]
        for a in oficialistas:
            a.lado = "oficialista"
        for a in opositores:
            a.lado = "opositor"
        candidatos = ([(a, b) for a, b, _ in sources.veredas(oficialistas, opositores, pares=6)]
                      if arg.get("temas", 1) else [])
        pares = []
        for a, b in cur.veredas(candidatos, hasta=4):
            ea, eb = pool.submit(sources.extract, a, 150), pool.submit(sources.extract, b, 150)
            if ea.result() and eb.result():
                pares.append((a, b))
            if len(pares) == arg.get("temas", 1):
                break
        for a in [x for p in pares for x in p]:
            cur.revisar(a)  # acá solo para la bajada: las dos veredas entran igual
        log(f"  ✓ dos veredas: {len(pares)} temas")

        ultimo = date.fromisoformat(filtro.estado.get("nicho") or filtro.estado.get("tolkien") or "2000-01-01")
        toca_nicho = ((hoy or date.today()) - ultimo).days >= tk.get("cada_dias", 7)
        secciones = []
        for s in src["secciones"]:
            cand = filtro.disponibles(intercalar([f.result() for f in secs[s["slug"]]]))
            arts = []
            if (s.get("nicho") or s.get("tolkien")) and tk and toca_nicho:
                # El nicho "por ahí": del resumen periódico o de estas mismas revistas si lo nombran.
                palabras = [w.lower() for w in tk.get("palabras", ["tolkien"])]
                propios = [a for a in cand if any(w in f"{a.title} {a.summary}".lower() for w in palabras)]
                tc = cur.ordenar(nicho, tk.get("consigna", ""),
                                 filtro.disponibles(propios + res(gleanings, []))[:20], 3)
                t = filtro.con_texto(tc, tk.get("max", 1), tk.get("min_palabras", 600), cur.revisar)
                for a in t:
                    a.volanta = nicho
                arts += t
                log(f"  {'✓' if t else '·'} {nicho}: {len(t)}")
            cand = cur.ordenar(s["nombre"], s.get("consigna", ""), [a for a in cand if a.url not in filtro.usadas][:24],
                               s["notas"] * 3)
            arts += filtro.con_texto(cand, s["notas"], s.get("min_palabras", 250), cur.revisar,
                                     s.get("max_minutos", 0))
            log(f"  {'✓' if arts else '✗'} {s['nombre']}: {len(arts)}")
            secciones.append(epub.Section(s["nombre"], s["slug"], arts))

        if gh.get("grupos"):
            cupo = sum(g["cupo"] for g in gh["grupos"].values())
            titulo_gh = gh.get("titulo", "GitHub")
            p = [a for a in cur.ordenar(titulo_gh, gh.get("consigna", ""), res(proyectos, []), cupo * 2)
                 if cur.revisar(a)][:cupo]
            log(f"  ✓ GitHub: {len(p)} proyectos")
            secciones.append(epub.Section(titulo_gh, "github", p))
        recortar(secciones, pares, src.get("presupuesto_minutos", 0))

        todas = [x for par in pares for x in par] + [a for s in secciones for a in s.articles]
        list(pool.map(con_foto, todas))
        log(f"  ✓ fotos: {sum(1 for a in todas if a.image)}/{len(todas)}")

        market, taller, releases = res(market, {}), res(taller, {}), res(releases, [])
        if taller:
            taller["titulo"] = tl.get("titulo") or tl["gitlab"].rsplit("/", 1)[-1]
        vistas = set(filtro.estado.get("publicadas", {}))
        las_puntas = cur.puntas([x for x in res(crudo_puntas, []) if x["url"] not in vistas],
                                src.get("puntas", {}).get("max", 10))
        log(f"  ✓ puntas: {len(las_puntas)}")
        el_mate = cur.mate(res(crudo_mate, {}), set(filtro.estado.get("publicadas", {})))
        try:
            el_mate["acertijo"] = acertijo.del_dia(hoy or date.today(), filtro.estado.get("publicadas", {}))
        except Exception as ex:  # noqa: BLE001
            log(f"  ✗ acertijo: {ex}")
        log(f"  ✓ mate: {len(el_mate.get('efemerides') or [])} efemérides, {len(el_mate.get('duchas') or [])} duchas")

    notas = [(a.volanta or s.name, a) for s in secciones for a in s.articles]
    tapa = cur.portada(notas) if notas else SinCurador().portada(notas)
    ed = epub.Edition(
        day=hoy or date.today(), number=numero, headline=tapa["titular"], resumen=tapa["resumen"],
        principal=tapa["principal"], sections=secciones, veredas=pares,
        releases=releases, market=market, taller=taller, aviso=aviso, mate=el_mate, puntas=las_puntas,
        title=diario.get("nombre", "Carpincho Daily"), lema=diario.get("lema", "Lectura larga para la mañana"),
        ciudad=diario.get("ciudad", ""), veredas_titulo=arg.get("titulo", "Argentina"),
        lados={**epub.LADOS, **(arg.get("rotulos") or {})},
    )
    path = epub.build(ed, out)
    if marcar:
        if numero:
            filtro.estado["numero"] = numero
        if any(a.volanta == nicho for s in secciones for a in s.articles):
            filtro.estado["nicho"] = (hoy or date.today()).isoformat()
        estado.marcar(filtro.estado, [a.url for a in todas] + [d["url"] for d in el_mate.get("duchas") or []]
                      + [x["url"] for x in las_puntas]
                      + [u for u in [(el_mate.get("acertijo") or {}).get("url")] if u], ed.day)
    return path


def recortar(secciones: list[epub.Section], pares: list, presupuesto: int) -> None:
    """Si la edición se pasa del tiempo de lectura, saca la última nota de la sección más cargada
    (nunca la única de una sección); si no alcanza, los proyectos de GitHub. Lo que sale no se marca."""
    if not presupuesto:
        return
    def total() -> int:
        return sum(a.minutes for s in secciones for a in s.articles) + sum(a.minutes for p in pares for a in p)
    while total() > presupuesto:
        cand = [s for s in secciones if len(s.articles) > 1] or [s for s in secciones if s.slug == "github" and s.articles]
        if not cand:
            break
        s = max(cand, key=lambda s: sum(a.minutes for a in s.articles))
        a = s.articles.pop()
        log(f"  · fuera por tiempo ({a.minutes} min): {a.title[:60]}")
    log(f"  ✓ lectura total: {total()} min (presupuesto {presupuesto})")


def publicar(path: Path, carpeta: Path, guardar: int) -> None:
    """Copia a la carpeta de Syncthing y deja solo las últimas `guardar` ediciones."""
    carpeta.mkdir(parents=True, exist_ok=True)
    shutil.copy2(path, carpeta / path.name)
    for viejo in sorted(carpeta.glob("carpincho-*.epub"))[:-guardar or None]:
        viejo.unlink()
        log(f"  · borrada {viejo.name}")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="carpincho")
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("edicion", help="armar la edición del día")
    m.add_argument("-o", "--out", type=Path, help="ruta del epub (por defecto out/carpincho-FECHA.epub)")
    m.add_argument("--sin-llm", action="store_true", help="no llamar a Ollama: orden de los feeds")
    m.add_argument("--prueba", metavar="AVISO", help="edición N.º 0 con este aviso en la portada; no numera")
    m.add_argument("--publicar", type=Path, help="copiar a esta carpeta (la de Syncthing)")
    m.add_argument("--guardar", type=int, default=7, help="ediciones que quedan en la carpeta (7)")
    m.add_argument("--marcar", action="store_true",
                   help="anotar notas y número (no se repiten); --publicar marca siempre")
    sub.add_parser("iniciar", help="interactive setup: writes your config step by step (GUIDE.md)")
    lec = sub.add_parser("lectura", help="qué notas terminaste, empezaste o salteaste (stats de KOReader)")
    lec.add_argument("--dias", type=int, default=30)
    args = ap.parse_args(argv)

    if args.cmd == "iniciar":
        from . import iniciar
        try:
            iniciar.main()
        except (KeyboardInterrupt, EOFError):
            print("\nSetup interrupted; nothing else was changed.")
        return
    if args.cmd == "lectura":
        for n in lectura.notas(date.today() - timedelta(days=args.dias)):
            print(f"{n['dia']} N.º{n['numero']:<3} {n['estado']:<10} {n['cobertura']:>4.0%} {n['segundos'] // 60:>3} min"
                  f"  {n['fuente'][:22]:<22} {n['titulo'][:60]}")
        print("\n" + (lectura.historial(args.dias) or "(todavía pocos datos para el LLM)"))
        return

    hoy = date.today()
    est = estado.cargar()
    numero = 0 if args.prueba else est.get("numero", 0) + 1
    nombre = f"carpincho-{hoy}" + ("-prueba" if args.prueba else "") + ".epub"
    out = args.out or RAIZ / "out" / nombre
    perfil = yaml.safe_load((CONFIG / "interests.yaml").read_text()).get("perfil", "")
    llm.configurar((yaml.safe_load((CONFIG / "sources.yaml").read_text()) or {}).get("llm") or {})
    with ExitStack() as st:
        cur = SinCurador()
        if not args.sin_llm:
            try:
                hist = lectura.historial()
                cfg = yaml.safe_load((CONFIG / "sources.yaml").read_text()) or {}
                cur = curar.Curador(st.enter_context(llm.ollama()), perfil, hist,
                                    (cfg.get("diario") or {}).get("nombre", "Carpincho Daily"),
                                    (cfg.get("diario") or {}).get("pais", "Argentina"))
                log(f"  ✓ LLM: {llm.MODELO}" + (f" · historial de lectura: {hist.count(chr(10)) + 1} líneas" if hist else ""))
            except llm.SinLLM as ex:
                log(f"  ! sin LLM, sigo con el orden de los feeds: {ex}")
        # Lo que llega al lector se marca siempre, aunque sea una prueba: si lo leyó, no tiene que volver.
        path = armar(out, Seguro(cur), numero, args.prueba or "", hoy, args.marcar or bool(args.publicar))
    if args.publicar:
        publicar(path, args.publicar, args.guardar)
    print(path)


if __name__ == "__main__":
    main()
