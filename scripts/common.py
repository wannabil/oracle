"""Shared constants and helpers."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Load project-local .env (for ANTHROPIC_API_KEY etc.) before anything else.
try:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
except ImportError:
    pass

SOURCES_DIR = ROOT / "sources"
EXTRACTED_DIR = ROOT / "extracted"
DB_DIR = ROOT / "db"
DB_PATH = DB_DIR / "quotes.db"
CONFIG_PATH = ROOT / "config" / "sources.yaml"

THEMES = [
    "action", "death", "virtue", "friendship", "control", "impermanence",
    "discipline", "solitude", "grief", "desire", "reason", "fate", "fear",
    "wealth", "poverty", "time", "nature", "self-knowledge", "humility",
    "anger", "forgiveness", "courage", "truth", "illusion", "suffering",
    "joy", "duty", "freedom", "silence",
]

TRIGGERS = [
    "outcome-obsession", "validation-seeking", "dichotomy-of-control",
    "avoidance", "memento-mori", "amor-fati", "catastrophizing",
    "anti-fragility", "ego-check", "grind-persistence", "low-energy",
]


def load_sources() -> list[dict]:
    import yaml
    with open(CONFIG_PATH) as f:
        data = yaml.safe_load(f)
    return data["sources"]


def source_text_path(source: dict) -> Path:
    return SOURCES_DIR / source["tradition"] / f"{source['slug']}.txt"


def source_extracted_path(source: dict) -> Path:
    return EXTRACTED_DIR / f"{source['slug']}.jsonl"


def source_tagged_path(source: dict) -> Path:
    return EXTRACTED_DIR / f"{source['slug']}.tagged.jsonl"
