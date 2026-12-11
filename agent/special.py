"""Dated posts that must go out on a given day (holidays), set in config.yaml special_days."""
import anthropic
from pydantic import BaseModel, Field


class Greeting(BaseModel):
    subline: str = Field(description="One warm line under the greeting, max 70 characters")
    caption: str = Field(description="Caption body: a warm, inclusive 2-3 sentence message to the community, "
                                     "then one easy question that invites replies. No hashtags")
    hashtags: list[str] = Field(description="4 hashtags, each starting with #")


def make_greeting(spec: dict, cfg: dict, t) -> dict | None:
    """A holiday greeting post: big greeting over a seasonal photo, short warm caption."""
    r = anthropic.Anthropic().beta.messages.parse(
        model=cfg["claude"]["model"], max_tokens=2000,
        betas=["server-side-fallback-2026-07-01"], fallbacks="default",
        output_config={"effort": "low"},
        system=(f"You write holiday greetings for @{cfg['handle']}, a Canadian business and news page for "
                "professionals and entrepreneurs. Warm, short, inclusive of everyone in Canada, no politics, "
                "no religion-specific claims beyond the holiday's name, no sales language. Do not sign off with or name the page or any brand."),
        messages=[{"role": "user", "content": f"Occasion: {spec['occasion']}, {t.strftime('%A, %B %-d, %Y')}. "
                                              f"Greeting on the image: {spec['title']}. {spec.get('note', '')}"}],
        output_format=Greeting,
    )
    g = r.parsed_output
    if g is None:
        return None
    tags = list(dict.fromkeys(cfg["content"]["hashtags_core"]
                              + [x if x.startswith("#") else f"#{x}" for x in g.hashtags]))[:cfg["content"].get("hashtags_max", 5)]
    return {
        "kind": "greeting",
        "category": "GREETING",
        "name": spec["occasion"],
        "headline": spec["title"],
        "hook": spec["title"],
        "subline": g.subline.strip(),
        "caption": f"{g.caption.strip()}\n\n{' '.join(tags)}"[:2200],
        "photo_queries": spec.get("photo_queries", []),
        "story_title": f"{spec['occasion']} {t.year}",
        "source": "", "link": "",
    }
