"""Pick a quote and (optionally) write it to the second-brain daily diary.

Modes:
  --daily           Pick today's quote (weighted random) and write the markdown.
  --trigger X       Filter pool by trigger tag.
  --theme X         Filter pool by theme tag.
  --author X        Filter pool by author (substring match).
  --tradition X     Filter pool by tradition.
  --favorite        Mark the most recently shown quote as favorite.
  --show-last       Print the most recently shown quote without re-shuffling.
  --no-write        Print without writing to the daily diary.

Weighting:
  weight = (1 + 3 * favorite) * (1 + min(days_since_last_shown, 365) / 30)
Quotes shown in the last 30 days are excluded unless favorite.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import random
import sqlite3
import sys
from pathlib import Path

import click
from rich.console import Console
from rich.panel import Panel

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import DB_PATH, ROOT  # noqa: E402

console = Console()

# Where the daily quote markdown is written. Override with $ORACLE_DIARY_DIR.
DIARY_DIR = Path(
    os.environ.get("ORACLE_DIARY_DIR", str(ROOT / "daily"))
).expanduser()


def connect() -> sqlite3.Connection:
    if not DB_PATH.exists():
        console.print(f"[red]No quotes.db at {DB_PATH}. Run load.py first.[/]")
        sys.exit(1)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def filter_pool(
    conn: sqlite3.Connection,
    trigger: str | None,
    theme: str | None,
    author: str | None,
    tradition: str | None,
) -> list[sqlite3.Row]:
    clauses = []
    params: list = []
    if trigger:
        clauses.append("triggers LIKE ?")
        params.append(f'%"{trigger}"%')
    if theme:
        clauses.append("tags LIKE ?")
        params.append(f'%"{theme}"%')
    if author:
        clauses.append("author LIKE ?")
        params.append(f"%{author}%")
    if tradition:
        clauses.append("tradition = ?")
        params.append(tradition)

    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    sql = f"SELECT * FROM quotes {where}"
    return list(conn.execute(sql, params))


def score(row: sqlite3.Row, today: dt.date) -> float:
    fav = row["favorite"] or 0
    last = row["last_shown"]
    if last:
        try:
            last_d = dt.date.fromisoformat(last)
            days = (today - last_d).days
        except ValueError:
            days = 365
    else:
        days = 365

    # Exclude recently-shown non-favorites.
    if days < 30 and not fav:
        return 0.0
    recency = 1 + min(days, 365) / 30.0
    weight = (1 + 3 * fav) * recency
    return weight


def pick(pool: list[sqlite3.Row], today: dt.date) -> sqlite3.Row | None:
    weighted = [(score(r, today), r) for r in pool]
    weighted = [(w, r) for w, r in weighted if w > 0]
    if not weighted:
        # Fallback: no eligible quotes (all recently shown). Loosen the 30-day rule.
        weighted = [(1.0, r) for r in pool]
    if not weighted:
        return None
    weights = [w for w, _ in weighted]
    rows = [r for _, r in weighted]
    return random.choices(rows, weights=weights, k=1)[0]


def mark_shown(conn: sqlite3.Connection, quote_id: int, today: dt.date) -> None:
    conn.execute(
        "UPDATE quotes SET last_shown = ?, times_shown = times_shown + 1 WHERE id = ?",
        (today.isoformat(), quote_id),
    )
    conn.commit()


def most_recent_shown(conn: sqlite3.Connection) -> sqlite3.Row | None:
    row = conn.execute(
        "SELECT * FROM quotes WHERE last_shown IS NOT NULL "
        "ORDER BY last_shown DESC, id DESC LIMIT 1"
    ).fetchone()
    return row


def render_markdown(row: sqlite3.Row, today: dt.date, context: dict) -> str:
    themes = json.loads(row["tags"] or "[]")
    triggers = json.loads(row["triggers"] or "[]")
    section = row["book_or_section"] or ""
    attribution = row["author"] or "Unknown"
    source = row["source"] or ""
    parts = [
        f"# Quote — {today.isoformat()}",
        "",
        "> " + row["text"].replace("\n", "\n> "),
        "",
        f"**— {attribution}**, *{source}*" + (f" ({section})" if section else ""),
        "",
        f"- themes: {', '.join(themes) if themes else '—'}",
        f"- triggers: {', '.join(triggers) if triggers else '—'}",
        f"- tradition: {row['tradition'] or '—'}",
        f"- quote_id: {row['id']}",
    ]
    if context:
        parts.append("")
        parts.append("<sub>")
        parts.append(
            "selected by classics-oracle · "
            + " · ".join(f"{k}={v}" for k, v in context.items() if v)
        )
        parts.append("</sub>")
    return "\n".join(parts) + "\n"


def print_quote(row: sqlite3.Row) -> None:
    themes = json.loads(row["tags"] or "[]")
    triggers = json.loads(row["triggers"] or "[]")
    body = (
        f"[italic]{row['text']}[/]\n\n"
        f"[bold]— {row['author']}[/], {row['source']}"
        + (f" ({row['book_or_section']})" if row["book_or_section"] else "")
        + "\n\n"
        f"[dim]themes:[/] {', '.join(themes) if themes else '—'}\n"
        f"[dim]triggers:[/] {', '.join(triggers) if triggers else '—'}\n"
        f"[dim]id:[/] {row['id']}    [dim]favorite:[/] {row['favorite']}    "
        f"[dim]times_shown:[/] {row['times_shown']}"
    )
    console.print(Panel(body, title="Classics Oracle", border_style="cyan"))


@click.command()
@click.option("--daily", is_flag=True, help="Pick today's quote.")
@click.option("--trigger")
@click.option("--theme")
@click.option("--author")
@click.option("--tradition")
@click.option("--favorite", is_flag=True, help="Mark last shown quote as favorite.")
@click.option("--unfavorite", is_flag=True, help="Clear favorite on last shown quote.")
@click.option("--show-last", is_flag=True, help="Show the most recently surfaced quote.")
@click.option("--no-write", is_flag=True, help="Don't write to second-brain diary.")
@click.option("--seed", type=int, help="Deterministic pick (for testing).")
def main(
    daily: bool,
    trigger: str | None,
    theme: str | None,
    author: str | None,
    tradition: str | None,
    favorite: bool,
    unfavorite: bool,
    show_last: bool,
    no_write: bool,
    seed: int | None,
) -> None:
    conn = connect()
    today = dt.date.today()

    if favorite or unfavorite:
        row = most_recent_shown(conn)
        if not row:
            console.print("[yellow]No recently-shown quote to flag.[/]")
            return
        new_val = 1 if favorite else 0
        conn.execute("UPDATE quotes SET favorite = ? WHERE id = ?", (new_val, row["id"]))
        conn.commit()
        label = "favorited" if favorite else "unfavorited"
        console.print(f"[green]{label}[/] quote #{row['id']}: {row['text'][:80]}...")
        return

    if show_last:
        row = most_recent_shown(conn)
        if not row:
            console.print("[yellow]Nothing shown yet.[/]")
            return
        print_quote(row)
        return

    if seed is not None:
        random.seed(seed)

    pool = filter_pool(conn, trigger, theme, author, tradition)
    if not pool:
        console.print("[red]No quotes match those filters.[/]")
        return

    chosen = pick(pool, today)
    if not chosen:
        console.print("[red]No eligible quote (all recently shown).[/]")
        return

    print_quote(chosen)
    mark_shown(conn, chosen["id"], today)

    if daily and not no_write:
        DIARY_DIR.mkdir(parents=True, exist_ok=True)
        md_path = DIARY_DIR / f"{today.isoformat()}.md"
        md_path.write_text(
            render_markdown(
                chosen,
                today,
                {
                    "trigger": trigger,
                    "theme": theme,
                    "author": author,
                    "tradition": tradition,
                },
            ),
            encoding="utf-8",
        )
        console.print(f"[dim]wrote {md_path}[/]")


if __name__ == "__main__":
    main()
