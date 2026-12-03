"""carpincho iniciar: an interactive setup, following GUIDE.md one question at a time.

Writes sources.yaml and interests.yaml to ~/.config/carpincho-daily/ (outside the repo, so `git pull` stays
clean), checks feeds, Ollama and Telegram channels as you go, and can install the daily systemd timer and
build a first test edition. Run it again any time: it backs up the previous config first.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from zoneinfo import available_timezones  # noqa: I001

import feedparser
import yaml

from . import sources
from .estado import CASA

RAIZ = Path(__file__).resolve().parent.parent
DESTINO = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "carpincho-daily"

B, D, V, R, X = "\033[1m", "\033[2m", "\033[32m", "\033[31m", "\033[0m"
if not sys.stdout.isatty():
    B = D = V = R = X = ""

# Ready-made sections. Every feed here was checked to publish full-length articles.
PRESETS = {
    "pensar": {
        "nombre": "Para pensar", "slug": "pensar", "notas": 1, "max_minutos": 15, "min_palabras": 400,
        "consigna": "Essays that make you think: ideas, history, philosophy, science, literature. Depth over news.",
        "feeds": [
            {"url": "https://www.noemamag.com/feed/", "fuente": "Noema", "lang": "en"},
            {"url": "https://aeon.co/feed.rss", "fuente": "Aeon", "lang": "en"},
            {"url": "https://www.themarginalian.org/feed/", "fuente": "The Marginalian", "lang": "en"},
            {"url": "https://asteriskmag.com/feed", "fuente": "Asterisk", "lang": "en"},
            {"url": "https://daily.jstor.org/feed/", "fuente": "JSTOR Daily", "lang": "en"},
            {"url": "https://publicdomainreview.org/rss.xml", "fuente": "The Public Domain Review", "lang": "en"},
        ]},
    "ensayo_es": {
        "nombre": "Ensayo", "slug": "ensayo", "notas": 1, "max_minutos": 15, "min_palabras": 400,
        "consigna": "Ensayo y crónica en castellano: ideas, cultura, literatura, sociedad contada con profundidad.",
        "feeds": [
            {"url": "https://letraslibres.com/feed/", "fuente": "Letras Libres", "lang": "es"},
            {"url": "https://www.jotdown.es/feed/", "fuente": "Jot Down", "lang": "es"},
            {"url": "https://www.revistaanfibia.com/feed/", "fuente": "Revista Anfibia", "lang": "es"},
        ]},
    "tecnologia": {
        "nombre": "Tecnología", "slug": "tecnologia", "notas": 2, "max_minutos": 10,
        "consigna": "Technology with substance: hardware, software, systems, the industry with numbers. "
                    "No product launches, consumer reviews or newsletters.",
        "feeds": [
            {"url": "https://spectrum.ieee.org/feeds/feed.rss", "fuente": "IEEE Spectrum", "lang": "en"},
            {"url": "https://feeds.arstechnica.com/arstechnica/index", "fuente": "Ars Technica", "lang": "en"},
            {"url": "https://restofworld.org/feed/latest", "fuente": "Rest of World", "lang": "en"},
            {"url": "https://hackaday.com/blog/feed/", "fuente": "Hackaday", "lang": "en"},
        ]},
    "ciencia": {
        "nombre": "Ciencia", "slug": "ciencia", "notas": 1, "max_minutos": 12,
        "consigna": "Science explained with care: research, discoveries and how we know what we know. No hype.",
        "feeds": [
            {"url": "https://www.quantamagazine.org/feed/", "fuente": "Quanta Magazine", "lang": "en"},
            {"url": "https://nautil.us/feed/", "fuente": "Nautilus", "lang": "en"},
            {"url": "https://knowablemagazine.org/rss", "fuente": "Knowable Magazine", "lang": "en"},
            {"url": "https://undark.org/feed/", "fuente": "Undark", "lang": "en"},
            {"url": "https://hakaimagazine.com/feed/", "fuente": "Hakai Magazine", "lang": "en"},
        ]},
    "curiosidades": {
        "nombre": "Curiosidades", "slug": "curiosidades", "notas": 1, "max_minutos": 8,
        "consigna": "Odd places, forgotten history, strange objects: something to tell someone at lunch.",
        "feeds": [
            {"url": "https://www.atlasobscura.com/feeds/latest", "fuente": "Atlas Obscura", "lang": "en"},
            {"url": "https://publicdomainreview.org/rss.xml", "fuente": "The Public Domain Review", "lang": "en"},
        ]},
}

VEREDAS_AR = {
    "oficialista": [
        {"url": "https://www.infobae.com/arc/outboundfeeds/rss/category/politica/", "fuente": "Infobae", "lang": "es"},
        {"url": "https://www.lanacion.com.ar/arc/outboundfeeds/rss/category/politica/", "fuente": "La Nación", "lang": "es"},
    ],
    "opositor": [
        {"url": "https://www.pagina12.com.ar/arc/outboundfeeds/rss/", "fuente": "Página/12", "lang": "es"},
        {"url": "https://www.eldiarioar.com/rss/", "fuente": "elDiarioAR", "lang": "es"},
    ],
}

GITHUB_GRUPOS = {
    "self-hosted": {"temas": ["selfhosted", "self-hosted", "homelab"], "cupo": 2},
    "tui": {"temas": ["tui", "ratatui", "terminal-ui"], "cupo": 1},
    "hardware": {"temas": ["raspberry-pi", "esp32", "e-paper", "cyberdeck"], "cupo": 1},
    "gamedev": {"temas": ["gamedev", "godot", "pico-8"], "cupo": 1},
    "data": {"temas": ["data-visualization", "sqlite", "duckdb"], "cupo": 1},
}


# --- asking --------------------------------------------------------------------------------------------
def titulo(n: int, texto: str) -> None:
    print(f"\n{B}[{n}/10] {texto}{X}")


def nota(texto: str) -> None:
    print(f"{D}{texto}{X}")


def ok(texto: str) -> None:
    print(f"  {V}✓{X} {texto}")


def mal(texto: str) -> None:
    print(f"  {R}✗{X} {texto}")


def pedir(pregunta: str, defecto: str = "") -> str:
    r = input(f"{pregunta}" + (f" [{defecto}]" if defecto else "") + ": ").strip()
    return r or defecto


def si(pregunta: str, defecto: bool = True) -> bool:
    while True:
        r = input(f"{pregunta} [{'Y/n' if defecto else 'y/N'}]: ").strip().lower()
        if not r:
            return defecto
        if r[0] in "ys":
            return True
        if r[0] == "n":
            return False


def numero(pregunta: str, defecto: int, minimo: int = 0, maximo: int = 999) -> int:
    while True:
        r = pedir(pregunta, str(defecto))
        if r.isdigit() and minimo <= int(r) <= maximo:
            return int(r)
        mal(f"a number from {minimo} to {maximo}, please")


def varias(pregunta: str) -> list[str]:
    """Several lines, ending with an empty one."""
    print(f"{pregunta} {D}(one per line, empty line to finish){X}")
    out = []
    while True:
        r = input("  > ").strip()
        if not r:
            return out
        out.append(r)


# --- checking ------------------------------------------------------------------------------------------
def probar_feed(url: str) -> tuple[int, str]:
    try:
        f = feedparser.parse(sources.get(url, timeout=15))
        return len(f.entries), (f.feed.get("title") or "").strip()
    except Exception as ex:  # noqa: BLE001
        return -1, str(ex)[:80]


def probar_telegram(canal: str) -> bool:
    try:
        return "tgme_widget_message_text" in sources.get(f"https://t.me/s/{canal}", timeout=15).decode(errors="replace")
    except Exception:  # noqa: BLE001
        return False


def ollama_modelos(url: str) -> list[str] | None:
    try:
        with urllib.request.urlopen(url.rstrip("/") + "/api/tags", timeout=4) as r:
            return [m["name"] for m in json.load(r).get("models", [])]
    except Exception:  # noqa: BLE001
        return None


def zona_local() -> str:
    try:
        z = subprocess.run(["timedatectl", "show", "-p", "Timezone", "--value"],
                           capture_output=True, text=True, timeout=5).stdout.strip()
        if z:
            return z
    except Exception:  # noqa: BLE001
        pass
    try:
        return os.readlink("/etc/localtime").split("zoneinfo/", 1)[1]
    except Exception:  # noqa: BLE001
        return "UTC"


def feeds_propios() -> list[dict]:
    out = []
    for url in varias("Feed URLs (RSS/Atom). Tip: try /feed, /rss or /feed.xml on the site"):
        if not url.startswith("http"):
            url = "https://" + url
        n, nombre = probar_feed(url)
        if n <= 0:
            mal(f"{url}: {'no articles found' if n == 0 else nombre}")
            if not si("  Keep it anyway?", False):
                continue
        else:
            ok(f"{nombre or url}: {n} articles")
        fuente = pedir("  Name to show in the paper", nombre or url.split("/")[2])
        lang = pedir("  Language of its articles (en, es, …)", "en")
        out.append({"url": url, "fuente": fuente, "lang": lang})
    return out


# --- the steps -----------------------------------------------------------------------------------------
def main() -> None:
    print(f"""{B}Carpincho Daily · setup{X}
Ten short questions, the same ones as GUIDE.md. Enter accepts the [default].
Your config goes to {DESTINO}; run `uv run carpincho iniciar` again any time.""")
    src: dict = {}
    intereses: dict = {}

    titulo(1, "The paper")
    nota("The paper itself comes out in Spanish (page titles, standfirsts, translations). Sources can be in any language.")
    zona = pedir("Timezone (for headline times)", zona_local())
    while zona not in available_timezones():
        mal("not a tz database name, e.g. Europe/Madrid, America/Mexico_City")
        zona = pedir("Timezone", "UTC")
    pais = pedir("Your country (whose politics and economy matter to you)", "Argentina" if "Argentina" in zona else "")
    src["diario"] = {
        "nombre": pedir("Name of your paper", "Carpincho Daily"),
        "lema": pedir("Tagline under the masthead", "Lectura larga para la mañana"),
        "pais": pais,
        "ciudad": pedir("Your city", zona.rsplit("/", 1)[-1].replace("_", " ")),
        "zona_horaria": zona,
    }

    titulo(2, "How long do you read it?")
    nota("Pick the minutes you really have. Longer articles wait for another day instead of getting lost.")
    minutos = numero("Minutes per edition", 30, 5, 240)
    src["presupuesto_minutos"] = minutos
    nota(f"→ about {max(1, minutos // 9)} articles plus the light pages.")

    titulo(3, "The LLM (picks, trims and translates)")
    llm: dict = {}
    modelos = ollama_modelos("http://127.0.0.1:11434")
    if modelos is not None:
        ok(f"Ollama on this machine, models: {', '.join(modelos) or 'none yet'}")
        llm["url"] = "http://127.0.0.1:11434"
    else:
        nota("No Ollama on this machine (http://127.0.0.1:11434).")
        donde = pedir("Ollama elsewhere? an URL (http://host:11434), an ssh host (Ollama local there), or empty for none")
        if donde.startswith("http"):
            llm["url"] = donde
            modelos = ollama_modelos(donde)
            (ok(f"reachable, models: {', '.join(modelos) or 'none'}") if modelos is not None
             else mal("not reachable right now; it is saved anyway"))
        elif donde:
            llm["ssh"] = donde
            nota(f"An ssh tunnel to {donde} is opened for each run (needs key-based ssh).")
        else:
            nota("Fine: the paper comes out in feed order with the feeds' own summaries. Install Ollama later "
                 "(https://ollama.com) and run this again.")
    if llm:
        sugerido = next((m for m in (modelos or []) if re.match(r"(qwen3|gemma3|llama3\.[12]|mistral)", m)),
                        (modelos or ["qwen3:8b"])[0])
        llm["modelo"] = pedir("Model (any Ollama model with JSON output; 7–14B is plenty)", sugerido)
        if modelos is not None and llm["modelo"] not in modelos and shutil.which("ollama") \
                and si(f"  {llm['modelo']} isn't pulled yet. Pull it now?"):
            subprocess.run(["ollama", "pull", llm["modelo"]])
        src["llm"] = llm

    titulo(4, "Who are you as a reader?")
    nota("The LLM gets this with every request: it's the most important answer. A few honest sentences each.")
    quien = pedir("Who are you, when and where do you read? (e.g. 'Developer, reads on an e-reader with breakfast')")
    quiere = pedir("What do you want more of? Be concrete ('history of computing' beats 'technology')")
    dosis = pedir("Something you love but only in small doses? (empty if none)")
    odia = pedir("What makes you close an article in the first paragraph? (listicles, self-help, hot takes…)",
                 "listicles, sponsored content, self-help, clickbait, product announcements")
    noticias = pedir("News: facts or analysis? any kind of source you distrust?", "the dry facts; I dig on my own")
    perfil = "\n".join(x for x in [
        quien and f"{quien.rstrip('.')}.", quiere and f"Wants more of: {quiere}.",
        dosis and f"Loves, but only now and then: {dosis}.",
        odia and f"Can't stand: {odia}.", noticias and f"News: {noticias}."] if x)
    intereses["perfil"] = perfil + "\n"
    intereses["excluir"] = {"resumenes": ["^the download:", "^(weekly|daily) (digest|roundup)"]}
    intereses["excluir_texto"] = {"patrocinado": ["produced by insights", "(sponsored|patrocinado) (content|contenido)",
                                                  "in (association|partnership) with", "this content was produced"]}
    nota("Exclusion rules start almost empty on purpose: add them when something gets through twice (GUIDE.md, part 2).")

    titulo(5, "Sections")
    nota(f"Group your ~{max(1, minutos // 9)} articles by mood. Ready-made sections (feeds already checked):")
    for k, p in PRESETS.items():
        print(f"  {B}{k:<13}{X} {p['nombre']}: {', '.join(f['fuente'] for f in p['feeds'])}")
    elegidas = pedir("Which ones? (names separated by spaces, empty for none)", "pensar tecnologia")
    secciones = [dict(PRESETS[k]) for k in elegidas.split() if k in PRESETS]
    while si("Add a section of your own?", not secciones):
        nombre = pedir("  Section title (as printed in the paper)")
        if not nombre:
            continue
        s = {"nombre": nombre, "slug": re.sub(r"[^a-z0-9]+", "-", nombre.lower()).strip("-") or "seccion",
             "consigna": pedir("  Brief for the LLM: what you want here and what not"),
             "notas": numero("  Articles per edition", 1, 1, 10),
             "max_minutos": numero("  Longest article you'd accept here, in minutes (0 = no limit)", 12, 0, 120),
             "feeds": feeds_propios()}
        if s["feeds"]:
            secciones.append(s)
    total = sum(s["notas"] for s in secciones)
    if total * 9 > minutos * 1.5:
        nota(f"{total} articles is a lot for {minutos} minutes: the budget will drop the extra ones each day.")
    if not secciones:
        mal("no sections: the paper will only have the light page and the headlines")

    titulo(6, "Headlines (\"puntas\")")
    nota("One-line facts of what is happening, with no newspaper in between: wire-style public Telegram channels\n"
         "(read through t.me/s/<channel>, no account) and yesterday's Wikipedia Current events.")
    if si("Include the headlines?"):
        canales = []
        if si("  Insider Paper (English wire channel)?"):
            canales.append({"canal": "insiderpaper", "nombre": "Insider Paper", "lang": "en"})
        for c in varias("  More public channels, by username (the part after t.me/)"):
            c = c.removeprefix("https://").removeprefix("t.me/").removeprefix("@").strip("/")
            if probar_telegram(c):
                ok(c)
                canales.append({"canal": c, "nombre": pedir("    Name to show", c),
                                "lang": pedir("    Language", "en")})
            else:
                mal(f"{c}: no public web preview (private channel, or the name is wrong)")
        src["puntas"] = {"horas": 24, "max": numero("  How many per edition", 8, 1, 20),
                         "wikipedia": si("  Add yesterday's Wikipedia Current events?"), "telegram": canales}

    titulo(7, "Both sides of the street")
    nota("One political story told by an outlet close to the government and one from the opposition, side by side.")
    if si("Include it?", pais == "Argentina"):
        if pais == "Argentina" and si("  Use the Argentine outlets (Infobae, La Nación / Página/12, elDiarioAR)?"):
            lados = VEREDAS_AR
        else:
            nota("  Two or three outlets per side, with their politics feeds if they have one.")
            print("  Close to the government:")
            of = feeds_propios()
            print("  From the opposition:")
            op = feeds_propios()
            lados = {"oficialista": of, "opositor": op}
        if lados["oficialista"] and lados["opositor"]:
            src["veredas"] = {"titulo": pais or "Política", "temas": 1, "lados": lados}
    if pais == "Argentina" and si("Dollar rates and country risk on the front page?"):
        src["mercados"] = "dolar_ar"

    titulo(8, "A niche")
    nota("Something you love but would tire of daily. At most one article every few days, opening a section.")
    if secciones and si("Set one up?", bool(dosis)):
        nombre = pedir("  Its name in the paper (e.g. 'Tolkien, por ahí')", f"{dosis}, por ahí" if dosis else "")
        palabras = [w.strip().lower() for w in pedir("  Words that identify it, comma-separated", dosis).split(",") if w.strip()]
        print("  Which section does it open?")
        for i, s in enumerate(secciones, 1):
            print(f"    {i}. {s['nombre']}")
        k = numero("  Number", 1, 1, len(secciones))
        secciones[k - 1]["nicho"] = True
        src["nicho"] = {"nombre": nombre, "palabras": palabras, "cada_dias": numero("  At most once every N days", 7, 1, 60),
                        "max": 1, "min_palabras": 600,
                        "consigna": pedir("  Brief for the LLM", "Only if it has real substance.")}
    src["secciones"] = secciones

    titulo(9, "GitHub")
    nota("New repositories by topic (their README as the article) and the week's releases of software you run.")
    if si("Include a GitHub section?", False):
        if not shutil.which("gh"):
            mal("needs the GitHub CLI: https://cli.github.com, then `gh auth login`. Saved anyway.")
        elif subprocess.run(["gh", "auth", "status"], capture_output=True).returncode != 0 and si("  Log in to gh now?"):
            subprocess.run(["gh", "auth", "login"])
        for k, g in GITHUB_GRUPOS.items():
            print(f"  {B}{k:<12}{X} {', '.join(g['temas'])}")
        grupos = {k: GITHUB_GRUPOS[k] for k in pedir("  Which groups?", "self-hosted tui").split() if k in GITHUB_GRUPOS}
        for t in varias("  Your own groups, as 'name: topic1 topic2'"):
            if ":" in t:
                n, temas = t.split(":", 1)
                grupos[n.strip()] = {"temas": temas.split(), "cupo": 1}
        corres = [r for r in varias("  Repos whose releases you want (owner/name)") if "/" in r]
        intereses["github"] = {"titulo": "GitHub", "consigna": pedir(
            "  Brief for the LLM", "Projects to run or build. No AI agent tooling, empty repos or awesome-lists."),
            "grupos": grupos, "dias": 21, "estrellas_min": 15,
            "excluir_topics": ["ai-agents", "mcp-server", "llm-agent"], "corres": corres}

    guardar(src, intereses)

    titulo(10, "Every morning")
    salida = Path(pedir("Folder for the editions (the one your e-reader syncs)", str(CASA / "ediciones"))).expanduser()
    salida.mkdir(parents=True, exist_ok=True)
    if shutil.which("systemctl") and si("Build it automatically every morning (systemd user timer)?"):
        hora = pedir("At what time? (HH:MM, this machine's clock; an edition takes 5–15 min)", "06:30")
        while not re.fullmatch(r"([01]?\d|2[0-3]):[0-5]\d", hora):
            hora = pedir("HH:MM, please", "06:30")
        programar(salida, hora)
    print(f"""
{B}Getting it to the e-reader{X} (GUIDE.md, question 10):
  1. Syncthing: share {salida} send-only with the reader; accept it there receive-only, somewhere KOReader shows.
  2. Optional, so it learns what you read: share KOReader's settings/ folder from the reader send-only, and accept
     it here receive-only as {CASA / 'koreader'}.
  3. Android readers: set Syncthing to unrestricted battery use, or it sleeps through the morning.""")
    if not shutil.which("syncthing"):
        nota("  Syncthing isn't installed here: https://syncthing.net/downloads/")

    if si("\nBuild a test edition now?"):
        from . import cli
        cli.CONFIG = DESTINO  # cli picked its config folder at import time, before this one existed
        args = ["edicion", "--prueba", "first test"] + ([] if src.get("llm") else ["--sin-llm"])
        print(f"{D}(this takes a few minutes; with the LLM, 5–15){X}")
        cli.main(args)
        print(f"{V}Done.{X} Open it in KOReader or any EPUB reader. To publish it to the reader too:\n"
              f"  uv run carpincho edicion --prueba \"first test\" --publicar {salida}")
    print(f"\n{B}Next:{X} read three or four editions, then tune with GUIDE.md part 2 "
          f"(config in {DESTINO}).")


class _Yaml(yaml.SafeDumper):
    """Multi-line strings (the profile) as readable | blocks."""


_Yaml.add_representer(str, lambda d, s: d.represent_scalar("tag:yaml.org,2002:str", s, style="|" if "\n" in s else None))


def guardar(src: dict, intereses: dict) -> None:
    DESTINO.mkdir(parents=True, exist_ok=True)
    sello = time.strftime("%Y%m%d-%H%M%S")
    cabecera = ("# Written by `carpincho iniciar`. Edit freely: every key is explained in the example\n"
                f"# {RAIZ / 'config' / '{}'} and in GUIDE.md.\n\n")
    for nombre, datos in (("sources.yaml", src), ("interests.yaml", intereses)):
        f = DESTINO / nombre
        if f.exists():
            f.rename(f.with_name(f"{nombre}.{sello}.bak"))
        f.write_text(cabecera.replace("{}", nombre)
                     + yaml.dump(datos, Dumper=_Yaml, allow_unicode=True, sort_keys=False, width=110))
    ok(f"config written to {DESTINO}")


def programar(salida: Path, hora: str) -> None:
    unidades = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "systemd" / "user"
    unidades.mkdir(parents=True, exist_ok=True)
    uv = shutil.which("uv") or str(Path.home() / ".local" / "bin" / "uv")
    (unidades / "carpincho-daily.service").write_text(f"""[Unit]
Description=Carpincho Daily: build today's edition
After=network-online.target

[Service]
Type=oneshot
WorkingDirectory={RAIZ}
Environment=PATH={Path(uv).parent}:{Path.home() / '.local' / 'bin'}:/usr/local/bin:/usr/bin:/bin
ExecStart={uv} run --frozen carpincho edicion --marcar --publicar {salida}
TimeoutStartSec=45min
Nice=10
""")
    (unidades / "carpincho-daily.timer").write_text(f"""[Unit]
Description=Carpincho Daily every morning

[Timer]
OnCalendar=*-*-* {hora}:00
Persistent=true

[Install]
WantedBy=timers.target
""")
    r = subprocess.run(["systemctl", "--user", "daemon-reload"], capture_output=True, text=True)
    r = r if r.returncode else subprocess.run(["systemctl", "--user", "enable", "--now", "carpincho-daily.timer"],
                                             capture_output=True, text=True)
    if r.returncode:
        mal(f"systemd: {r.stderr.strip()[:200]}")
        return
    ok(f"timer installed: every day at {hora} (systemctl --user list-timers)")
    linger = subprocess.run(["loginctl", "show-user", os.environ.get("USER", ""), "-p", "Linger", "--value"],
                            capture_output=True, text=True).stdout.strip()
    if linger != "yes" and si("  Run it even when you're not logged in (loginctl enable-linger)?"):
        subprocess.run(["loginctl", "enable-linger", os.environ.get("USER", "")])
