"""Thought-provoking Canadian history carousels, on a rotation."""
import json

import anthropic
import yaml
from pydantic import BaseModel, Field

from .config import ROOT
from .spotlight import Slide, wiki_summary

USED_FILE = ROOT / "state" / "history_used.json"


class FactSlide(BaseModel):
    title: str = Field(description="Slide title, max 40 characters")
    body: str = Field(description="One striking fact, 1 to 2 sentences, max 170 characters")
    photo_query: str = Field(description="Image search for a real historical photo or artwork that shows this fact, e.g. 'Komagata Maru Vancouver 1914', 'Christmas tree Montreal 1800s'")


class HistoryPost(BaseModel):
    usable: bool = Field(description="False if the reference text is too thin to write accurately")
    hook: str = Field(description="Viral cover hook, max 9 words: a surprising, specific claim from the reference that makes people stop and swipe, e.g. 'Canada once charged Chinese immigrants $500 to enter'. True, never clickbait")
    overlay_headline: str = Field(description="Image headline, max 60 characters")
    facts: list[str] = Field(description="Exactly 3 short facts for the image, max 70 characters each")
    slides: list[FactSlide] = Field(description="5 or 6 fact slides, each one surprising fact with its own photo, ordered as a story: what happened, the surprising details, the debate, what it means today")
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
- Slides are a swipeable run of facts, one per slide, each with its own photo. One slide sets out the debate; the last links it to Canada today where the reference supports it.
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


def page_text(url: str) -> str:
    """Main text of a reference web page (e.g. The Canadian Encyclopedia), tags stripped."""
    import html as h
    import re
    import requests
    from .visuals import UA
    try:
        raw = requests.get(url, headers=UA, timeout=30).text
    except Exception as exc:
        print(f"[history] could not fetch {url}: {exc}")
        return ""
    raw = re.sub(r"(?is)<(script|style|nav|header|footer|aside)[^>]*>.*?</\1>", " ", raw)
    paras = [h.unescape(re.sub(r"<[^>]+>", "", p)).strip() for p in re.findall(r"(?is)<p[^>]*>(.*?)</p>", raw)]
    return "\n".join(p for p in paras if len(p) > 60)[:9000]


def write_history(topic: dict, cfg: dict) -> dict | None:
    text, url = "", ""
    if topic.get("url"):  # a dated special: reference page given in config
        text, url = page_text(topic["url"]), topic["url"]
        if len(text) < 300:
            text = ""
            topic = {**topic, "source": ""}  # only credit a page we actually used
    if topic.get("wikis"):  # several Wikipedia articles combined
        for w in topic["wikis"]:
            t_, u_ = wiki_summary(w)
            text += f"\n\n## {w}\n{t_[:2500]}"
            url = url or u_
    elif not text:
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
                   f"Topic: {topic['name']}.\n" + (f"Angle: {topic['angle']}\n" if topic.get("angle") else "")
                   + f"\nReference text ({topic.get('source', 'Wikipedia')}):\n{text}"}],
        output_format=HistoryPost,
    )
    hp = response.parsed_output
    if response.stop_reason == "refusal" or hp is None or not hp.usable:
        return None
    tags = list(dict.fromkeys(cfg["content"]["hashtags_core"] + ["#CanadianHistory"]
                              + [t if t.startswith("#") else f"#{t}" for t in hp.hashtags]))[:cfg["content"].get("hashtags_max", 5)]
    credit = f"Source: {topic['source']}.\n\n" if topic.get("source") else ""  # never credit Wikipedia
    caption = f"{hp.caption.strip()}\n\n{credit}{' '.join(tags)}"
    return {
        "style": "spotlight",          # same carousel look as spotlights
        "kind": "history",
        "category": "CANADIAN HISTORY",
        "name": topic["name"],
        "headline": hp.overlay_headline.strip(),
        "hook": hp.hook.strip(),
        "wiki": topic.get("wiki", ""),
        "wikis": topic.get("wikis", []),
        "cta": topic.get("cta"),
        "facts": [f.strip() for f in hp.facts[:3]],
        "slides": [s.model_dump() for s in hp.slides[:6]],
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
