"""Extract quote candidates from downloaded source texts.

Emits one JSONL per source into extracted/<slug>.jsonl.

Strategies:
- aphoristic (Meditations, Tao Te Ching, Analects, etc.): take whole paragraphs
  between 40-1200 chars as candidates.
- prose (Seneca, Plato, Montaigne, etc.): take paragraphs AND split long
  paragraphs into sentences, keeping self-contained sentences 80-400 chars.
"""
from __future__ import annotations

import json
import re
import sys
import unicodedata
from pathlib import Path

import click
from rich.console import Console

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (  # noqa: E402
    EXTRACTED_DIR,
    load_sources,
    source_extracted_path,
    source_text_path,
)

console = Console()

GUT_START = re.compile(r"\*\*\*\s*START OF (?:THE|THIS) PROJECT GUTENBERG.*?\*\*\*", re.I)
GUT_END = re.compile(r"\*\*\*\s*END OF (?:THE|THIS) PROJECT GUTENBERG.*?\*\*\*", re.I)

# Section / chapter markers we want to track.
SECTION_RE = re.compile(
    r"^\s*(?:"
    r"BOOK\s+(?:[IVXLCDM]+|[A-Z]+|\d+)|"
    r"CHAPTER\s+(?:[IVXLCDM]+|[A-Z]+|\d+)|"
    r"PART\s+(?:[IVXLCDM]+|[A-Z]+|\d+)|"
    r"LETTER\s+(?:[IVXLCDM]+|[A-Z]+|\d+)|"
    r"[IVXLCDM]+\.\s*$"
    r")",
    re.I,
)

# KJV verse line pattern: "3:16 For God so loved..."
KJV_VERSE_RE = re.compile(r"^\s*(\d+):(\d+)\s+(.+)$")

# Sentences that look like "quotable" sentences.
SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z\"'])")


def strip_gutenberg(text: str) -> str:
    m1 = GUT_START.search(text)
    m2 = GUT_END.search(text)
    if m1 and m2 and m2.start() > m1.end():
        return text[m1.end() : m2.start()]
    if m1:
        return text[m1.end() :]
    return text


def normalize_whitespace(s: str) -> str:
    s = unicodedata.normalize("NFKC", s)
    s = s.replace("\r", "")
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r"\n +", "\n", s)
    return s.strip()


def looks_like_text(p: str) -> bool:
    if not p or len(p) < 40:
        return False
    letters = sum(c.isalpha() for c in p)
    if letters < 20:
        return False
    if letters < len(p) * 0.5:
        return False
    # Skip ALL CAPS blocks (headings)
    lower = sum(c.islower() for c in p)
    if lower == 0:
        return False
    return True


def split_paragraphs(text: str) -> list[str]:
    paras = re.split(r"\n\s*\n+", text)
    out = []
    for p in paras:
        # Join wrapped lines inside a paragraph
        p = re.sub(r"\n(?!\s*\n)", " ", p).strip()
        p = re.sub(r"\s+", " ", p)
        if p:
            out.append(p)
    return out


def maybe_section(paragraph: str) -> str | None:
    """Return a section label if this paragraph looks like a section heading."""
    line = paragraph.strip()
    if len(line) > 80:
        return None
    m = SECTION_RE.match(line)
    if m:
        return line.rstrip(". ").strip()
    return None


# Known KJV book headings. The Gutenberg #10 file lists them all in a TOC at
# the top, then each book's real content starts with the same heading again —
# so we want the *last* occurrence as the book start and the *next* heading
# (of any book) as the book end.
KJV_BOOK_HEADINGS = {
    "Genesis": "The First Book of Moses: Called Genesis",
    "Exodus": "The Second Book of Moses: Called Exodus",
    "Leviticus": "The Third Book of Moses: Called Leviticus",
    "Numbers": "The Fourth Book of Moses: Called Numbers",
    "Deuteronomy": "The Fifth Book of Moses: Called Deuteronomy",
    "Joshua": "The Book of Joshua",
    "Judges": "The Book of Judges",
    "Ruth": "The Book of Ruth",
    "Nehemiah": "The Book of Nehemiah",
    "Esther": "The Book of Esther",
    "Job": "The Book of Job",
    "Psalms": "The Book of Psalms",
    "Proverbs": "The Proverbs",
    "Ecclesiastes": "Ecclesiastes",
    "Song of Solomon": "The Song of Solomon",
    "Isaiah": "The Book of the Prophet Isaiah",
    "Jeremiah": "The Book of the Prophet Jeremiah",
    "Ezekiel": "The Book of the Prophet Ezekiel",
    "Daniel": "The Book of Daniel",
}
_ALL_KJV_HEADINGS = set(KJV_BOOK_HEADINGS.values())


def kjv_extract_book(text: str, book_name: str) -> str:
    heading = KJV_BOOK_HEADINGS.get(book_name, book_name)
    lines = text.split("\n")
    # Real content is the LAST time the heading appears (TOC mentions it first).
    matches = [i for i, ln in enumerate(lines) if ln.strip() == heading]
    if not matches:
        return ""
    start = matches[-1]
    end = len(lines)
    for i in range(start + 1, len(lines)):
        s = lines[i].strip()
        if s in _ALL_KJV_HEADINGS and s != heading:
            end = i
            break
    return "\n".join(lines[start + 1 : end])


def extract_kjv_book(text: str, book_name: str) -> list[dict]:
    """Extract KJV verses — each verse is its own aphoristic candidate."""
    text = strip_gutenberg(text)
    text = kjv_extract_book(text, book_name)
    candidates: list[dict] = []
    for line in text.split("\n"):
        m = KJV_VERSE_RE.match(line)
        if not m:
            continue
        ch, v, body = m.group(1), m.group(2), m.group(3).strip()
        if len(body) < 40:
            continue
        candidates.append(
            {"text": body, "section": f"Chapter {ch}:{v}"}
        )
    return candidates


def extract_aphoristic(text: str) -> list[dict]:
    text = strip_gutenberg(text)
    text = normalize_whitespace(text)
    paras = split_paragraphs(text)
    current_section: str | None = None
    out: list[dict] = []
    for p in paras:
        sec = maybe_section(p)
        if sec:
            current_section = sec
            continue
        if not looks_like_text(p):
            continue
        if len(p) > 1600:
            continue
        out.append({"text": p, "section": current_section})
    return out


def extract_prose(text: str) -> list[dict]:
    text = strip_gutenberg(text)
    text = normalize_whitespace(text)
    paras = split_paragraphs(text)
    current_section: str | None = None
    out: list[dict] = []
    for p in paras:
        sec = maybe_section(p)
        if sec:
            current_section = sec
            continue
        if not looks_like_text(p):
            continue

        # Short/medium paragraphs: emit whole paragraph.
        if 100 <= len(p) <= 400:
            out.append({"text": p, "section": current_section})
            continue

        # Longer paragraphs: harvest self-contained sentences.
        if len(p) > 400:
            for sent in SENTENCE_SPLIT_RE.split(p):
                sent = sent.strip()
                if not (100 <= len(sent) <= 400):
                    continue
                if sent[0].islower():
                    continue
                # Reject pronoun-opening sentences (likely need prior context).
                first_word = sent.split(" ", 1)[0].rstrip(",.;").lower()
                if first_word in {
                    "he", "she", "it", "they", "them", "his", "her", "their",
                    "this", "that", "these", "those", "but", "and", "so", "yet",
                    "then", "thus", "therefore",
                }:
                    continue
                out.append({"text": sent, "section": current_section})
    return out


def dedupe(candidates: list[dict]) -> list[dict]:
    seen: set[str] = set()
    out = []
    for c in candidates:
        key = re.sub(r"[^a-z0-9]+", "", c["text"].lower())[:120]
        if key in seen:
            continue
        seen.add(key)
        out.append(c)
    return out


def extract_one(source: dict) -> int:
    in_path = source_text_path(source)
    if not in_path.exists():
        console.print(f"[yellow]miss[/] {source['slug']} (no source file)")
        return 0
    text = in_path.read_text(encoding="utf-8", errors="replace")

    if source.get("extract_book"):
        cands = extract_kjv_book(text, source["extract_book"])
    elif source.get("format") == "aphoristic":
        cands = extract_aphoristic(text)
    else:
        cands = extract_prose(text)

    cands = dedupe(cands)

    out_path = source_extracted_path(source)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as f:
        for i, c in enumerate(cands):
            row = {
                "source_slug": source["slug"],
                "author": source["author"],
                "source_title": source["title"],
                "tradition": source["tradition"],
                "book_or_section": c.get("section"),
                "text": c["text"],
                "local_id": i,
            }
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    console.print(f"[green]ok[/]   {source['slug']}: {len(cands)} candidates")
    return len(cands)


@click.command()
@click.option("--tier", type=int)
@click.option("--slug")
def main(tier: int | None, slug: str | None) -> None:
    EXTRACTED_DIR.mkdir(parents=True, exist_ok=True)
    sources = load_sources()
    if tier is not None:
        sources = [s for s in sources if s.get("tier") == tier]
    if slug:
        sources = [s for s in sources if s["slug"] == slug]

    total = 0
    for s in sources:
        total += extract_one(s)
    console.print(f"\n[bold]Done.[/] total candidates={total}")


if __name__ == "__main__":
    main()
