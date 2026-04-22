"""Interactive / subcommand query CLI for classics-oracle.

Usage:
  cli.py search "worry" --limit 5
  cli.py by-author "Seneca" --limit 3
  cli.py by-theme fear
  cli.py by-trigger catastrophizing
  cli.py stats
  cli.py interactive           # REPL
"""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import click
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import DB_PATH  # noqa: E402

console = Console()


def connect() -> sqlite3.Connection:
    if not DB_PATH.exists():
        console.print(f"[red]No quotes.db at {DB_PATH}. Run load.py first.[/]")
        sys.exit(1)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def render_row(row: sqlite3.Row) -> Panel:
    themes = json.loads(row["tags"] or "[]")
    triggers = json.loads(row["triggers"] or "[]")
    body = (
        f"[italic]{row['text']}[/]\n\n"
        f"[bold]— {row['author']}[/], {row['source']}"
        + (f" ({row['book_or_section']})" if row["book_or_section"] else "")
        + "\n\n"
        f"[dim]themes:[/] {', '.join(themes) if themes else '—'}    "
        f"[dim]triggers:[/] {', '.join(triggers) if triggers else '—'}    "
        f"[dim]id:[/] {row['id']}"
    )
    return Panel(body, border_style="cyan")


@click.group()
def cli() -> None:
    """Classics Oracle — query your quote library."""


@cli.command()
@click.argument("query")
@click.option("--limit", default=10, show_default=True)
def search(query: str, limit: int) -> None:
    """Free-text search across quote bodies (LIKE-based)."""
    conn = connect()
    rows = conn.execute(
        "SELECT * FROM quotes WHERE text LIKE ? ORDER BY RANDOM() LIMIT ?",
        (f"%{query}%", limit),
    ).fetchall()
    if not rows:
        console.print("[yellow]no matches[/]")
        return
    for r in rows:
        console.print(render_row(r))


@cli.command("by-author")
@click.argument("author")
@click.option("--limit", default=10, show_default=True)
def by_author(author: str, limit: int) -> None:
    conn = connect()
    rows = conn.execute(
        "SELECT * FROM quotes WHERE author LIKE ? ORDER BY RANDOM() LIMIT ?",
        (f"%{author}%", limit),
    ).fetchall()
    for r in rows:
        console.print(render_row(r))


@cli.command("by-theme")
@click.argument("theme")
@click.option("--limit", default=10, show_default=True)
def by_theme(theme: str, limit: int) -> None:
    conn = connect()
    rows = conn.execute(
        "SELECT * FROM quotes WHERE tags LIKE ? ORDER BY RANDOM() LIMIT ?",
        (f'%"{theme}"%', limit),
    ).fetchall()
    for r in rows:
        console.print(render_row(r))


@cli.command("by-trigger")
@click.argument("trigger")
@click.option("--limit", default=10, show_default=True)
def by_trigger(trigger: str, limit: int) -> None:
    conn = connect()
    rows = conn.execute(
        "SELECT * FROM quotes WHERE triggers LIKE ? ORDER BY RANDOM() LIMIT ?",
        (f'%"{trigger}"%', limit),
    ).fetchall()
    for r in rows:
        console.print(render_row(r))


@cli.command()
def stats() -> None:
    """Show corpus statistics."""
    conn = connect()
    total = conn.execute("SELECT COUNT(*) FROM quotes").fetchone()[0]
    console.print(f"[bold]{total}[/] quotes total\n")

    by_author_t = Table(title="By author", show_edge=False)
    by_author_t.add_column("Author")
    by_author_t.add_column("Count", justify="right")
    rows = conn.execute(
        "SELECT author, COUNT(*) c FROM quotes GROUP BY author ORDER BY c DESC"
    ).fetchall()
    for r in rows:
        by_author_t.add_row(r["author"] or "Unknown", str(r["c"]))
    console.print(by_author_t)

    by_trad_t = Table(title="By tradition", show_edge=False)
    by_trad_t.add_column("Tradition")
    by_trad_t.add_column("Count", justify="right")
    rows = conn.execute(
        "SELECT tradition, COUNT(*) c FROM quotes GROUP BY tradition ORDER BY c DESC"
    ).fetchall()
    for r in rows:
        by_trad_t.add_row(r["tradition"] or "?", str(r["c"]))
    console.print(by_trad_t)

    fav = conn.execute("SELECT COUNT(*) FROM quotes WHERE favorite = 1").fetchone()[0]
    shown = conn.execute("SELECT COUNT(*) FROM quotes WHERE times_shown > 0").fetchone()[0]
    console.print(f"\nfavorited: {fav}    ever_shown: {shown}")


@cli.command()
def interactive() -> None:
    """Simple REPL: type a query to search text; prefix with `@` for author,
    `#` for theme, `!` for trigger. Empty to quit."""
    conn = connect()
    console.print(
        "[bold cyan]Classics Oracle REPL[/]  "
        "(text / @author / #theme / !trigger / empty-to-quit)"
    )
    while True:
        try:
            q = input("oracle> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not q:
            break
        if q.startswith("@"):
            rows = conn.execute(
                "SELECT * FROM quotes WHERE author LIKE ? ORDER BY RANDOM() LIMIT 5",
                (f"%{q[1:].strip()}%",),
            ).fetchall()
        elif q.startswith("#"):
            rows = conn.execute(
                "SELECT * FROM quotes WHERE tags LIKE ? ORDER BY RANDOM() LIMIT 5",
                (f'%"{q[1:].strip()}"%',),
            ).fetchall()
        elif q.startswith("!"):
            rows = conn.execute(
                "SELECT * FROM quotes WHERE triggers LIKE ? ORDER BY RANDOM() LIMIT 5",
                (f'%"{q[1:].strip()}"%',),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM quotes WHERE text LIKE ? ORDER BY RANDOM() LIMIT 5",
                (f"%{q}%",),
            ).fetchall()
        if not rows:
            console.print("[yellow]no matches[/]")
        for r in rows:
            console.print(render_row(r))


if __name__ == "__main__":
    cli()
