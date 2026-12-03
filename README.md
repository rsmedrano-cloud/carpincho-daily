# Carpincho Daily

<img src="docs/tapa.jpg" alt="A sample cover: masthead, date and issue number, a capybara drinking mate, the lead headline and what is inside" width="260" align="right">

A personal morning newspaper for your e-reader. Every morning a small Python program reads the feeds you chose,
lets a **local LLM** (Ollama) pick what fits *you*, pulls the full text, and builds a proper newspaper as an
**EPUB**: a colour cover, a front page, sections, full articles with a standfirst and photos, a light page with
a puzzle to start the day, and a reading-time budget so it fits your breakfast. It is meant for **KOReader** on
an e-ink reader, delivered with **Syncthing**.

It learns from you: KOReader's reading statistics come back to the machine that builds the paper, so it knows
which articles you finished, started or skipped, and the LLM takes that into account.

> **The paper comes out in Spanish** (Río de la Plata register): page titles, section names and the LLM's
> standfirsts and translations. Sources can be in any language. Making the output language configurable is
> a welcome contribution.

No cloud, no accounts, no API keys: feeds, a few public APIs, and a model running on your own hardware.

## What's in an edition

| Page | Content | Source |
|---|---|---|
| Cover | Masthead, date, issue number, the capybara, the headline, what's inside | generated (Pillow) |
| Con el mate | Quote of the day (es + en), words of the day (RAE + Merriam-Webster), one music/science anniversary, shower thoughts, the daily puzzle (answer at the back) | Wikiquote, dle.rae.es, M-W, Wikipedia *On this day*, Lemmy; puzzles from `config/acertijos.yaml` or generated |
| Front page | Lead story with photo, "the day in two lines", optional markets, *puntas*, index with reading time | *Puntas*: one-line headlines from wire-style public Telegram channels and yesterday's Wikipedia *Current events*, picked and translated by the LLM |
| Both sides | One political story told by an outlet close to the government and one from the opposition, side by side | your choice of outlets (Argentina in the example) |
| Your sections | Long reads, as many sections as you want, each with its own brief for the LLM | any RSS/Atom feeds |
| GitHub | New repositories by topic (README as the article), releases of software you run | GitHub API through `gh` |

Every section is optional. A paper can be just one section of essays.

## How it works

```
feeds / APIs ──► filters (your regex safety net + "already published" state)
             ──► LLM ranks candidates by title (section brief + your profile + what you actually read)
             ──► full text (trafilatura; academic PDFs too)
             ──► LLM reviews each article: keep or drop, where it really starts, a standfirst
             ──► LLM: front-page lead, headline, summary, topic names, puntas
             ──► EPUB3 tuned for KOReader/crengine (tables, embedded fonts, 1:2 cover)
             ──► a folder ──Syncthing──► e-reader
```

- The LLM only chooses by index and writes short prose. It never writes URLs and is told never to invent figures.
  If a call fails, that step falls back to feed order and the edition still ships. After two failures in a row,
  the rest of the run skips the LLM.
- Whatever reaches the reader is never repeated.
- The daily puzzle rotates by weekday: a classic riddle, a Countdown-style numbers game (solution checked by brute
  force), or "what comes next". It is seeded with the date, so rebuilding gives the same puzzle.

## Requirements

- Linux (anything with Python 3.11+ and systemd for the schedule), [uv](https://docs.astral.sh/uv/)
- [Ollama](https://ollama.com) with a model that supports JSON output (7–14B is plenty; it runs fine on a
  6 GB GPU). Optional: `--sin-llm` builds without it.
- [KOReader](https://koreader.rocks) on the reader, [Syncthing](https://syncthing.net) on both ends
- Optional: `gh` logged in (GitHub section), `glab` (GitLab activity box)

## Install

```sh
curl -fsSL https://raw.githubusercontent.com/rsmedrano-cloud/carpincho-daily/main/install.sh | bash
```

It installs [uv](https://docs.astral.sh/uv/) if needed (no root), clones the repo into `~/carpincho-daily`, and
starts a **step-by-step setup**: ten questions, the same as **[GUIDE.md](GUIDE.md)**. It checks your feeds,
Ollama and Telegram channels as you go, writes your config to `~/.config/carpincho-daily/`, can install the
daily timer, and builds a first test edition. [Read the script](install.sh) first if you like; it's short.

By hand:

```sh
git clone https://github.com/rsmedrano-cloud/carpincho-daily && cd carpincho-daily
uv sync
uv run carpincho iniciar                                  # the setup
uv run carpincho edicion --sin-llm --prueba "first try"   # or just look at the example paper first
```

After a few editions, **[GUIDE.md](GUIDE.md)** part 2 shows how to tune it from what you actually read.

```sh
uv run carpincho edicion                                   # with the LLM, into out/
uv run carpincho edicion --marcar --publicar ~/carpincho/ediciones   # what the daily timer runs
uv run carpincho lectura                                   # what you finished, started, skipped
```

## Files

```
config/sources.yaml     example of the paper: name, LLM, sections and feeds, puntas, both sides, budget
config/interests.yaml   example of the reader: profile for the LLM, exclusion rules, GitHub topics
                        (yours live in ~/.config/carpincho-daily/ once you run the setup; until then
                        these examples are used)
config/acertijos.yaml   classic riddles (Spanish), used in order without repeats
deploy/                 systemd user service + timer
carpincho/              the code (cli.py is the entry point)
~/carpincho/            state: estado.json (what was published), mapas/ (what each edition contains),
                        koreader/ (KOReader's settings, synced back from the reader)
```

Environment overrides: `CARPINCHO_HOME` (state folder), `CARPINCHO_CONFIG` (config folder, e.g. for a second
paper), `CARPINCHO_OLLAMA`, `CARPINCHO_LLM_HOST`, `CARPINCHO_MODELO`.

## License

MIT. Fonts: UnifrakturMaguntia and Old Standard TT, under the SIL Open Font License
(`carpincho/assets/OFL-fuentes.txt`).
