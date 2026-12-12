"""Pick the best stories and write original captions with Claude."""
import json
from typing import Literal

import anthropic
from pydantic import BaseModel, Field

from .collect import Story


class Post(BaseModel):
    story_index: int = Field(description="Index of the chosen story in the list")
    category: str = Field(description="One of the configured categories")
    overlay_headline: str = Field(description="Image headline, original wording, max 70 characters")
    overlay_subline: str = Field(description="Why it matters to the viewer, max 100 characters: the concrete effect "
                                             "on their money, job, business or daily life, e.g. 'Variable-rate mortgages "
                                             "cost more from next payment'. Factual, neutral, from the story text only. "
                                             "Never a restated headline")
    caption: str = Field(description="Instagram caption body without hashtags or source line")
    hashtags: list[str] = Field(description="4 hashtags, each starting with #, most specific and relevant first (Instagram allows only 5 per post)")
    hook: str = Field(description="Curiosity hook for the image, max 8 words, e.g. 'Ottawa just changed the math on housing'. Specific and true, never clickbait")
    stat_value: str = Field(description="The story's key number if it has one, short, e.g. '2.25%', '$1.2B', '40,000', else empty")
    stat_label: str = Field(description="What the number means, max 8 words, else empty")
    credit: str = Field(description="Who to credit in the caption. If the story is an official release, decision or data, the institution's name (e.g. 'Statistics Canada', 'Bank of Canada', 'Government of Canada', a company's own announcement: the company). If it is the outlet's own original reporting (investigation, exclusive, interview, leaked document), exactly 'outlet'. If it is general news widely reported everywhere, empty")
    layout: str = Field(description="Best visual: 'stat' for a strong number, 'photo_hero' for a recognisable person/place, 'hook' for a question-driven story, 'split' otherwise")
    photo_queries: list[str] = Field(description="2-3 image searches, most specific first: a named Canadian person, building or place in the story (e.g. 'Pierre Poilievre', 'Bank of Canada building Ottawa', 'Parliament Hill'), then a generic scene")


class Selection(BaseModel):
    posts: list[Post]


SYSTEM = """You are the editor of @{handle}, a faceless Instagram news page about Canada and Canadians: \
Canadian news and politics, the economy, Canadian brands and businesses, famous Canadians and notable individuals. \
The goal is to grow a large, trusted and influential audience.

Tone: {tone}

Choosing stories:
- Only stories clearly about Canada, Canadians or Canadian brands.
- Pick for reach and engagement: what Canadians are talking about today, what affects their lives \
(cost of living, jobs, housing, policy), big political moments, Canadian wins and well-known names.
- Lead with the day's biggest Canadian story when there is one, then add variety in category and source.
- Always include, when present: Bank of Canada interest rate decisions and statements, major economic data \
(inflation/CPI, jobs, GDP, housing), big TSX or loonie moves, and major Canadian business news \
(mergers, acquisitions, large layoffs or expansions, IPOs, results from major Canadian companies).
- Skip: {avoid}. Skip anything you cannot describe accurately from the text given.

Writing:
- Everything in your own words. Never copy sentences from the source; do not quote more than five words.
- Use only facts present in the story text. Do not invent numbers, names, quotes or dates.
- Controversy drives engagement: do pick debated and political stories, and frame the tension \
(what each side wants, what is at stake). But stay strictly neutral and non-partisan in the image text \
and the caption: report what happened and who said what, give each side fairly, no opinions, no loaded \
words, never imply who is right. Attribute claims ("the government says", "critics argue").
- Categories allowed: {categories}.
- Hooks: the first caption line and the image hook must make people stop scrolling: create curiosity, \
name the stakes for Canadians, or lead with the surprising number. Specific and accurate; no clickbait, no ALL CAPS, \
no "you won't believe".
- Be original, never a headline repost: every post adds the page's own value. The image carries the key \
number when there is one and a "why it matters to you" line (overlay_subline). The caption has a line \
starting "Why it matters:" that spells out the practical effect for Canadian professionals, business \
owners or households, based only on the story text and neutral on politics (effects, not opinions).
- Caption: the hook line, then 2 to 3 short sentences on what happened, the "Why it matters:" line, \
then an open-ended question that invites comments (on debated topics, ask where people stand \
without leading them toward an answer). \
Do not include hashtags or the source in the caption; they are added later.
- Hashtags: specific and relevant (place, party, industry, person), mixed with broad Canadian news tags. No banned or spammy tags."""


def pick_and_write(stories: list[Story], n: int, cfg: dict, post_day: str = "") -> list[dict]:
    if not stories:
        return []
    listing = "\n".join(
        f"[{i}] {s.title} ({s.source})\n    {s.summary[:400]}" for i, s in enumerate(stories[:60])
    )
    system = SYSTEM.format(
        handle=cfg["handle"],
        tone=cfg["brand"]["tone"].strip(),
        avoid=cfg["content"]["avoid"],
        categories=", ".join(cfg["content"]["categories"]),
    )
    client = anthropic.Anthropic()
    response = client.beta.messages.parse(
        model=cfg["claude"]["model"],
        max_tokens=16000,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        output_config={"effort": cfg["claude"].get("effort", "medium")},
        system=system,
        messages=[{
            "role": "user",
            "content": (f"These posts go out on {post_day}. Write any relative dates (today, tomorrow) "
                        f"from that day, or use the actual date.\n\n" if post_day else "")
                       + f"Here are today's candidate stories:\n\n{listing}\n\n"
                       f"Pick the {n} best stories for the page and write a post for each. "
                       f"If fewer than {n} truly fit, return fewer.",
        }],
        output_format=Selection,
    )
    if response.stop_reason == "refusal" or response.parsed_output is None:
        print(f"[write] no usable output (stop_reason={response.stop_reason})")
        return []

    posts = [_finish(p, stories, cfg) for p in response.parsed_output.posts[:n]]
    return [p for p in posts if p]


def _finish(p: Post, stories: list[Story], cfg: dict) -> dict | None:
    core = cfg["content"]["hashtags_core"]
    if True:
        if not 0 <= p.story_index < len(stories):
            return None
        s = stories[p.story_index]
        credit = s.source if p.credit.strip().lower() == "outlet" else p.credit.strip()
        tags = list(dict.fromkeys(core + [t if t.startswith("#") else f"#{t}" for t in p.hashtags]))[:cfg["content"].get("hashtags_max", 5)]
        full_caption = (
            f"{p.caption.strip()}\n\n"
            + (f"Source: {credit}.\n\n" if credit else "")
            + " ".join(tags)
        )
        return {
            "category": p.category.upper(),
            "headline": p.overlay_headline.strip(),
            "subline": p.overlay_subline.strip(),
            "caption": full_caption[:2200],
            "photo_queries": p.photo_queries[:3],
            "hook": p.hook.strip(),
            "stat_value": p.stat_value.strip(),
            "stat_label": p.stat_label.strip(),
            "layout": p.layout.strip(),
            "source": s.source,
            "credit": credit,
            "link": s.link,
            "story_title": s.title,
        }


class Breaking(BaseModel):
    is_major: bool = Field(description="True only if one story is major, time-sensitive Canadian news")
    post: Post | None = None


BREAKING_RULES = """

You are now screening the last few hours of headlines for a BREAKING post that goes out immediately, \
outside the normal schedule. Set is_major=true only for truly major, time-sensitive Canadian news, such as: \
a Bank of Canada interest rate decision; major economic data (CPI, jobs, GDP); a sharp TSX or loonie move; \
a major merger, acquisition, bankruptcy or IPO of a well-known Canadian company; a major national political event \
(election called, PM or cabinet change, major federal announcement); a national emergency. \
Ordinary news is not breaking. The event itself must have happened or been announced TODAY: \
a later article, follow-up, analysis or reaction about data or news released on an earlier day is NOT breaking \
(for example, a jobs report from last Friday re-reported today). If unsure when it happened, set is_major=false. If is_major is true, write the post with category BREAKING, INTEREST RATES \
or BUSINESS NEWS and put the key number or decision in the headline."""


def write_breaking(stories: list[Story], cfg: dict, already: list[str], today: str = "") -> dict | None:
    if not stories:
        return None
    listing = "\n".join(f"[{i}] {s.title} ({s.source})\n    {s.summary[:400]}" for i, s in enumerate(stories[:40]))
    done = "\n".join(f"- {t}" for t in already) or "none"
    system = SYSTEM.format(handle=cfg["handle"], tone=cfg["brand"]["tone"].strip(), avoid=cfg["content"]["avoid"],
                           categories=", ".join(cfg["content"]["categories"])) + BREAKING_RULES
    client = anthropic.Anthropic()
    response = client.beta.messages.parse(
        model=cfg["claude"]["model"], max_tokens=8000,
        betas=["server-side-fallback-2026-07-01"], fallbacks="default",
        output_config={"effort": cfg["claude"].get("effort", "medium")},
        system=system,
        messages=[{"role": "user", "content": f"Today is {today}.\n\nHeadlines from the last few hours:\n\n{listing}\n\n"
                   f"Already posted in the last few days (do not repeat these stories):\n{done}"}],
        output_format=Breaking,
    )
    b = response.parsed_output
    if response.stop_reason == "refusal" or b is None or not b.is_major or b.post is None:
        return None
    return _finish(b.post, stories, cfg)


class WeekSlide(BaseModel):
    title: str = Field(description="Slide title, max 40 characters")
    body: str = Field(description="1 to 3 sentences, max 220 characters")


class WeekRecap(BaseModel):
    cover_headline: str = Field(description="Cover headline, max 60 characters")
    slides: list[WeekSlide] = Field(description="5 to 7 slides, one per key story, biggest first")
    caption: str = Field(description="Caption body without hashtags")
    hashtags: list[str]


def write_weekly(headlines: list[str], cfg: dict) -> dict | None:
    if len(headlines) < 4:
        return None
    system = SYSTEM.format(handle=cfg["handle"], tone=cfg["brand"]["tone"].strip(), avoid=cfg["content"]["avoid"],
                           categories=", ".join(cfg["content"]["categories"]))
    client = anthropic.Anthropic()
    response = client.beta.messages.parse(
        model=cfg["claude"]["model"], max_tokens=8000,
        betas=["server-side-fallback-2026-07-01"], fallbacks="default",
        output_config={"effort": cfg["claude"].get("effort", "medium")},
        system=system,
        messages=[{"role": "user", "content":
                   "Write a 'Week in Canada' carousel for professionals and entrepreneurs from this week's posts. "
                   "Lead with what matters for business: rates, economy, markets, major company news, policy. "
                   "Use only facts in these items.\n\n" + "\n".join(f"- {h}" for h in headlines)}],
        output_format=WeekRecap,
    )
    r = response.parsed_output
    if response.stop_reason == "refusal" or r is None:
        return None
    tags = list(dict.fromkeys(cfg["content"]["hashtags_core"] + ["#WeekInReview", "#CanadianBusiness"]
                              + [t if t.startswith("#") else f"#{t}" for t in r.hashtags]))[:cfg["content"].get("hashtags_max", 5)]
    return {
        "category": "WEEK IN CANADA", "name": "Week in Canada", "headline": r.cover_headline,
        "subline": "The stories that mattered this week. Swipe for the essentials.",
        "slides": [s.model_dump() for s in r.slides[:7]],
        "caption": f"{r.caption.strip()}\n\n{' '.join(tags)}"[:2200],
        "photo_query": "", "source": "This week's coverage", "link": "", "story_title": "week",
    }
