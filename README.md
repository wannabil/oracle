# Classics Oracle

Local CLI + daily-rotation system that ingests public-domain philosophy,
wisdom, and classical literature, extracts quotes, tags them by theme and
Stoic-Nudge trigger, and surfaces one matched to the current state each day.

Corpus today: ~55,000 quote candidates across 46 works / 32 authors /
7 traditions. All three source tiers (Tier 1, 2, 3) are wired up and loaded.

## Layout

```
oracle/
├── sources/        raw public-domain texts (gitignored)
├── extracted/      parsed quotes as JSONL per source (gitignored; transient)
├── db/             SQLite index (quotes.db)
├── scripts/
│   ├── common.py           shared paths and tag vocabulary
│   ├── download.py         fetch texts from Gutenberg / archive.org
│   ├── extract.py          split texts into quote candidates
│   ├── tag.py              Claude Haiku 4.5 tagging (heuristic fallback)
│   ├── load.py             load tagged JSONL into quotes.db
│   ├── rotate.py           pick today's quote; write to second-brain diary
│   └── cli.py              interactive query
├── config/sources.yaml     tiered source list
└── requirements.txt
```

## Setup

```
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

## Pipeline

```
.venv/bin/python scripts/download.py              # fetch all texts
.venv/bin/python scripts/extract.py               # produce extracted/*.jsonl
.venv/bin/python scripts/tag.py                   # LLM if ANTHROPIC_API_KEY, else heuristic
.venv/bin/python scripts/load.py                  # load db/quotes.db
```

All four scripts accept `--tier N` or `--slug S` to process a subset.
`tag.py` and `load.py` remove intermediate JSONL files after a successful
write to keep the working set small — re-run `extract.py` to repopulate.

### Tagging

By default `tag.py` uses Claude Haiku 4.5 (`claude-haiku-4-5-20251001`)
with prompt caching on the tag vocabulary, batching 15 candidates per
request. It needs `ANTHROPIC_API_KEY` set.

If the key isn't present it falls back to a keyword-based heuristic that
produces usable — but coarser — tags. You can re-run `tag.py` later to
upgrade the tags once the key is set.

### Tag vocabulary

Themes (1–4 per quote):
`action, death, virtue, friendship, control, impermanence, discipline,
solitude, grief, desire, reason, fate, fear, wealth, poverty, time, nature,
self-knowledge, humility, anger, forgiveness, courage, truth, illusion,
suffering, joy, duty, freedom, silence`

Triggers (0–3 per quote, mapped to the Stoic Nudge Protocol):
`outcome-obsession, validation-seeking, dichotomy-of-control, avoidance,
memento-mori, amor-fati, catastrophizing, anti-fragility, ego-check,
grind-persistence, low-energy`

## Daily rotation

```
scripts/rotate.py --daily                  # pick today's quote + write diary
scripts/rotate.py --trigger anti-fragility # filter by trigger
scripts/rotate.py --theme courage
scripts/rotate.py --author Seneca
scripts/rotate.py --tradition stoic
scripts/rotate.py --favorite               # bump the last-shown quote
scripts/rotate.py --unfavorite             # clear the bump
scripts/rotate.py --show-last --no-write
```

Weighting: `(1 + 3 * favorite) * (1 + min(days_since_last_shown, 365) / 30)`.
Quotes shown in the last 30 days are excluded unless favorited.

Daily output is written to `./daily/YYYY-MM-DD.md` by default. Override the
destination with the `ORACLE_DIARY_DIR` env var (or in `.env`) — e.g. to plug
this into an existing journaling/second-brain setup.

## Interactive CLI

```
scripts/cli.py search "obstacle" --limit 5
scripts/cli.py by-author Seneca
scripts/cli.py by-theme courage
scripts/cli.py by-trigger catastrophizing
scripts/cli.py stats
scripts/cli.py interactive     # REPL; @author #theme !trigger
```

## Sources

See `config/sources.yaml`. All sources are pre-1928 US public domain (mostly
Project Gutenberg plaintext; a few archive.org fallbacks). Two Tier-2 entries
did not resolve to a working Gutenberg ID in the initial run and are
currently unpopulated: **Book of Five Rings** (Miyamoto Musashi) and
**Masnavi** (Rumi). Drop a working URL into `sources.yaml` and re-run the
pipeline to add them.

## Notes / known limitations

- The prose extractor is a lightweight paragraph + sentence splitter. It
  occasionally catches translator prefaces, footnotes, and chapter headings.
  An LLM "quotable sentence" filter would cut the noise.
- The heuristic tagger is keyword-based and sometimes over-tags `reason`
  (the fallback default when nothing else hits).
- Embedding-based semantic search is a v2 item.
