"""Load tagged JSONL files into db/quotes.db.

Idempotent: uses a content hash as a UNIQUE key so re-running updates rather
than duplicates rows.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
from pathlib import Path

import click
from rich.console import Console

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import DB_DIR, DB_PATH, load_sources, source_tagged_path  # noqa: E402

console = Console()


SCHEMA = """
CREATE TABLE IF NOT EXISTS quotes (
    id INTEGER PRIMARY KEY,
    content_hash TEXT NOT NULL UNIQUE,
    text TEXT NOT NULL,
    author TEXT,
    source TEXT,
    book_or_section TEXT,
    tradition TEXT,
    tags TEXT,
    triggers TEXT,
    favorite INTEGER DEFAULT 0,
    last_shown DATE,
    times_shown INTEGER DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_triggers ON quotes(triggers);
CREATE INDEX IF NOT EXISTS idx_tags ON quotes(tags);
CREATE INDEX IF NOT EXISTS idx_last_shown ON quotes(last_shown);
CREATE INDEX IF NOT EXISTS idx_author ON quotes(author);
CREATE INDEX IF NOT EXISTS idx_tradition ON quotes(tradition);
"""


def content_hash(row: dict) -> str:
    key = f"{row.get('author','')}|{row.get('source_title','')}|{row['text']}"
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:32]


def connect() -> sqlite3.Connection:
    DB_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    # Keep temp journal in memory so we don't need scratch disk space.
    conn.execute("PRAGMA journal_mode = MEMORY")
    conn.execute("PRAGMA temp_store = MEMORY")
    conn.execute("PRAGMA synchronous = NORMAL")
    conn.executescript(SCHEMA)
    return conn


def load_source(conn: sqlite3.Connection, source: dict) -> tuple[int, int]:
    in_path = source_tagged_path(source)
    if not in_path.exists():
        console.print(f"[yellow]miss[/] {source['slug']} (no tagged file)")
        return 0, 0

    before = conn.execute("SELECT COUNT(*) FROM quotes").fetchone()[0]
    processed = 0
    cur = conn.cursor()
    with in_path.open() as f:
        for line in f:
            row = json.loads(line)
            h = content_hash(row)
            themes = json.dumps(row.get("themes", []))
            triggers = json.dumps(row.get("triggers", []))
            cur.execute(
                """
                INSERT INTO quotes
                    (content_hash, text, author, source, book_or_section,
                     tradition, tags, triggers)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(content_hash) DO UPDATE SET
                    tags = excluded.tags,
                    triggers = excluded.triggers,
                    author = excluded.author,
                    source = excluded.source,
                    book_or_section = excluded.book_or_section,
                    tradition = excluded.tradition
                """,
                (
                    h,
                    row["text"],
                    row.get("author"),
                    row.get("source_title"),
                    row.get("book_or_section"),
                    row.get("tradition"),
                    themes,
                    triggers,
                ),
            )
            processed += 1
    conn.commit()
    after = conn.execute("SELECT COUNT(*) FROM quotes").fetchone()[0]
    inserted = after - before
    updated = processed - inserted
    console.print(f"[green]ok[/]   {source['slug']}: +{inserted} ~{updated}")
    # Free disk: the tagged jsonl is now redundant with the DB row.
    try:
        in_path.unlink()
    except OSError:
        pass
    return inserted, updated


@click.command()
@click.option("--tier", type=int)
@click.option("--slug")
def main(tier: int | None, slug: str | None) -> None:
    sources = load_sources()
    if tier is not None:
        sources = [s for s in sources if s.get("tier") == tier]
    if slug:
        sources = [s for s in sources if s["slug"] == slug]

    conn = connect()
    total_i = total_u = 0
    for s in sources:
        i, u = load_source(conn, s)
        total_i += i
        total_u += u
    count = conn.execute("SELECT COUNT(*) FROM quotes").fetchone()[0]
    console.print(f"\n[bold]Done.[/] inserted={total_i} updated={total_u} db_total={count}")
    conn.close()


if __name__ == "__main__":
    main()
