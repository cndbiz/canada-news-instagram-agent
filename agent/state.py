"""Simple JSON state kept in the repo: the daily queue and the stories already used."""
import json
from pathlib import Path

from .config import ROOT

QUEUE_DIR = ROOT / "queue"
SEEN_FILE = ROOT / "state" / "seen.json"


def _read(path: Path, default):
    if path.exists():
        return json.loads(path.read_text())
    return default


def _write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def load_queue(day: str) -> dict | None:
    return _read(QUEUE_DIR / f"{day}.json", None)


def save_queue(day: str, queue: dict) -> None:
    _write(QUEUE_DIR / f"{day}.json", queue)


def seen_links() -> set[str]:
    return set(_read(SEEN_FILE, []))


def mark_seen(links: list[str]) -> None:
    seen = _read(SEEN_FILE, [])
    seen.extend(link for link in links if link not in seen)
    _write(SEEN_FILE, seen[-2000:])
