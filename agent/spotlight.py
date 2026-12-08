"""Evergreen spotlights on Canadian brands and famous Canadians, on a rotation."""
import json
from urllib.parse import quote

import anthropic
import requests
import yaml
from pydantic import BaseModel, Field

from .config import ROOT

USED_FILE = ROOT / "state" / "spotlights_used.json"
UA = {"User-Agent": "CanadianNewsBot/1.0 (Instagram news digest)"}


class Slide(BaseModel):
    title: str = Field(description="Slide title, max 40 characters")
    body: str = Field(description="Slide text, 1 to 3 sentences, max 220 characters")


class Spotlight(BaseModel):
    usable: bool = Field(description="False if the reference text is too thin to write accurately")
    hook: str = Field(description="Curiosity hook, max 7 words, e.g. 'The parka that conquered Hollywood'")
    overlay_headline: str = Field(description="Image headline, max 60 characters, e.g. 'From a Toronto warehouse to a global icon'")
    facts: list[str] = Field(description="Exactly 3 short facts for the image, max 70 characters each")
    slides: list[Slide] = Field(description="3 or 4 carousel slides telling the story in order (origin, rise, milestones, today)")
    caption: str = Field(description="Caption body without hashtags or source line")
    hashtags: list[str] = Field(description="4 hashtags, each starting with #, most specific and relevant first (Instagram allows only 5 per post)")


SYSTEM = """You write the daily spotlight for @{handle}, an Instagram page about Canada and Canadians. \
Spotlights celebrate well-known Canadian brands and famous Canadians so followers engage and share.

Tone: {tone}

Rules:
- Use only facts in the reference text. Do not invent numbers, dates, quotes or achievements.
- Write in your own words; do not copy sentences from the reference.
- Focus on the Canadian story: origins, milestones, what makes them a Canadian success.
- No opinions on controversies; if the reference mentions one, leave it out unless it is central.
- Caption: a one-line hook, 3 to 4 short sentences or a short list of highlights, then a question \
that invites comments (e.g. favourite product or moment). No hashtags or source line; they are added later.
- Set usable=false if the reference text is missing or too thin."""


def _load_list() -> list[dict]:
    data = yaml.safe_load((ROOT / "spotlights.yaml").read_text())
    brands = [dict(b, kind="brand") for b in data.get("brands", [])]
    people = [dict(p, kind="person") for p in data.get("people", [])]
    # interleave brand, person, brand, person ...
    out = []
    for i in range(max(len(brands), len(people))):
        out += brands[i:i + 1] + people[i:i + 1]
    return out


def next_subjects(count: int) -> list[dict]:
    items = _load_list()
    used = json.loads(USED_FILE.read_text()) if USED_FILE.exists() else []
    fresh = [s for s in items if s["name"] not in used]
    if len(fresh) < count:  # full cycle done: start over
        used, fresh = [], items
    # keep alternating: if the last used was a brand, start with a person
    last_kind = next((s["kind"] for s in items if used and s["name"] == used[-1]), "person")
    first = [s for s in fresh if s["kind"] != last_kind]
    second = [s for s in fresh if s["kind"] == last_kind]
    ordered = []
    for i in range(max(len(first), len(second))):
        ordered += first[i:i + 1] + second[i:i + 1]
    return ordered[:count]


def mark_used(name: str) -> None:
    used = json.loads(USED_FILE.read_text()) if USED_FILE.exists() else []
    used.append(name)
    USED_FILE.parent.mkdir(parents=True, exist_ok=True)
    USED_FILE.write_text(json.dumps(used, indent=2, ensure_ascii=False) + "\n")


def wiki_summary(title: str) -> tuple[str, str]:
    """Returns (text, page_url) from Wikipedia, or ("", "")."""
    if not title:
        return "", ""
    try:
        r = requests.get(
            "https://en.wikipedia.org/w/api.php",
            params={"action": "query", "prop": "extracts", "explaintext": 1, "exintro": 0,
                    "exchars": 6000, "titles": title, "format": "json", "redirects": 1},
            headers=UA, timeout=20,
        )
        r.raise_for_status()
        page = next(iter(r.json()["query"]["pages"].values()))
        return page.get("extract", ""), f"https://en.wikipedia.org/wiki/{quote(title.replace(' ', '_'))}"
    except Exception as exc:
        print(f"[spotlight] wikipedia failed for {title}: {exc}")
        return "", ""


def write_spotlight(subject: dict, cfg: dict, news_context: str = "") -> dict | None:
    text, url = wiki_summary(subject.get("wiki", ""))
    if len(text) < 300:
        print(f"[spotlight] not enough reference text for {subject['name']}")
        return None
    client = anthropic.Anthropic()
    response = client.beta.messages.parse(
        model=cfg["claude"]["model"],
        max_tokens=8000,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        output_config={"effort": cfg["claude"].get("effort", "medium")},
        system=SYSTEM.format(handle=cfg["handle"], tone=cfg["brand"]["tone"].strip()),
        messages=[{"role": "user", "content":
                   f"Spotlight subject: {subject['name']} ({subject['kind']}).\n\n"
                   f"Reference text (Wikipedia):\n{text}\n\n"
                   + (f"Recent headlines mentioning them:\n{news_context}\n" if news_context else "")}],
        output_format=Spotlight,
    )
    sp = response.parsed_output
    if response.stop_reason == "refusal" or sp is None or not sp.usable:
        return None
    tags = list(dict.fromkeys(cfg["content"]["hashtags_core"] + ["#CanadianIcons"]
                              + [t if t.startswith("#") else f"#{t}" for t in sp.hashtags]))[:cfg["content"].get("hashtags_max", 5)]
    caption = (f"{sp.caption.strip()}\n\n"
               f"Know a Canadian brand or person we should feature? Tell us in the comments.\n\n{' '.join(tags)}")
    return {
        "style": "spotlight",
        "category": "BRAND SPOTLIGHT" if subject["kind"] == "brand" else "CANADIAN ICON",
        "name": subject["name"],
        "headline": sp.overlay_headline.strip(),
        "hook": sp.hook.strip(),
        "wiki": subject.get("wiki", ""),
        "facts": [f.strip() for f in sp.facts[:3]],
        "slides": [s.model_dump() for s in sp.slides[:4]],
        "subline": "",
        "caption": caption[:2200],
        "photo_queries": [],
        "source": "Wikipedia",
        "link": url,
        "story_title": subject["name"],
    }
