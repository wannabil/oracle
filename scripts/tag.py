"""Tag extracted quote candidates with themes + Stoic-Nudge triggers.

Two paths:
  1. LLM path (default when ANTHROPIC_API_KEY is set): Claude Haiku 4.5, batched
     requests with prompt caching on the tag vocabulary.
  2. Heuristic path (--heuristic or no API key): keyword-based tagger that
     produces rough but usable tags so the full pipeline can still run end-to-end.

Input:  extracted/<slug>.jsonl
Output: extracted/<slug>.tagged.jsonl  (same rows + "themes" + "triggers")
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

import click
from rich.console import Console
from rich.progress import Progress

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (  # noqa: E402
    EXTRACTED_DIR,
    THEMES,
    TRIGGERS,
    load_sources,
    source_extracted_path,
    source_tagged_path,
)

console = Console()

MODEL = "claude-haiku-4-5-20251001"
BATCH_SIZE = 15


# ----------------------------------------------------------------------
# Heuristic tagger — keyword based, used when no API key is available.
# ----------------------------------------------------------------------

THEME_KEYWORDS: dict[str, list[str]] = {
    "action":         ["act", "deed", "do", "work", "labour", "labor"],
    "death":          ["death", "die", "mortal", "grave", "perish", "tomb"],
    "virtue":         ["virtue", "virtuous", "good man", "excellence", "righteous"],
    "friendship":     ["friend", "friendship", "companion"],
    "control":        ["control", "power over", "rule over", "master of", "in our"],
    "impermanence":   ["impermanence", "transient", "fleeting", "passes", "vanish", "changes"],
    "discipline":     ["discipline", "habit", "practice", "train", "exercise"],
    "solitude":       ["solitude", "alone", "silence", "retire", "withdraw"],
    "grief":          ["grief", "sorrow", "mourn", "weep", "lament"],
    "desire":         ["desire", "crave", "lust", "long for", "wish"],
    "reason":         ["reason", "rational", "intellect", "mind", "understanding"],
    "fate":           ["fate", "destiny", "providence", "fortune"],
    "fear":           ["fear", "afraid", "terror", "dread"],
    "wealth":         ["wealth", "rich", "riches", "money", "gold"],
    "poverty":        ["poverty", "poor", "want", "beggar"],
    "time":           ["time", "day", "hour", "moment", "years"],
    "nature":         ["nature", "natural", "universe", "cosmos"],
    "self-knowledge": ["know thyself", "self", "examine", "inner"],
    "humility":       ["humility", "humble", "meek", "lowly"],
    "anger":          ["anger", "angry", "wrath", "rage", "indignation"],
    "forgiveness":    ["forgive", "pardon", "mercy"],
    "courage":        ["courage", "brave", "valour", "valor", "bold"],
    "truth":          ["truth", "true", "honest", "sincerity"],
    "illusion":       ["illusion", "appearance", "seem", "opinion"],
    "suffering":      ["suffer", "pain", "affliction", "misery"],
    "joy":            ["joy", "happy", "happiness", "delight", "rejoice"],
    "duty":           ["duty", "ought", "obligation", "responsibility"],
    "freedom":        ["freedom", "free", "liberty"],
    "silence":        ["silence", "silent", "quiet", "still"],
}

TRIGGER_KEYWORDS: dict[str, list[str]] = {
    "outcome-obsession":     ["result", "outcome", "success", "achieve", "reward"],
    "validation-seeking":    ["praise", "approval", "opinion of others", "reputation", "fame"],
    "dichotomy-of-control":  ["in our power", "not in our power", "control", "up to us"],
    "avoidance":             ["avoid", "flee", "escape", "shun"],
    "memento-mori":          ["death", "die", "mortal", "grave"],
    "amor-fati":             ["fate", "love what is", "accept", "welcome"],
    "catastrophizing":       ["worst", "calamity", "ruin", "disaster"],
    "anti-fragility":        ["obstacle", "adversity", "hardship", "trial", "trouble"],
    "ego-check":             ["pride", "vanity", "boast", "humility"],
    "grind-persistence":     ["persevere", "endure", "persist", "labor", "labour", "toil"],
    "low-energy":            ["weary", "tired", "sloth", "lazy", "faint"],
}


def heuristic_tag(text: str) -> tuple[list[str], list[str]]:
    lower = text.lower()
    theme_scores: list[tuple[int, str]] = []
    for theme, kws in THEME_KEYWORDS.items():
        score = sum(1 for kw in kws if kw in lower)
        if score:
            theme_scores.append((score, theme))
    theme_scores.sort(reverse=True)
    themes = [t for _, t in theme_scores[:4]]
    if not themes:
        themes = ["reason"]  # safe default

    trig_scores: list[tuple[int, str]] = []
    for trig, kws in TRIGGER_KEYWORDS.items():
        score = sum(1 for kw in kws if kw in lower)
        if score:
            trig_scores.append((score, trig))
    trig_scores.sort(reverse=True)
    triggers = [t for _, t in trig_scores[:3]]
    return themes, triggers


# ----------------------------------------------------------------------
# LLM tagger — Claude Haiku 4.5.
# ----------------------------------------------------------------------

SYSTEM_PROMPT = f"""You tag philosophy quotes with a fixed vocabulary.

THEMES (choose 1-4): {", ".join(THEMES)}

TRIGGERS (choose 0-3) — each trigger describes a state a reader might be in, and the quote is useful medicine for that state:
- outcome-obsession: fixated on results rather than action
- validation-seeking: chasing external approval
- dichotomy-of-control: confusion about what is / isn't in one's power
- avoidance: ducking discomfort or hard truth
- memento-mori: needing to remember mortality
- amor-fati: needing to accept / love what is
- catastrophizing: imagining worst-case spirals
- anti-fragility: needing to lean into obstacle / hardship
- ego-check: needing humility
- grind-persistence: needing to keep going through slog
- low-energy: drained, needing spark

Only use labels from the lists. Return JSON ONLY, no prose."""

USER_INSTRUCTION = """Tag each quote. Return a JSON array with one object per input, matching the `id` field:
[{"id": 0, "themes": [...], "triggers": [...]}, ...]"""


def get_client():
    try:
        from anthropic import Anthropic
    except ImportError:
        console.print("[red]anthropic SDK not installed[/]")
        return None
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        return None
    return Anthropic(api_key=api_key)


def llm_tag_batch(client, batch: list[dict]) -> list[dict]:
    """Tag a batch of candidates. Returns list of {id, themes, triggers}."""
    items = [
        {"id": i, "quote": c["text"], "source": f"{c['author']} — {c['source_title']}"}
        for i, c in enumerate(batch)
    ]
    user_content = USER_INSTRUCTION + "\n\n" + json.dumps(items, ensure_ascii=False)

    # Retry loop with exponential backoff for transient errors.
    for attempt in range(4):
        try:
            resp = client.messages.create(
                model=MODEL,
                max_tokens=2000,
                system=[
                    {
                        "type": "text",
                        "text": SYSTEM_PROMPT,
                        "cache_control": {"type": "ephemeral"},
                    }
                ],
                messages=[{"role": "user", "content": user_content}],
            )
            text = "".join(b.text for b in resp.content if hasattr(b, "text"))
            # Extract first JSON array.
            m = re.search(r"\[.*\]", text, re.S)
            if not m:
                return []
            parsed = json.loads(m.group(0))
            return parsed
        except Exception as e:  # noqa: BLE001
            wait = 2**attempt
            console.print(f"[yellow]retry {attempt+1} after {wait}s[/]: {e}")
            time.sleep(wait)
    return []


def sanitize_tags(themes: list, triggers: list) -> tuple[list[str], list[str]]:
    th = [t for t in (themes or []) if t in THEMES][:4]
    tr = [t for t in (triggers or []) if t in TRIGGERS][:3]
    if not th:
        th = ["reason"]
    return th, tr


# ----------------------------------------------------------------------
# Driver
# ----------------------------------------------------------------------

def tag_source(source: dict, use_llm: bool, limit: int | None) -> int:
    in_path = source_extracted_path(source)
    out_path = source_tagged_path(source)
    if not in_path.exists():
        console.print(f"[yellow]miss[/] {source['slug']} (no extracted file)")
        return 0

    rows: list[dict] = []
    with in_path.open() as f:
        for line in f:
            rows.append(json.loads(line))
    if limit:
        rows = rows[:limit]

    client = get_client() if use_llm else None
    tagged_count = 0

    with out_path.open("w", encoding="utf-8") as out_f:
        if client is not None:
            # Batch through LLM.
            with Progress(console=console, transient=True) as progress:
                task = progress.add_task(
                    f"[cyan]{source['slug']}[/]", total=len(rows)
                )
                for i in range(0, len(rows), BATCH_SIZE):
                    batch = rows[i : i + BATCH_SIZE]
                    results = llm_tag_batch(client, batch)
                    result_by_id = {r.get("id"): r for r in results if isinstance(r, dict)}
                    for j, row in enumerate(batch):
                        r = result_by_id.get(j, {})
                        themes = r.get("themes") or []
                        triggers = r.get("triggers") or []
                        if not themes:  # fallback on LLM failure for this item
                            themes, triggers = heuristic_tag(row["text"])
                        themes, triggers = sanitize_tags(themes, triggers)
                        row["themes"] = themes
                        row["triggers"] = triggers
                        out_f.write(json.dumps(row, ensure_ascii=False) + "\n")
                        tagged_count += 1
                    progress.update(task, advance=len(batch))
        else:
            # Heuristic path.
            for row in rows:
                themes, triggers = heuristic_tag(row["text"])
                themes, triggers = sanitize_tags(themes, triggers)
                row["themes"] = themes
                row["triggers"] = triggers
                out_f.write(json.dumps(row, ensure_ascii=False) + "\n")
                tagged_count += 1

    label = "llm" if client is not None else "heuristic"
    console.print(f"[green]ok[/]   {source['slug']}: {tagged_count} tagged ({label})")
    # Free disk by removing the raw extracted file once tagged copy is written.
    try:
        in_path.unlink()
    except OSError:
        pass
    return tagged_count


@click.command()
@click.option("--tier", type=int)
@click.option("--slug")
@click.option("--heuristic", is_flag=True, help="Force the heuristic tagger.")
@click.option("--limit", type=int, help="Cap candidates per source (debug).")
def main(tier: int | None, slug: str | None, heuristic: bool, limit: int | None) -> None:
    EXTRACTED_DIR.mkdir(parents=True, exist_ok=True)
    sources = load_sources()
    if tier is not None:
        sources = [s for s in sources if s.get("tier") == tier]
    if slug:
        sources = [s for s in sources if s["slug"] == slug]

    use_llm = not heuristic
    if use_llm and not os.environ.get("ANTHROPIC_API_KEY"):
        console.print(
            "[yellow]ANTHROPIC_API_KEY not set — falling back to heuristic tagger.[/]\n"
            "  Set the key and re-run `tag.py` to upgrade tags."
        )
        use_llm = False

    total = 0
    for s in sources:
        total += tag_source(s, use_llm=use_llm, limit=limit)
    console.print(f"\n[bold]Done.[/] tagged={total}")


if __name__ == "__main__":
    main()
