"""Collect recent Canadian stories from RSS feeds."""
import html
import re
import time
from dataclasses import dataclass, asdict

import feedparser
import requests

UA = "ThrivingCanadaBot/1.0 (+news digest; contact via Instagram)"


@dataclass
class Story:
    title: str
    summary: str
    link: str
    source: str
    published: float  # unix time


def _clean(text: str) -> str:
    text = re.sub(r"<[^>]+>", " ", text or "")
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def _source_name(entry, feed_name: str) -> str:
    # Google News items carry the real publisher in entry.source
    src = getattr(entry, "source", None)
    if src and getattr(src, "title", None):
        return src.title
    return feed_name.split(":")[0] if feed_name.startswith("Google News") else feed_name


def collect(sources: list[dict], max_age_hours: int, seen: set[str]) -> list[Story]:
    cutoff = time.time() - max_age_hours * 3600
    stories: dict[str, Story] = {}
    for src in sources:
        try:
            resp = requests.get(src["url"], headers={"User-Agent": UA}, timeout=20)
            resp.raise_for_status()
            feed = feedparser.parse(resp.content)
        except Exception as exc:  # one bad feed should not stop the run
            print(f"[collect] skipped {src['name']}: {exc}")
            continue
        for e in feed.entries[:40]:
            stamp = e.get("published_parsed") or e.get("updated_parsed")
            published = time.mktime(stamp) if stamp else time.time()
            link = e.get("link", "")
            title = _clean(e.get("title", ""))
            if not link or not title or published < cutoff or link in seen:
                continue
            key = re.sub(r"\W+", "", title.lower())[:60]
            if key in stories:
                continue
            stories[key] = Story(
                title=title,
                summary=_clean(e.get("summary", ""))[:600],
                link=link,
                source=_source_name(e, src["name"]),
                published=published,
            )
        print(f"[collect] {src['name']}: ok")
    result = sorted(stories.values(), key=lambda s: s.published, reverse=True)
    print(f"[collect] {len(result)} candidate stories")
    return result


def as_dicts(stories: list[Story]) -> list[dict]:
    return [asdict(s) for s in stories]
