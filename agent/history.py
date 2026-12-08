"""Thought-provoking Canadian history carousels, on a rotation."""
import json

import anthropic
import yaml
from pydantic import BaseModel, Field

from .config import ROOT
from .spotlight import Slide, wiki_summary

USED_FILE = ROOT / "state" / "history_used.json"


class HistoryPost(BaseModel):
    usable: bool = Field(description="False if the reference text is too thin to write accurately")
    hook: str = Field(description="Curiosity hook, max 8 words, e.g. 'Canada once charged $500 to enter'")
    overlay_headline: str = Field(description="Image headline, max 60 characters")
    facts: list[str] = Field(description="Exactly 3 short facts for the image, max 70 characters each")
    slides: list[Slide] = Field(description="3 or 4 slides: what happened, why it mattered, the debate, what it means today")
    caption: str = Field(description="Caption body without hashtags or source line")
    hashtags: list[str] = Field(description="4 hashtags, each starting with #, most specific and relevant first (Instagram allows only 5 per post)")
    photo_queries: list[str] = Field(description="2 image searches for a historical photo, e.g. 'Komagata Maru 1914'")


SYSTEM = """You write "Canadian history" carousels for @{handle}, an Instagram page about Canada \
for professionals and entrepreneurs. The goal is thought-provoking history that makes people stop, \
think, argue in the comments and share.

Tone: {tone}

Rules:
- Use only facts in the reference text. Do not invent numbers, dates, quotes or outcomes.
- Write in your own words; do not copy sentences from the reference.
- Lead with the surprising, uncomfortable or little-known angle. Use "what if" and "should" questions.
- Present the competing views fairly and attribute them ("supporters argued", "critics say", \
"historians still debate"). Never take a side, never call one side right, never use loaded words.
- Treat tragedies and harm to people with respect: no sensational language.
- Slide 3 sets out the debate; the last slide links it to Canada today where the reference supports it.
- Caption: a one-line hook, 3 to 4 short sentences, then an open-ended question that invites \
people to share their view without leading them. No hashtags or source line; they are added later.
- Set usable=false if the reference text is missing or too thin."""


def next_topics(count: int) -> list[dict]:
    items = yaml.safe_load((ROOT / "history.yaml").read_text())["topics"]
    used = json.loads(USED_FILE.read_text()) if USED_FILE.exists() else []
    fresh = [t for t in items if t["name"] not in used]
    if len(fresh) < count:
        fresh = items
        USED_FILE.write_text("[]\n")
    return fresh[:count]


def mark_used(name: str) -> None:
    used = json.loads(USED_FILE.read_text()) if USED_FILE.exists() else []
    used.append(name)
    USED_FILE.parent.mkdir(parents=True, exist_ok=True)
    USED_FILE.write_text(json.dumps(used, indent=2, ensure_ascii=False) + "\n")


def write_history(topic: dict, cfg: dict) -> dict | None:
    text, url = wiki_summary(topic["wiki"])
    if len(text) < 300:
        print(f"[history] not enough reference text for {topic['name']}")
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
                   f"Topic: {topic['name']}.\n\nReference text (Wikipedia):\n{text}"}],
        output_format=HistoryPost,
    )
    hp = response.parsed_output
    if response.stop_reason == "refusal" or hp is None or not hp.usable:
        return None
    tags = list(dict.fromkeys(cfg["content"]["hashtags_core"] + ["#CanadianHistory"]
                              + [t if t.startswith("#") else f"#{t}" for t in hp.hashtags]))[:cfg["content"].get("hashtags_max", 5)]
    caption = f"{hp.caption.strip()}\n\n{' '.join(tags)}"
    return {
        "style": "spotlight",          # same carousel look as spotlights
        "kind": "history",
        "category": "CANADIAN HISTORY",
        "name": topic["name"],
        "headline": hp.overlay_headline.strip(),
        "hook": hp.hook.strip(),
        "wiki": topic["wiki"],
        "facts": [f.strip() for f in hp.facts[:3]],
        "slides": [s.model_dump() for s in hp.slides[:4]],
        "subline": "",
        "caption": caption[:2200],
        "photo_queries": hp.photo_queries[:3],
        "source": "Wikipedia",
        "link": url,
        "story_title": topic["name"],
    }


def make_history(count: int, cfg: dict) -> list[dict]:
    out = []
    for topic in next_topics(count + 3):
        if len(out) >= count:
            break
        post = write_history(topic, cfg)
        mark_used(topic["name"])
        if post:
            out.append(post)
    return out
