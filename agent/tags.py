"""Tag the brands and famous people a post features, using only handles Instagram confirms.

Claude suggests candidate handles; each one is looked up with Instagram's business_discovery
(works for business and creator accounts, which nearly all brands and public figures use).
A handle is used only if the account exists, its name matches the subject and it has a real
following. Results are cached in state/ig_handles.json.
"""
import json
import re
import unicodedata
from datetime import date

import anthropic
from pydantic import BaseModel, Field

from .config import ROOT

CACHE = ROOT / "state" / "ig_handles.json"
MIN_FOLLOWERS = 5000
FAN = re.compile(r"fan|daily|updates|unofficial|archive|tribute|parody|news|lovers|addict")


class Subject(BaseModel):
    post: int = Field(description="The post number")
    name: str = Field(description="Exact name of the brand, company or famous person")
    handles: list[str] = Field(description="1 to 3 likely official Instagram usernames, most likely first, without @")


class Subjects(BaseModel):
    subjects: list[Subject]


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]", "", s)


def _cache() -> dict:
    return json.loads(CACHE.read_text()) if CACHE.exists() else {}


def lookup(ig, uid: str, handle: str) -> dict | None:
    handle = handle.strip().lstrip("@").lower()
    if not re.fullmatch(r"[a-z0-9._]{1,30}", handle):
        return None
    cache = _cache()
    if handle in cache:
        return cache[handle]
    try:
        d = ig._get(uid, fields=f"business_discovery.username({handle}){{username,name,followers_count}}")
        info = d.get("business_discovery") or {}
        hit = {"username": info.get("username", handle), "name": info.get("name") or "",
               "followers": info.get("followers_count") or 0}
    except RuntimeError as exc:
        print(f"[tags] @{handle}: not found or not a business/creator account ({str(exc)[:120]})")
        hit = {"username": handle, "name": "", "followers": 0, "missing": True}
    hit["checked"] = date.today().isoformat()
    cache[handle] = hit
    CACHE.write_text(json.dumps(cache, indent=1, sort_keys=True))
    return hit


def matches(name: str, hit: dict) -> bool:
    if not hit or hit.get("missing") or hit.get("followers", 0) < MIN_FOLLOWERS:
        return False
    subject = _norm(name.split("(")[0])
    words = [w for w in re.split(r"\W+", name.split("(")[0].lower()) if len(w) > 2]
    ig_name, ig_user = _norm(hit.get("name", "")), _norm(hit.get("username", ""))
    if FAN.search(f"{hit.get('name', '')} {hit.get('username', '')}".lower()):
        return False  # fan pages, news/update accounts
    if len(words) <= 1:  # one-word names (Drake, Shopify): the account must carry exactly that name
        return subject in (ig_name, ig_user) or ig_user in (subject + "official", "official" + subject)
    if subject and (subject in ig_name or subject in ig_user or (ig_name and ig_name in subject)):
        return True
    # people: first and last name both present in the account's name or username
    return len(words) >= 2 and all(_norm(w) in ig_name + ig_user for w in words[:1] + words[-1:])


def verify(ig, uid: str, name: str, handles: list[str]) -> str:
    for h in handles[:3]:
        hit = lookup(ig, uid, h)
        if matches(name, hit):
            return hit["username"]
        if hit and not hit.get("missing"):
            print(f"[tags] @{h} rejected for {name}: name {hit.get('name')!r}, {hit.get('followers')} followers")
    return ""


def suggest(posts: list[dict], cfg: dict) -> list[Subject]:
    listing = "\n".join(f"[{p['number']}] {p.get('headline', '')}\n    {p.get('caption', '')[:400]}" for p in posts)
    r = anthropic.Anthropic().beta.messages.parse(
        model=cfg["claude"]["model"], max_tokens=4000,
        betas=["server-side-fallback-2026-07-01"], fallbacks="default",
        output_config={"effort": "low"},
        system=("You find which brands, companies and famous people (celebrities, athletes, artists, business "
                "leaders) a post is centrally about, so the page can tag their official Instagram account. "
                "Skip politicians, governments, public institutions, regulators and news outlets. Skip anyone "
                "only mentioned in passing. At most 2 subjects per post. Give the official account username "
                "as you best know it; it will be checked against Instagram before use."),
        messages=[{"role": "user", "content": f"Posts:\n\n{listing}"}],
        output_format=Subjects,
    )
    return r.parsed_output.subjects


def tag_posts(posts: list[dict], cfg: dict, ig, uid: str) -> None:
    """Adds verified handles to each post (post['tags']) and mentions them in the caption."""
    feed = [p for p in posts if p.get("format") != "story" and p.get("caption")]
    if not feed:
        return
    try:
        subjects = suggest(feed, cfg)
    except Exception as exc:
        print("[tags] suggestion failed, posting without tags:", str(exc)[:200])
        return
    by_num = {p["number"]: p for p in feed}
    for s in subjects:
        p = by_num.get(s.post)
        if not p:
            continue
        handle = verify(ig, uid, s.name, s.handles)
        if handle and handle not in p.setdefault("tags", []) and handle != cfg["handle"]:
            p["tags"].append(handle)
            print(f"[tags] #{p['number']} {s.name} -> @{handle}")
    for p in feed:
        if p.get("tags"):
            add_mentions(p)


def add_mentions(p: dict) -> None:
    """Put the @mentions at the end of the caption text, before the source line and hashtags."""
    line = " ".join(f"@{h}" for h in p["tags"])
    cap = p["caption"]
    if line in cap:
        return
    for marker in ("\n\nSource:", "\n\n#"):
        i = cap.find(marker)
        if i != -1:
            p["caption"] = f"{cap[:i]}\n\n{line}{cap[i:]}"
            return
    p["caption"] = f"{cap}\n\n{line}"
