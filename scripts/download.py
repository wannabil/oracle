"""Download source texts listed in config/sources.yaml.

Tries Gutenberg cache first, then files/ fallback, then any explicit url.
Caches under sources/<tradition>/<slug>.txt.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import click
import requests
from rich.console import Console

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import SOURCES_DIR, load_sources, source_text_path  # noqa: E402

console = Console()

UA = {"User-Agent": "classics-oracle/0.1 (personal use; public-domain texts)"}


def gutenberg_urls(gid: int) -> list[str]:
    return [
        f"https://www.gutenberg.org/cache/epub/{gid}/pg{gid}.txt",
        f"https://www.gutenberg.org/files/{gid}/{gid}-0.txt",
        f"https://www.gutenberg.org/files/{gid}/{gid}.txt",
        f"https://www.gutenberg.org/ebooks/{gid}.txt.utf-8",
    ]


def try_fetch(url: str) -> str | None:
    try:
        r = requests.get(url, headers=UA, timeout=30)
        if r.status_code == 200 and len(r.text) > 1000:
            # Gutenberg sometimes returns an HTML "not found" with 200 — sniff for it.
            low = r.text[:500].lower()
            if "<html" in low and "gutenberg" in low:
                return None
            return r.text
    except requests.RequestException:
        return None
    return None


def download_source(source: dict, force: bool = False) -> bool:
    out = source_text_path(source)
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists() and not force:
        console.print(f"[dim]skip[/] {source['slug']} (cached)")
        return True

    urls: list[str] = []
    if gid := source.get("gutenberg_id"):
        urls.extend(gutenberg_urls(gid))
    if u := source.get("url"):
        urls.append(u)

    for url in urls:
        text = try_fetch(url)
        if text is not None:
            out.write_text(text, encoding="utf-8")
            console.print(f"[green]ok[/]   {source['slug']} <- {url}")
            time.sleep(0.5)
            return True

    console.print(f"[red]FAIL[/] {source['slug']} — tried {len(urls)} URL(s)")
    return False


@click.command()
@click.option("--tier", type=int, help="Only download this tier (1/2/3).")
@click.option("--slug", help="Only download this slug.")
@click.option("--force", is_flag=True, help="Overwrite cached files.")
def main(tier: int | None, slug: str | None, force: bool) -> None:
    SOURCES_DIR.mkdir(parents=True, exist_ok=True)
    sources = load_sources()
    if tier is not None:
        sources = [s for s in sources if s.get("tier") == tier]
    if slug:
        sources = [s for s in sources if s["slug"] == slug]

    ok = fail = 0
    for s in sources:
        if download_source(s, force=force):
            ok += 1
        else:
            fail += 1
    console.print(f"\n[bold]Done.[/] ok={ok} fail={fail} total={ok+fail}")


if __name__ == "__main__":
    main()
