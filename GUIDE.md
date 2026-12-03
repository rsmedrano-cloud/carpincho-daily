# Making it yours

This guide gets you from an empty head to *your* morning paper in two parts:

1. **Deduce your config.** Answer a few questions in order. Each answer tells you what to write in
   `config/sources.yaml` or `config/interests.yaml`. Don't skip ahead: later answers depend on earlier ones.
2. **Curate it from your reading.** Read three or four editions, look at what happened, and use the table
   of symptoms at the end to see which knob to turn.

**The fast way:** `uv run carpincho iniciar` asks these same questions and writes the config for you (to
`~/.config/carpincho-daily/`, which takes precedence over the examples in `config/`). Read on to know what
each answer does, or to edit the files by hand later.

Keep one test command at hand. It builds without numbering the issue or marking anything as published, so you
can run it as often as you like:

```sh
uv run carpincho edicion --prueba "test"            # with the LLM
uv run carpincho edicion --prueba "test" --sin-llm  # fast, without it
```

The log it prints is your best friend. `✓` is what came in. `– fuera (reason): title` is what was dropped and
why: an exclusion rule by name, `LLM: …` (the LLM's reason), `larga` (over `max_minutos`), or `sin texto`
(paywall, teaser or extraction failure). `· fuera por tiempo` is what didn't fit the budget.

---

## Part 1 · Deduce your config

### Q1. When and for how long do you read it?

The paper is built around one sitting. Pick the number of minutes you really have, not the ones you wish you had.

→ `presupuesto_minutos` in `sources.yaml`. 20–30 for breakfast, 45–60 for a long train ride.

**Deduce:** a 10-minute article is a third of a 30-minute paper. With 30 minutes you have room for about
**three or four articles** plus the light pages. Keep that number in mind for Q4.

### Q2. Where will the LLM run?

| You have… | Then |
|---|---|
| A GPU with 6+ GB on the same machine | `llm.url: http://127.0.0.1:11434`, a 7–9B model (`qwen3:8b`) |
| A GPU on another machine in your network | `llm.url: http://that-machine:11434` (Ollama with `OLLAMA_HOST=0.0.0.0`), or `llm.ssh: that-machine` if Ollama only listens locally there |
| No GPU | A small model on CPU works but is slow (an edition makes ~20 calls). Or run with `--sin-llm`: feed order and feed summaries, no translation |

**Deduce:** without an LLM, *you* are the curator. Your feeds and exclusion rules (Q5, Q6) have to be much
tighter, because nothing will drop the bad articles that get through.

### Q3. Who are you as a reader?

This is the **profile** (`perfil` in `interests.yaml`). Every LLM call gets it word for word, so it matters more
than anything else. Answer these on paper first, then write them as a brief to an editor who's never met you:

1. What do you do, and where and when do you read? *(It sets the tone: "reads on an e-reader with breakfast".)*
2. Which three or four themes do you want to see more of? Be concrete: "history of computing" beats "technology".
3. Is there a topic you love, but only in small doses? → that's a **niche** (Q7), and the profile should say so.
4. What makes you close an article in the first paragraph? Name the genres: listicles, sponsored content,
   self-help, hot takes, product launches, "10 things", celebrity news…
5. For news: do you want the facts or the analysis? Do you distrust a particular kind of source?

**Deduce:** whatever you listed in 4 belongs in two places, in the profile (so the LLM avoids it) *and*, if it
has a recognizable wording, in the exclusion rules (Q6, so it's dropped even without the LLM).

### Q4. What sections does your morning have?

Look at the three or four articles from Q1 and group them by mood, not by topic. "Something to think about",
"what's new in my field", "something about my country". Each mood is a section.

For each section, write in `secciones`:

- `nombre`: the title in the paper. `slug`: a short id, no spaces.
- `consigna`: the brief for the LLM, one or two sentences, like you'd brief a section editor. Say what you
  want *and* what you don't: *"Essays that make you think… Depth over news."*
- `notas`: how many articles. The sum over all sections should be about the number from Q1.
- `max_minutos`: the longest article you'd accept in this section. **Deduce:** with `notas: 2` in a
  30-minute paper, `max_minutos: 10`. With `notas: 1`, 15 is fine. Longer articles aren't lost: they wait
  for another day.
- `min_palabras`: articles with less extracted text are skipped (paywalls, teasers). 250 is the default.
  Use 400+ for essay sections.

### Q5. Which feeds feed each section?

Rules of thumb:

- **Magazines beat newspapers** for a morning read: fewer articles a day, longer ones, and the full text
  is usually reachable. Newspapers tend to bring ten short items and paywalls.
- **Three to ten feeds per section.** The code interleaves them, so one prolific site doesn't crowd out the rest.
- **Finding a feed:** try `/feed`, `/rss`, `/feed.xml` or `/rss.xml` on the site, or look for
  `<link rel="alternate" type="application/rss+xml">` in the page source. Set `lang` to the feed's language.
- **Check it extracts:** build a test edition. If an outlet's articles keep showing up as `fuera (sin texto…)` in the log,
  it's paywalled or the page is built with JavaScript. Drop the feed.

### Q6. What should never get in?

Write exclusion rules in `interests.yaml → excluir`. They are case-insensitive regular expressions matched
against title and summary, and they don't depend on the LLM. Group them under a name you'll recognise in the
log:

```yaml
excluir:
  crypto_hype:
    - "\\b(nft|memecoin)s?\\b"
    - to the moon
```

**Deduce:** start with almost nothing. Add a rule only when the log or the paper shows you something that
got through more than once (Part 2). A broad rule written in advance will silently eat good articles.

### Q7. Do you have a niche?

Something you love but would get tired of daily: a writer, a hobby, a sport, a period of history. Uncomment
`nicho` in `sources.yaml`:

- `palabras`: words that identify it in a title or summary.
- `cada_dias`: how often at most (7 = once a week).
- Put `nicho: true` on the section it should open.
- If there's a blog that regularly rounds up links on your niche, point `gleanings` at its feed. The links in its
  latest posts become candidates too.

### Q8. Do you want the news, and how?

The paper has two ways to bring today's events without a newspaper's editorial line taking over the morning:

- **Puntas**: one-line headlines, picked and translated by the LLM. Sources are public Telegram channels in
  wire style (read through the `t.me/s/<channel>` web preview, no account needed) and yesterday's Wikipedia
  *Current events* portal, which is written to a neutral point of view and cites its sources.
  Find wire channels for your region and list them in `puntas.telegram`. **Deduce:** if you want
  the facts and will dig on your own, this is enough. Set `max` to 6–10.
- **Both sides** (`veredas`): one political story told by an outlet close to the government and one from
  the opposition. Pick two or three outlets per side, from your own country. Pairing is automatic (shared
  words in titles, confirmed by the LLM). If your country's politics doesn't map onto two sides, or you don't
  want politics at all, set `temas: 0`.

Set `diario.pais`, `ciudad` and `zona_horaria` so the LLM knows whose economy and politics matter, and the
headline times make sense.

### Q9. Is there a GitHub reader in you?

The GitHub section finds repositories created in the last `dias` days with a topic from each group, and
gives each group a quota so one trend doesn't take over. **Deduce:** write groups for the things you'd
actually install or build (`self-hosted`, `tui`, `esp32`…), not the things you read about. List
software you run under `corres` to get its releases of the week. Needs `gh auth login`. Delete the block if
you don't want the section.

### Q10. How does it reach the reader?

1. Make a folder on the build machine, e.g. `~/carpincho/ediciones`. In Syncthing, share it **send-only** with
   the e-reader. On the reader, accept it **receive-only** inside a folder KOReader shows.
2. Share KOReader's `settings/` folder from the reader **send-only**, and accept it on the build machine
   **receive-only** as `~/carpincho/koreader`. That's where `statistics.sqlite3` lives: it's how the paper
   learns what you read. Use send-only on the reader so nothing on the server can ever touch KOReader's settings.
3. Install the timer:

   ```sh
   # edit WorkingDirectory and the --publicar folder in deploy/carpincho-daily.service first
   ln -s "$PWD"/deploy/carpincho-daily.{service,timer} ~/.config/systemd/user/
   systemctl --user daemon-reload && systemctl --user enable --now carpincho-daily.timer
   loginctl enable-linger "$USER"   # so it runs without you being logged in
   ```

4. **Android readers:** set Syncthing (and Tailscale, if you use it) to "unrestricted" battery use. Otherwise
   the reader drops off the network while asleep and the morning edition waits until you open the apps.
   In KOReader's file browser, new files may need a refresh (swipe down) to show up.

---

## Part 2 · Curate it from your reading

After three or four editions, look at two things:

```sh
journalctl --user -u carpincho-daily -S today   # what came in, what was dropped and why
uv run carpincho lectura                        # what you finished, started, skipped, per article
```

`carpincho lectura` matches KOReader's page statistics against a map of each edition, so it knows which
articles you **finished**, **started** (and dropped), or **skipped**. A per-source summary of the last 30 days
is added to the LLM's instructions automatically, and when it contradicts your profile, the reading wins. So
part of the curation happens on its own. The table is for the rest.

### Symptom → cause → knob

| You notice… | Most likely | Turn this |
|---|---|---|
| The paper is too long | Too many articles, or long ones | Lower `notas` or `max_minutos` in the fullest section; lower `presupuesto_minutos` |
| A section is often empty | Feeds post rarely, paywall, or the brief is too strict | Log: many `fuera (sin texto…)` from one outlet? Drop that feed. If the LLM drops everything, loosen the `consigna`. Add feeds |
| The same kind of junk keeps getting in | It has a recognizable wording | An `excluir` rule with that wording |
| Good articles get dropped by a rule | The regex is too broad | Look for `– fuera (rule_name)` in the log and narrow the rule (`\\b` word boundaries help) |
| The LLM keeps picking the wrong kind of article | The profile or brief is vague | Name the genre you don't want in the `consigna`. Concrete beats adjectives |
| One outlet dominates | It posts a lot, or the LLM likes its titles | Fewer feeds from that site, or mention it in the brief |
| You skip a source every day | It isn't for you, whatever you thought | `carpincho lectura` shows it. Remove the feed |
| You always start an article but don't finish | Too long for the sitting | Lower `max_minutos` for that section |
| The niche shows up too often or never | `cada_dias`, or `palabras` too narrow | Adjust; check the log line with the niche's name |
| Headlines repeat the same story | Several channels cover it | Fewer channels, or lower `puntas.max` |
| Both sides pair unrelated stories | Not enough overlapping coverage that day | Add outlets per side; the LLM only confirms pairs it is given |
| Nothing arrived on the reader | The run failed, or the reader was offline | `journalctl --user -u carpincho-daily`; check the reader is awake on the network |
| An LLM call fails, the run is slow | The model doesn't fit, or is loading from a slow disk | A smaller model; after two failures the run goes on without the LLM by itself |

### A good loop

1. Change **one** thing.
2. `uv run carpincho edicion --prueba "test"` and look at the log and the EPUB.
3. Let the real edition run the next morning and read it as usual.
4. Every week or two, `carpincho lectura`, and prune feeds you never finish.

The paper gets better in proportion to how ruthless you are about removing feeds. Adding them is easy.
