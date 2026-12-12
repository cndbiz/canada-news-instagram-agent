"""Daily comment list for the person to post by hand on bigger Canadian pages.

Instagram's API can't comment on other accounts, and automating the app breaks its rules, so the
agent only drafts: for today's stories from big outlets it names the outlet's verified Instagram
account and writes one thoughtful comment to paste under that outlet's post on the story.
"""
import anthropic
from pydantic import BaseModel, Field

from .config import ROOT


class Comment(BaseModel):
    story: int = Field(description="Index of the story")
    comment: str = Field(description="The comment: 1 to 2 sentences, max 220 characters")


class Comments(BaseModel):
    comments: list[Comment]


SYSTEM = """You write Instagram comments for the owner of @{handle}, a Canadian business and news page, \
to post by hand under big Canadian outlets' posts. The aim is to be noticed by their audience for being \
genuinely insightful, so people click through to the page.

Each comment: 1 to 2 sentences, specific to the story, adds something (a practical effect for businesses \
or households, a sharp question, a relevant number from the story). Conversational, no hashtags, no emojis \
beyond one at most, never self-promotion or "check out our page", never a generic "Great post!". \
Strictly neutral on politics: no opinions on parties or politicians, no loaded words. Only use facts from \
the story text."""


def outlet_handles() -> dict[str, str]:
    """Source-name prefix -> verified Instagram handle (Wikidata's official account for the outlet)."""
    import json
    import yaml
    from .tags import wikidata_handles
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text())
    cache = ROOT / "state" / "outlet_handles.json"
    known = json.loads(cache.read_text()) if cache.exists() else {}
    for o in cfg.get("engagement", {}).get("outlets", []):
        if o["source"] in known:
            continue
        try:
            _, handles = wikidata_handles(o["wiki"])
        except Exception:
            handles = []
        if handles:
            known[o["source"]] = handles[0]
    cache.write_text(json.dumps(known, indent=1))
    return known


def write_comments(stories, cfg: dict, day: str) -> None:
    handles = outlet_handles()
    picks = []
    for s in stories:
        h = next((v for k, v in handles.items() if s.source.startswith(k)), None)
        if h and not any(p[0].title == s.title for p in picks):
            picks.append((s, h))
    picks = picks[: cfg.get("engagement", {}).get("per_day", 8) + 4]
    if not picks:
        print("[engage] no stories from listed outlets today")
        return
    listing = "\n".join(f"[{i}] {s.title} ({s.source})\n    {s.summary[:400]}" for i, (s, _) in enumerate(picks))
    r = anthropic.Anthropic().beta.messages.parse(
        model=cfg["claude"]["model"], max_tokens=4000,
        betas=["server-side-fallback-2026-07-01"], fallbacks="default",
        output_config={"effort": "medium"},
        system=SYSTEM.format(handle=cfg["handle"]),
        messages=[{"role": "user", "content": f"Today's stories:\n\n{listing}\n\nWrite one comment for each of the "
                                              f"{cfg.get('engagement', {}).get('per_day', 8)} stories most likely to "
                                              "get engagement (skip tragedies and crime)."}],
        output_format=Comments,
    )
    out = r.parsed_output.comments if r.parsed_output else []
    lines = [f"Comments to post by hand today ({day}). For each one: open the account, find its post on the story "
             "(usually from the last day), and paste the comment. Five minutes, ideally before noon.", ""]
    for i, c in enumerate(out, 1):
        if not 0 <= c.story < len(picks):
            continue
        s, h = picks[c.story]
        lines += [f"### {i}. @{h}", f"[Open @{h}](https://www.instagram.com/{h}/) · their story: *{s.title}*", "",
                  "```", c.comment.strip(), "```", ""]
    (ROOT / "engage.md").write_text("\n".join(lines))
    print(f"[engage] {len(out)} comments written")
