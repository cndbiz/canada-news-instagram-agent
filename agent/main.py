"""Entry point. `python -m agent.main tick` runs every 30 minutes on GitHub Actions.

tick: at draft time, collect news and build the whole day (feed posts, Reels, carousels, Stories);
      at each slot time, publish that slot's post once it is approved;
      every run, check for major breaking news.
Commands: tick, draft [day], publish [day], approve <day> <numbers|all>, skip <day> <numbers>,
          comment <day> (reads COMMENT_BODY), whoami, refresh-token.
"""
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from . import history, spotlight, state, stocks
from .collect import collect
from .config import ROOT, env, load_config
from .host import public_url
from .publish import Instagram, publish_carousel, publish_reel, publish_story
from .reel import render_reel
from . import layouts
from .render import render_cta, render_slide, render_spotlight, render_story_frame
from .visuals import find_photo
from .write import pick_and_write, write_breaking, write_weekly

DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


def now(cfg):
    return datetime.now(ZoneInfo(cfg["timezone"]))


def slot_minutes(slot) -> int:
    h, m = str(slot["time"]).split(":")
    return int(h) * 60 + int(m)


def todays_slots(cfg, t):
    special = [dict(s) for s in (cfg.get("special_days") or {}).get(t.strftime("%m-%d"), [])]
    if cfg["schedule"].get("varied"):
        from .planner import plan_day
        slots = plan_day(cfg, t)
        if any(s["kind"] == "history" for s in special):  # the dated history post replaces a random one
            slots = [s for s in slots if s["kind"] != "history"]
        for g in (x for x in special if x["kind"] == "greeting"):  # the greeting is the day's first feed post
            earlier = [x for x in slots if x["kind"] not in ("brief", "recap") and slot_minutes(x) < slot_minutes(g)]
            if earlier:
                first = min(earlier, key=slot_minutes)
                first["time"], g["time"] = g["time"], first["time"]
        return sorted(slots + special, key=slot_minutes)
    return special + [s for s in cfg["schedule"]["slots"] if DAYS[t.weekday()] in s.get("days", DAYS)]


# ---------------------------------------------------------------- building media

def attach_photo(post: dict, cfg: dict, day: str) -> None:
    """Find a free-licence photo once per post and keep it on disk for every render that needs it."""
    if post.get("format") == "story" or post.get("photo_file") is not None:
        return
    if post.get("photo_hit"):  # already found while choosing the spotlight
        hit = post.pop("photo_hit")
    else:
        hit = find_photo(post.get("photo_queries", []), post.get("wiki", ""),
                         person=post["name"] if post.get("subject_kind") == "person" else "")
    if not hit:
        post["photo_file"] = ""
        return
    path = ROOT / "media" / day / f"{post['number']:02d}-photo.jpg"
    path.parent.mkdir(parents=True, exist_ok=True)
    img = hit[0]
    img.thumbnail((1600, 1600))
    img.save(path, "JPEG", quality=88)
    post.update(photo_file=path.relative_to(ROOT).as_posix(), photo_credit=hit[1])


def load_photo(post: dict):
    from PIL import Image
    f = post.get("photo_file")
    if f and (ROOT / f).exists():
        return Image.open(ROOT / f).convert("RGB"), post.get("photo_credit", "")
    return None


def build_media(post: dict, cfg: dict, day: str, recent: list[str]) -> None:
    try:
        _build_media(post, cfg, day, recent)
    finally:
        post.pop("_logo", None)  # an image, not saved in the queue


def _build_media(post: dict, cfg: dict, day: str, recent: list[str]) -> None:
    """Render images / video for a post according to its format."""
    folder = ROOT / "media" / day
    n, fmt = post["number"], post["format"]
    photo = load_photo(post)
    if post.get("stat_value") and fmt != "story":  # stat-led posts get a photo and the brand's logo
        from .covers import ensure_visuals
        photo, post["_logo"] = ensure_visuals(post, cfg, day)
    rel = lambda p: p.relative_to(ROOT).as_posix()

    if fmt == "reel":
        # 4:5 feed design of the same story: the Reel's cover (so the grid matches) and its fallback image
        layout = layouts.choose(post, photo, recent)
        feed = layouts.LAYOUTS[layout](post, cfg, folder / f"{n:02d}-feed.jpg", photo)
        post["fallback_image"] = rel(feed)
        from .covers import reel_cover
        from .reel import grid_cover
        cover = reel_cover(post, cfg, photo) or grid_cover(feed)
        video = render_reel(post, cfg, folder / f"{n:02d}-reel.mp4", photo, cover=cover)
        post.update(video=rel(video), image=rel(video.with_suffix(".jpg")))
    elif fmt == "story":
        post["images"] = [rel(p) for p in post.pop("frames_fn")(folder, n)]
        post["image"] = post["images"][0]
    elif fmt == "carousel" and post.get("kind") in ("history", "greeting"):
        from .covers import build_fact_carousel
        imgs = build_fact_carousel(post, cfg, folder, photo)
        post.update(layout="fact_carousel", image=rel(imgs[0]), images=[rel(p) for p in imgs])
    elif fmt == "single" and post.get("kind") == "greeting":
        from .covers import find_slide_photo, hook_cover
        # pick a photo that passes the fit-and-quality check, not just the first search hit
        for q in post.get("photo_queries", []):
            hit = find_slide_photo(q, [], set(), f"Festive photo for '{post['headline']}'", cfg)
            if hit:
                photo = hit
                break
        out = folder / f"{n:02d}-1.jpg"
        hook_cover(post, cfg, photo, footer="").save(out, "JPEG", quality=92)
        post.update(layout="greeting", image=rel(out))
    else:
        if post.get("style") == "spotlight":
            layout = "spotlight_hero" if photo else "spotlight_card"
            cover = (layouts.spotlight_hero(post, cfg, folder / f"{n:02d}-1.jpg", photo) if photo
                     else render_spotlight(post, cfg, folder / f"{n:02d}-1.jpg"))
        else:
            layout = layouts.choose(post, photo, recent)
            cover = layouts.LAYOUTS[layout](post, cfg, folder / f"{n:02d}-1.jpg", photo)
        post["layout"] = layout
        recent.append(layout)
        if fmt == "carousel":
            slides = post.get("slides") or []
            imgs = [cover] + [render_slide(s, i + 2, len(slides) + 2, post, cfg, folder / f"{n:02d}-{i + 2}.jpg")
                              for i, s in enumerate(slides)]
            imgs.append(render_cta(post, cfg, folder / f"{n:02d}-{len(imgs) + 1}.jpg"))
            post.update(image=rel(cover), images=[rel(p) for p in imgs])
        else:
            post["image"] = rel(cover)


def brief_story(news: list[dict], spots: list[dict], cfg, t):
    def frames(folder, n):
        date = t.strftime("%A, %B %-d")
        out = [render_story_frame("cover", "Morning Brief", [date],
                                  cfg, folder / f"{n:02d}-1.jpg", kicker="")]
        for i, p in enumerate(news[:3]):
            out.append(render_story_frame("item", p.get("hook") or p["headline"],
                                          [p["headline"] if p.get("hook") else p["subline"]],
                                          cfg, folder / f"{n:02d}-{i + 2}.jpg", kicker="",
                                          footer="Full story on our feed today", photo=load_photo(p)))
        return out
    return {"category": "MORNING BRIEF", "headline": "Morning Brief (Story)", "subline": "", "caption": "",
            "source": "", "link": "", "story_title": "brief", "frames_fn": frames}


def _label(p: dict) -> str:
    return f"{'History' if p.get('kind') == 'history' else 'Spotlight'}: {p['name']}"


def recap_story(feed: list[dict], cfg, t):
    def frames(folder, n):
        heads = [_label(p) if p.get("style") == "spotlight" else p["headline"] for p in feed]
        return [render_story_frame("cover", "Today in Canada", [t.strftime("%A, %B %-d")], cfg,
                                   folder / f"{n:02d}-1.jpg", kicker=""),
                render_story_frame("list", "The day's stories", heads[:6], cfg, folder / f"{n:02d}-2.jpg",
                                   kicker="", footer="Tap our profile for the full posts")]
    return {"category": "DAILY RECAP", "headline": "Evening recap (Story)", "subline": "", "caption": "",
            "source": "", "link": "", "story_title": "recap", "frames_fn": frames}


def week_headlines(cfg, t) -> list[str]:
    out = []
    for back in range(7):
        q = state.load_queue((t - timedelta(days=back)).strftime("%Y-%m-%d"))
        for p in (q or {}).get("posts", []):
            if p["format"] != "story" and p.get("status") == "posted" and p.get("story_title") not in ("week",):
                out.append(f"{p['category']}: {p['headline']}. {p.get('subline', '')} ({p.get('source', '')})")
    return out


def draft(cfg, day: str) -> dict:
    if state.load_queue(day):
        print(f"[draft] queue for {day} already exists")
        return state.load_queue(day)
    # plan for the day being drafted (it can be drafted the evening before)
    t = datetime.strptime(day, "%Y-%m-%d").replace(hour=cfg["schedule"]["draft_hour"], tzinfo=ZoneInfo(cfg["timezone"]))
    slots = sorted(todays_slots(cfg, t), key=slot_minutes)
    feed_news = [s for s in slots if s["kind"] == "news"]
    feed_spot = [s for s in slots if s["kind"] == "spotlight"]
    feed_hist = [s for s in slots if s["kind"] == "history" and not s.get("topic")]

    stories = collect(cfg["sources"], cfg["content"]["max_story_age_hours"], state.seen_links())
    news = pick_and_write(stories, len(feed_news), cfg, t.strftime("%A, %B %-d, %Y"))
    in_news = " ".join(f"{p['headline']} {p.get('story_title', '')}" for p in news).lower()
    spots = make_spotlights(len(feed_spot), cfg, stories, avoid=in_news)
    hist = history.make_history(len(feed_hist), cfg) if feed_hist else []
    news_iter, spot_iter, hist_iter = iter(news), iter(spots), iter(hist)
    weekly = write_weekly(week_headlines(cfg, t), cfg) if any(s["kind"] == "weekly" for s in slots) else None

    posts = []
    for s in slots:
        if s["kind"] == "news":
            post = next(news_iter, None)
        elif s["kind"] == "spotlight":
            post = next(spot_iter, None)
        elif s["kind"] == "history" and s.get("topic"):
            post = history.write_history(s["topic"], cfg)
        elif s["kind"] == "history":
            post = next(hist_iter, None)
        elif s["kind"] == "greeting":
            from .special import make_greeting
            post = make_greeting(s, cfg, t)
        elif s["kind"] == "weekly":
            post = weekly
        elif s["kind"] == "brief":
            post = brief_story(news, spots + hist, cfg, t)
        elif s["kind"] == "recap":
            post = recap_story(news + spots + hist, cfg, t)
        else:
            post = None
        if post:
            post.update(slot=s["time"], format=s["format"])
            post.pop("topic", None)
            posts.append(post)

    approved = not cfg["approval"]["required"]
    for i, post in enumerate(posts, 1):
        post["number"] = i
    if cfg.get("tagging", {}).get("enabled", True):
        from . import tags
        try:
            ig = Instagram(env("IG_ACCESS_TOKEN"), cfg["instagram"]["api_version"])
            tags.tag_posts(posts, cfg, ig, env("IG_USER_ID", required=False) or cfg["instagram"]["user_id"])
        except Exception as exc:
            print("[tags] skipped:", str(exc)[:200])
    for post in posts:
        attach_photo(post, cfg, day)
    recent: list[str] = []
    for post in posts:
        build_media(post, cfg, day, recent)
        post["status"] = "approved" if approved else "pending"
    queue = {"day": day, "posts": posts}
    state.save_queue(day, queue)
    schedule_reels(cfg, day, queue)
    state.mark_seen([p["link"] for p in posts if p.get("link") and p.get("style") != "spotlight"])
    print(f"[draft] {len(posts)} drafts saved for {day}")
    write_review(queue, cfg, posts)
    try:
        from .engage import write_comments
        write_comments(stories, cfg, day)
    except Exception as exc:
        print("[engage] skipped:", str(exc)[:200])
    return queue


def make_spotlights(count: int, cfg: dict, stories, avoid: str = "") -> list[dict]:
    out = []
    for subject in spotlight.next_subjects(count + 6):
        if len(out) >= count:
            break
        if subject["name"].split("(")[0].strip().lower() in avoid:
            print(f"[spotlight] {subject['name']} is in today's news; saving for another day")
            continue
        key = subject["name"].split("(")[0].split()[-1].lower()
        context = "\n".join(f"- {s.title} ({s.source})" for s in stories if key in s.title.lower())[:1500]
        hit = None
        if subject["kind"] == "person":  # people always get their photo on the cover
            hit = find_photo([], subject.get("wiki", ""), person=subject["name"])
            if not hit:
                print(f"[spotlight] skipping {subject['name']}: no free photo")
                spotlight.mark_used(subject["name"])
                continue
        post = spotlight.write_spotlight(subject, cfg, context)
        spotlight.mark_used(subject["name"])  # thin ones are skipped next time too
        if post:
            post.update(subject_kind=subject["kind"], photo_hit=hit)
            out.append(post)
    return out


# ---------------------------------------------------------------- breaking news

def log_followers(cfg, day: str) -> None:
    """Once a day: record follower count in state/followers.csv for the growth tracker."""
    path = ROOT / "state" / "followers.csv"
    if path.exists() and day in path.read_text():
        return
    try:
        ig = Instagram(env("IG_ACCESS_TOKEN"), cfg["instagram"]["api_version"])
        info = ig._get(env("IG_USER_ID"), fields="followers_count,media_count")
    except Exception as exc:
        print(f"[followers] failed: {exc}")
        return
    new = not path.exists()
    with path.open("a") as f:
        if new:
            f.write("date,followers,posts\n")
        f.write(f"{day},{info.get('followers_count', '')},{info.get('media_count', '')}\n")
    print(f"[followers] {day}: {info.get('followers_count')}")


def make_stock_post(cfg, day: str, t) -> None:
    """Written after the close so it uses today's numbers; once per weekday."""
    queue = state.load_queue(day) or {"day": day, "posts": []}
    if any(p.get("story_title", "").startswith("stocks-") or p.get("stocks_tried") for p in queue["posts"]):
        return
    headlines = [s.title for s in collect(cfg["sources"], 30, set())]
    post = stocks.write_stock_post(cfg, headlines, t.weekday())
    if not post:
        return
    post.update(number=len(queue["posts"]) + 1, slot=cfg["stocks"].get("time", "16:30"), format="carousel",
                status="approved")
    build_media(post, cfg, day, [])
    queue["posts"].append(post)
    state.save_queue(day, queue)
    print(f"[stocks] {post['stock_mode']}: {post['headline']}")


def check_breaking(cfg, day: str) -> None:
    bcfg = cfg.get("breaking", {})
    if not bcfg.get("enabled"):
        return
    queue = state.load_queue(day) or {"day": day, "posts": []}
    if sum(1 for p in queue["posts"] if p.get("slot") == "breaking") >= bcfg.get("max_per_day", 2):
        return
    stories = collect(bcfg["sources"], bcfg.get("max_age_hours", 3), state.seen_links())
    if not stories:
        return
    already = [p.get("headline", "") for p in queue["posts"]]
    for back in range(1, 4):  # also the last 3 days, so old news is not re-posted as breaking
        old = state.load_queue((now(cfg) - timedelta(days=back)).strftime("%Y-%m-%d"))
        already += [p.get("headline", "") for p in (old or {}).get("posts", [])]
    post = write_breaking(stories, cfg, [a for a in already if a], now(cfg).strftime("%A %B %-d, %Y"))
    state.mark_seen([s.link for s in stories])  # screened; don't re-screen
    if not post:
        print("[breaking] nothing major")
        return
    approved = not cfg["approval"]["required"]
    base = len(queue["posts"])
    post.update(slot="breaking", format="single", number=base + 1, status="approved" if approved else "pending")
    attach_photo(post, cfg, day)
    build_media(post, cfg, day, [])
    t = now(cfg)
    frame = render_story_frame("item", post["headline"], [post["subline"]], cfg,
                               ROOT / "media" / day / f"{base + 2:02d}-1.jpg", kicker="BREAKING",
                               footer="Details on our feed now", photo=load_photo(post))
    story = {"category": "BREAKING", "headline": f"Breaking (Story): {post['headline']}", "subline": "",
             "caption": "", "source": post["source"], "link": "", "story_title": "breaking-story",
             "slot": "breaking", "format": "story", "number": base + 2, "status": post["status"],
             "images": [frame.relative_to(ROOT).as_posix()], "image": frame.relative_to(ROOT).as_posix()}
    queue["posts"] += [post, story]
    state.save_queue(day, queue)
    print(f"[breaking] {post['headline']}")
    write_review(queue, cfg, [post, story], title_note="BREAKING: ")


# ---------------------------------------------------------------- review + approvals

def write_review(queue: dict, cfg: dict, posts: list[dict], title_note: str = "") -> None:
    """Markdown body for the GitHub approval issue."""
    url = lambda rel: _safe_url(rel, cfg)
    if cfg["approval"]["required"]:
        intro = f"Drafts for **{queue['day']}**. Comment `approve all`, `approve 1 3`, or `skip 2`."
    else:
        intro = (f"Today's lineup for **{queue['day']}**. These post automatically at their times. "
                 "To stop one, comment `skip 2` (its number) before it goes out.")
    lines = [title_note + intro, ""]
    for p in posts:
        when = "as soon as approved" if p["slot"] == "breaking" else p["slot"]
        lines.append(f"### {p['number']}. {p['format'].upper()} at {when}: {p['category']}: {p['headline']}")
        for img in p.get("images", [p["image"]]):
            lines.append(f'<img src="{url(img)}" width="220">')
        if p.get("video"):
            lines.append(f"[Watch the Reel]({url(p['video'])})")
        if p.get("caption"):
            lines += ["", "```", p["caption"], "```"]
        if p.get("link"):
            lines.append(f"Story: {p['link']}")
        lines.append("")
    (ROOT / "review.md").write_text("\n".join(lines))


def _safe_url(rel, cfg):
    try:
        return public_url(ROOT / rel, cfg)
    except SystemExit:
        return rel


def set_status(day: str, numbers: list[str], status: str) -> None:
    queue = state.load_queue(day)
    if not queue:
        raise SystemExit(f"No drafts for {day}")
    for p in queue["posts"]:
        if p["status"] != "posted" and ("all" in numbers or str(p["number"]) in numbers):
            if status == "skipped":
                unschedule(p)
            elif p.get("onlypult_id") and p["status"] == "scheduled":
                continue  # already scheduled in Onlypult
            p["status"] = status
    state.save_queue(day, queue)
    print(f"[{status}] {day}: " + ", ".join(f"{p['number']}={p['status']}" for p in queue["posts"]))


# ---------------------------------------------------------------- publishing

def publish(cfg, post: dict) -> str:
    ig = Instagram(env("IG_ACCESS_TOKEN"), cfg["instagram"]["api_version"])
    uid = env("IG_USER_ID", required=False) or ig.me()["user_id"]
    url = lambda rel: public_url(ROOT / rel, cfg)
    fmt = post["format"]
    if fmt == "carousel":
        return publish_carousel(ig, uid, [url(i) for i in post["images"]], post["caption"], tags=post.get("tags"))
    if fmt == "reel" and post.get("onlypult_failed") and post.get("fallback_image"):
        post["posted_as"] = "image (Onlypult Reel failed)"
        return ig.publish_image(uid, url(post["fallback_image"]), post["caption"], tags=post.get("tags"))
    if fmt == "reel" and os.environ.get("ONLYPULT_API_KEY") and cfg.get("onlypult", {}).get("profile_id"):
        # Instagram's API rejects this page's Reels (error 2207085); Onlypult's connection accepts them.
        from . import onlypult
        try:
            pid = onlypult.publish_reel(cfg["onlypult"]["profile_id"], ROOT / post["video"], post["caption"])
            post["posted_as"] = f"Reel via Onlypult ({pid})"
            return _latest_reel_link(ig, uid) or f"onlypult:{pid}"
        except Exception as exc:
            if not post.get("fallback_image"):
                raise
            print(f"[publish] Onlypult Reel #{post['number']} failed, posting it as an image: {str(exc)[:300]}")
            post["posted_as"] = "image (Onlypult Reel failed)"
            return ig.publish_image(uid, url(post["fallback_image"]), post["caption"])
    if fmt == "reel":
        try:
            return publish_reel(ig, uid, ROOT / post["video"], post["caption"], cover_url=url(post["image"]),
                                video_url=url(post["video"]))
        except RuntimeError as exc:
            if not post.get("fallback_image"):
                raise
            print(f"[publish] Reel #{post['number']} rejected, posting it as an image: {str(exc)[:150]}")
            post["posted_as"] = "image (Reel rejected)"
            return ig.publish_image(uid, url(post["fallback_image"]), post["caption"])
    if fmt == "story":
        return ", ".join(publish_story(ig, uid, url(i)) for i in post["images"])
    return ig.publish_image(uid, url(post["image"]), post["caption"], tags=post.get("tags"))


def _latest_reel_link(ig, uid) -> str:
    """Permalink of the newest Reel on the page, if it is from the last 15 minutes."""
    try:
        items = ig._get(f"{uid}/media", fields="permalink,media_product_type,timestamp", limit=5).get("data", [])
        for m in items:
            if m.get("media_product_type") == "REELS":
                ts = datetime.strptime(m["timestamp"], "%Y-%m-%dT%H:%M:%S%z")
                if (datetime.now(ts.tzinfo) - ts).total_seconds() < 900:
                    return m.get("permalink", "")
    except Exception as exc:
        print("[publish] could not look up the Reel link:", str(exc)[:200])
    return ""


def _uploaded(post: dict, cfg) -> bool:
    """Instagram fetches media from the public repo, so files made in this run must be pushed first."""
    import requests
    files = (post.get("images") or [post["image"]]) + ([post["fallback_image"]] if post.get("fallback_image") else []) \
        + ([post["video"]] if post.get("video") else [])
    try:
        return all(requests.head(public_url(ROOT / f, cfg), timeout=15).status_code == 200 for f in files)
    except Exception:
        return False


def schedule_reels(cfg, day: str, queue: dict) -> None:
    """Hand each approved Reel to Onlypult with its exact time, so it goes out on the minute
    (GitHub's scheduler can run an hour or more late)."""
    oc = cfg.get("onlypult", {})
    if not (oc.get("schedule") and oc.get("profile_id") and os.environ.get("ONLYPULT_API_KEY")):
        return
    from . import onlypult
    try:
        tz = ZoneInfo(onlypult.account_tz())
    except Exception as exc:
        print("[onlypult] could not read the account timezone, Reels will post from GitHub:", str(exc)[:200])
        return
    t_now = now(cfg)
    for p in queue["posts"]:
        if p["format"] != "reel" or p["status"] != "approved" or p.get("onlypult_id") or p["slot"] == "breaking":
            continue
        h, m = map(int, p["slot"].split(":"))
        when = datetime.strptime(day, "%Y-%m-%d").replace(hour=h, minute=m, tzinfo=ZoneInfo(cfg["timezone"]))
        if when <= t_now + timedelta(minutes=10):
            continue  # too close: the normal publish step handles it
        try:
            d = onlypult.create_reel(oc["profile_id"], ROOT / p["video"], p["caption"],
                                     publish_at=when.astimezone(tz).strftime("%Y-%m-%d %H:%M"))
            p.update(onlypult_id=d["id"], status="scheduled")
            print(f"[onlypult] #{p['number']} scheduled for {p['slot']} ({d['id']})")
        except Exception as exc:
            print(f"[onlypult] #{p['number']} not scheduled, will post from GitHub: {str(exc)[:200]}")
        state.save_queue(day, queue)


def unschedule(post: dict) -> None:
    if post.get("onlypult_id") and post.get("status") == "scheduled":
        from . import onlypult
        onlypult.delete_post(post["onlypult_id"])
        print(f"[onlypult] #{post['number']} removed from the Onlypult schedule")
        post.pop("onlypult_id")


def check_scheduled(cfg, day: str, t) -> None:
    """Record the outcome of Reels that Onlypult was due to publish; post the image fallback on failure."""
    queue = state.load_queue(day)
    if not queue:
        return
    from . import onlypult
    minutes = t.hour * 60 + t.minute
    for p in queue["posts"]:
        if p["status"] != "scheduled" or slot_minutes({"time": p["slot"]}) + 3 > minutes:
            continue
        try:
            op = onlypult.get_post(p["onlypult_id"])
        except Exception as exc:
            print(f"[onlypult] #{p['number']} status check failed: {str(exc)[:200]}")
            continue
        if op.get("status") == "published":
            ig = Instagram(env("IG_ACCESS_TOKEN"), cfg["instagram"]["api_version"])
            link = _reel_link_near(ig, env("IG_USER_ID"), day, p["slot"], cfg) or f"onlypult:{p['onlypult_id']}"
            p.update(status="posted", permalink=link, posted_at=t.isoformat(), posted_as="Reel via Onlypult (scheduled)")
            print(f"[publish] #{p['number']} reel (Onlypult, on schedule): {link}")
        elif op.get("status") == "failed":
            print(f"[onlypult] #{p['number']} failed in Onlypult: {op.get('error_code')} {op.get('error')}")
            p["error"] = f"Onlypult: {op.get('error_code')} {op.get('error')}"[:500]
            p.update(status="approved", onlypult_failed=True)  # publish_due posts the image fallback
        elif slot_minutes({"time": p["slot"]}) + 120 < minutes:
            print(f"[onlypult] #{p['number']} still {op.get('status')} two hours after its time")
        state.save_queue(day, queue)


def _reel_link_near(ig, uid, day, slot, cfg) -> str:
    try:
        h, m = map(int, slot.split(":"))
        when = datetime.strptime(day, "%Y-%m-%d").replace(hour=h, minute=m, tzinfo=ZoneInfo(cfg["timezone"]))
        items = ig._get(f"{uid}/media", fields="permalink,media_product_type,timestamp", limit=10).get("data", [])
        best = min((x for x in items if x.get("media_product_type") == "REELS"),
                   key=lambda x: abs((datetime.strptime(x["timestamp"], "%Y-%m-%dT%H:%M:%S%z") - when).total_seconds()),
                   default=None)
        if best and abs((datetime.strptime(best["timestamp"], "%Y-%m-%dT%H:%M:%S%z") - when).total_seconds()) < 1800:
            return best.get("permalink", "")
    except Exception as exc:
        print("[publish] could not look up the Reel link:", str(exc)[:200])
    return ""


def publish_due(cfg, day: str, t) -> None:
    queue = state.load_queue(day)
    if not queue:
        return
    minutes = t.hour * 60 + t.minute
    for post in queue["posts"]:
        if post["status"] != "approved":
            continue
        due = post["slot"] == "breaking" or slot_minutes({"time": post["slot"]}) <= minutes
        if not due:
            continue
        if not _uploaded(post, cfg):
            print(f"[publish] #{post['number']} waiting for its media to reach GitHub")
            continue
        try:
            link = publish(cfg, post)
            post.update(status="posted", permalink=link, posted_at=now(cfg).isoformat())
            print(f"[publish] #{post['number']} {post['format']}: {link}")
        except Exception as exc:
            post["error"] = str(exc)[:500]
            print(f"[publish] #{post['number']} failed: {exc}")
        state.save_queue(day, queue)


def tick(cfg) -> None:
    t = now(cfg)
    day = t.strftime("%Y-%m-%d")
    if t.hour >= cfg["schedule"]["draft_hour"] and not state.load_queue(day):
        draft(cfg, day)
    last_file = ROOT / "state" / "last_breaking_check.txt"
    last = datetime.fromisoformat(last_file.read_text().strip()) if last_file.exists() else None
    if 6 <= t.hour < 23 and (last is None or (t - last).total_seconds() >= 55 * 60):
        last_file.write_text(t.isoformat())  # hourly: each check is one Claude call
        check_breaking(cfg, day)
    if t.hour >= 22:
        log_followers(cfg, day)
    scfg = cfg.get("stocks", {})
    if scfg.get("enabled") and DAYS[t.weekday()] in scfg.get("days", DAYS[:5]) and 16 * 60 + 20 <= t.hour * 60 + t.minute < 19 * 60:
        make_stock_post(cfg, day, t)
    if os.environ.get("ONLYPULT_API_KEY"):
        check_scheduled(cfg, day, t)
    publish_due(cfg, day, t)
    if t.weekday() == 0 and t.hour == cfg["schedule"]["draft_hour"] and t.minute < 30 \
            and os.environ.get("IG_ACCESS_TOKEN"):
        try:  # keep the 60-day token alive
            Instagram(os.environ["IG_ACCESS_TOKEN"], cfg["instagram"]["api_version"]).refresh_token()
            print("[token] refreshed")
        except Exception as exc:
            print(f"[token] refresh failed: {exc}")


def main(argv: list[str]) -> None:
    cfg = load_config()
    if cfg["instagram"].get("user_id") and not os.environ.get("IG_USER_ID"):
        os.environ["IG_USER_ID"] = str(cfg["instagram"]["user_id"])
    cmd = argv[0] if argv else "tick"
    t = now(cfg)
    today = t.strftime("%Y-%m-%d")
    if cmd == "tick":
        tick(cfg)
    elif cmd == "redraft":  # throw away a day's unposted drafts and build them again
        import shutil
        day = argv[1] if len(argv) > 1 else today
        q = state.load_queue(day)
        if q and any(p["status"] == "posted" for p in q["posts"]):
            raise SystemExit("Some posts for this day are already published; not redrafting")
        (state.QUEUE_DIR / f"{day}.json").unlink(missing_ok=True)
        shutil.rmtree(ROOT / "media" / day, ignore_errors=True)
        draft(cfg, day)
    elif cmd == "redo":  # redo <day> <n>: find a fresh photo, rebuild media and queue it to post again
        day, num = argv[1], int(argv[2])
        q = state.load_queue(day)
        p = next(x for x in q["posts"] if x["number"] == num)
        p.pop("photo_file", None)
        if "keep" not in argv[3:]:
            p.pop("subjects", None)
        if p.get("style") == "spotlight" and p.get("category") == "CANADIAN ICON":
            p["subject_kind"] = "person"
        if not p.get("stat_value"):  # stat posts find their brand photo in build_media
            attach_photo(p, cfg, day)
        build_media(p, cfg, day, [])
        # its slot time has passed, so the next publish step posts it (keeping the slot avoids the BREAKING look)
        p.update(status="pending" if "hold" in argv[3:] else "approved", old_permalink=p.pop("permalink", ""))
        state.save_queue(day, q)
        print(f"[redo] #{num} rebuilt: {p.get('photo_credit')} layout={p.get('layout')}")
    elif cmd == "preview-stocks":  # write + render today's stocks post to media/preview (not queued)
        headlines = [s.title for s in collect(cfg["sources"], 30, set())]
        post = stocks.write_stock_post(cfg, headlines, int(argv[1]) if len(argv) > 1 else t.weekday())
        if post:
            post.update(format="carousel", number=2)
            build_media(post, cfg, "preview", [])
            print(json.dumps({k: post[k] for k in ("stock_mode", "headline", "stat_value", "slides", "caption", "images")}, indent=1))
    elif cmd == "token-info":  # type, expiry and permissions of IG_ACCESS_TOKEN (never prints the token)
        ig = Instagram(env("IG_ACCESS_TOKEN"), cfg["instagram"]["api_version"])
        tok = env("IG_ACCESS_TOKEN")
        try:
            d = ig._get("debug_token", input_token=tok).get("data", {})
            print("[token-info]", {k: d.get(k) for k in ("type", "app_id", "application", "expires_at",
                                                           "data_access_expires_at", "is_valid", "scopes")})
        except Exception as exc:
            print("[token-info] debug_token failed:", str(exc)[:300])
        try:
            print("[token-info] me:", ig._get("me", fields="id,name"))
        except Exception as exc:
            print("[token-info] me failed:", str(exc)[:300])
    elif cmd == "onlypult-spec":  # save the public API spec into the repo for reference
        import requests
        (ROOT / "state" / "onlypult-openapi.yaml").write_text(requests.get("https://onlypult.com/dev/openapi.yaml", timeout=30).text)
    elif cmd == "onlypult-draft-test":  # onlypult-draft-test <day> <n>: create that reel as an Onlypult DRAFT, then delete it
        from . import onlypult
        day, num = argv[1], int(argv[2])
        p = next(x for x in state.load_queue(day)["posts"] if x["number"] == num)
        # Remove only the earlier test draft of this same reel (same caption), never other drafts.
        for old in onlypult.list_posts(status="draft", profile_id=cfg["onlypult"]["profile_id"]):
            if (old.get("content") or "").strip() == p["caption"].strip():
                print("[onlypult] removing earlier test draft of this reel", old.get("id"))
                onlypult.delete_post(old["id"])
        d = onlypult.create_reel(cfg["onlypult"]["profile_id"], ROOT / p["video"], p["caption"], draft=True)
        print("[onlypult] draft created:", {k: d.get(k) for k in ("id", "status", "is_reels", "media", "error", "error_code")})
        time.sleep(30)
        g = onlypult.get_post(d["id"])
        print("[onlypult] draft after 30s:", {k: g.get(k) for k in ("id", "status", "is_reels", "media", "error", "error_code")})
        if "keep" not in argv[3:]:
            onlypult.delete_post(d["id"])
            print("[onlypult] draft deleted")
    elif cmd == "tags-test":  # tags-test <day> | tags-test @h1,@h2 : show verified tags, change nothing
        from . import tags
        ig = Instagram(env("IG_ACCESS_TOKEN"), cfg["instagram"]["api_version"])
        uid = env("IG_USER_ID", required=False) or cfg["instagram"]["user_id"]
        if argv[1].startswith("@"):
            for h in argv[1].split(","):
                print("[tags-test]", h, tags.lookup(ig, uid, h))
        else:
            posts = [dict(p) for p in state.load_queue(argv[1])["posts"]]
            tags.tag_posts(posts, cfg, ig, uid)
            for p in posts:
                if p.get("tags"):
                    print(f"[tags-test] #{p['number']} {p.get('headline')}: {p['tags']}\n{p['caption'][:600]}\n")
    elif cmd == "onlypult-schedule-test":  # schedule a test Reel 2 days out, read it back, then delete it
        from . import onlypult
        tz = onlypult.account_tz()
        p = next(x for x in state.load_queue(argv[1])["posts"] if x["number"] == int(argv[2]))
        when = (datetime.now(ZoneInfo(tz)) + timedelta(days=2)).strftime("%Y-%m-%d %H:%M")
        d = onlypult.create_reel(cfg["onlypult"]["profile_id"], ROOT / p["video"], p["caption"], publish_at=when)
        g = onlypult.get_post(d["id"])
        print("[onlypult] account tz", tz, "scheduled test:", {k: g.get(k) for k in ("id", "status", "publish_at", "is_reels")})
        onlypult.delete_post(d["id"])
        print("[onlypult] test removed")
    elif cmd == "insights":  # reach, views, saves and shares of recent posts, by format
        ig = Instagram(env("IG_ACCESS_TOKEN"), cfg["instagram"]["api_version"])
        uid = env("IG_USER_ID")
        items = ig._get(f"{uid}/media", fields="id,timestamp,media_type,media_product_type,like_count,comments_count,permalink,caption",
                        limit=60).get("data", [])
        rows = []
        for m in items:
            try:
                ins = ig._get(f"{m['id']}/insights", metric="reach,views,saved,shares,total_interactions").get("data", [])
                vals = {x["name"]: (x.get("values") or [{}])[0].get("value", x.get("total_value", {}).get("value")) for x in ins}
            except RuntimeError as exc:
                vals = {"error": str(exc)[:120]}
            kind = m.get("media_product_type") if m.get("media_product_type") == "REELS" else m.get("media_type")
            rows.append((m["timestamp"][:16], kind, vals, m.get("like_count"), m.get("comments_count"),
                         (m.get("caption") or "").split("\n")[0][:60]))
        for r in rows:
            print("[insights]", *r)
        try:
            acct = ig._get(f"{uid}/insights", metric="reach,profile_views,follows_and_unfollows", period="day",
                           metric_type="total_value")
            print("[insights] account", acct)
        except RuntimeError as exc:
            print("[insights] account metrics unavailable:", str(exc)[:200])
    elif cmd == "engage":  # write today's comment list (engage.md -> issue)
        from .engage import write_comments
        write_comments(collect(cfg["sources"], cfg["content"]["max_story_age_hours"], set()), cfg, today)
    elif cmd == "preview-special":  # preview-special 2026-12-24,2026-12-25: render dated posts into media/preview/special
        from .special import make_greeting
        from PIL import Image
        folder = ROOT / "media" / "preview" / "special"
        n = 0
        for d in argv[1].split(","):
            td = datetime.strptime(d, "%Y-%m-%d").replace(hour=8, tzinfo=ZoneInfo(cfg["timezone"]))
            for s_ in (cfg.get("special_days") or {}).get(td.strftime("%m-%d"), []):
                n += 1
                post = history.write_history(s_["topic"], cfg) if s_["kind"] == "history" else make_greeting(s_, cfg, td)
                if not post:
                    print(f"[preview-special] {d} {s_['kind']}: could not be written")
                    continue
                post.update(number=n, format=s_["format"], slot=s_["time"])
                attach_photo(post, cfg, "preview/special")
                build_media(post, cfg, "preview/special", [])
                imgs = [ROOT / i for i in (post.get("images") or [post["image"]])]
                sheet = Image.new("RGB", (min(len(imgs), 4) * 550, ((len(imgs) + 3) // 4) * 700), "white")
                for i, f in enumerate(imgs):
                    sheet.paste(Image.open(f).resize((540, 675)), ((i % 4) * 550, (i // 4) * 700))
                sheet.save(folder / f"sheet-{n}.jpg", quality=85)
                print(f"[preview-special] {d} {s_['kind']}: hook={post.get('hook')!r}\n{post['caption']}\n")
    elif cmd == "repost-reel":  # repost-reel <day> <n>: tag, re-render with the visual cover, post via Onlypult now
        from . import onlypult, tags
        from .covers import reel_cover
        from .reel import grid_cover
        day, num = argv[1], int(argv[2])
        q = state.load_queue(day)
        p = next(x for x in q["posts"] if x["number"] == num)
        ig = Instagram(env("IG_ACCESS_TOKEN"), cfg["instagram"]["api_version"])
        uid = env("IG_USER_ID", required=False) or cfg["instagram"]["user_id"]
        if not p.get("subjects"):
            tags.tag_posts([p], cfg, ig, uid)
        photo = load_photo(p)
        if p.get("stat_value"):
            from .covers import ensure_visuals
            photo, p["_logo"] = ensure_visuals(p, cfg, day)
        cover = reel_cover(p, cfg, photo) or grid_cover(ROOT / p["fallback_image"])
        p.pop("_logo", None)
        render_reel(p, cfg, ROOT / p["video"], photo, cover=cover)
        pid = onlypult.publish_reel(cfg["onlypult"]["profile_id"], ROOT / p["video"], p["caption"])
        p["reel_permalink"] = _latest_reel_link(ig, uid) or f"onlypult:{pid}"
        state.save_queue(day, q)
        print(f"[repost-reel] #{num} subjects={p.get('subjects')} tags={p.get('tags')}: {p['reel_permalink']}")
    elif cmd == "preview-covers":  # preview-covers <day>: render new-style covers for that day's Reels into media/preview
        from . import tags
        from .covers import reel_cover
        from PIL import Image
        posts = [p for p in state.load_queue(argv[1])["posts"] if p["format"] == "reel"]
        for s in tags.suggest(posts, cfg):
            p = next((x for x in posts if x["number"] == s.post), None)
            if p is not None:
                p.setdefault("subjects", []).append({"name": s.name, "kind": s.kind, "wiki": s.wikipedia})
        tiles = []
        for p in posts:
            print("[preview-covers]", p["number"], p.get("subjects"))
            c = reel_cover(p, cfg, load_photo(p))
            if c is not None:
                tiles.append(c.crop((0, 240, 1080, 1680)).resize((540, 720)))
        sheet = Image.new("RGB", (len(tiles) * 550, 720), "white")
        for i, t_ in enumerate(tiles):
            sheet.paste(t_, (i * 550, 0))
        (ROOT / "media" / "preview").mkdir(parents=True, exist_ok=True)
        sheet.save(ROOT / "media" / "preview" / f"covers-{argv[1]}.jpg", quality=88)
    elif cmd == "onlypult-probe":
        from . import onlypult
        onlypult.probe()
    elif cmd == "followers":
        log_followers(cfg, today)
    elif cmd == "reel-test":  # reel-test <day> <n>: publish that post's video as a Reel, no image fallback
        day, num = argv[1], int(argv[2])
        q = state.load_queue(day)
        p = next(x for x in q["posts"] if x["number"] == num)
        ig = Instagram(env("IG_ACCESS_TOKEN"), cfg["instagram"]["api_version"])
        caption = p["headline"] if "short" in argv[3:] else p["caption"]
        link = publish_reel(ig, env("IG_USER_ID"), ROOT / p["video"], caption,
                            cover_url=public_url(ROOT / p["image"], cfg), video_url=public_url(ROOT / p["video"], cfg))
        p["reel_permalink"] = link
        state.save_queue(day, q)
        print(f"[reel-test] REEL POSTED: {link}")
    elif cmd == "reel-variants":  # reel-variants <day> <n>: try re-encodes until Instagram accepts one
        import subprocess
        from .publish import _publish_reel_once
        day, num = argv[1], int(argv[2])
        q = state.load_queue(day)
        p = next(x for x in q["posts"] if x["number"] == num)
        src = ROOT / p["video"]
        ig = Instagram(env("IG_ACCESS_TOKEN"), cfg["instagram"]["api_version"])
        uid = env("IG_USER_ID")
        base = ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", "30", "-g", "60", "-movflags", "+faststart",
                "-use_editlist", "0"]
        variants = {
            "no_audio": base + ["-profile:v", "main", "-level", "4.1", "-an"],
            "aac48": base + ["-profile:v", "main", "-level", "4.1", "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "128k"],
            "baseline_no_audio": base + ["-profile:v", "baseline", "-level", "4.0", "-an"],
        }
        for name, args in variants.items():
            out = src.with_name(src.stem + f"-{name}.mp4")
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), *args, str(out)], check=True)
            try:
                link = _publish_reel_once(ig, uid, out, p["caption"], public_url(ROOT / p["image"], cfg))
                p.update(status="posted", permalink=link, posted_at=now(cfg).isoformat(), reel_variant=name)
                state.save_queue(day, q)
                print(f"[reel-variants] {name} WORKED: {link}")
                break
            except RuntimeError as exc:
                print(f"[reel-variants] {name} failed: {str(exc)[:160]}")
    elif cmd == "photo-test":  # photo-test "Name" ["Name" ...]: which people have a usable free photo
        for name in [n.strip() for n in " ".join(argv[1:]).split(",") if n.strip()]:
            hit = find_photo([], name, person=name)
            print(f"[photo-test] {name}: {hit[1] if hit else 'NONE'} {hit[0].size if hit else ''}")
    elif cmd == "preview-history":  # write + render one history carousel to media/preview (not queued)
        post = history.write_history(history.next_topics(1)[0], cfg)
        post.update(format="carousel", number=1)
        attach_photo(post, cfg, "preview")
        build_media(post, cfg, "preview", [])
        print(json.dumps({k: post[k] for k in ("name", "hook", "headline", "images", "caption")}, indent=2))
    elif cmd == "onlypult-now":  # onlypult-now <day> <n>: send that post's video live as a Reel via Onlypult (no fallback)
        from . import onlypult
        day, num = argv[1], int(argv[2])
        q = state.load_queue(day)
        p = next(x for x in q["posts"] if x["number"] == num)
        pid = onlypult.publish_reel(cfg["onlypult"]["profile_id"], ROOT / p["video"], p["caption"])
        ig = Instagram(env("IG_ACCESS_TOKEN"), cfg["instagram"]["api_version"])
        link = _latest_reel_link(ig, env("IG_USER_ID")) or f"onlypult:{pid}"
        p["reel_permalink"] = link
        state.save_queue(day, q)
        print(f"[onlypult-now] #{num}: {link}")
    elif cmd == "publish-now":  # publish one approved post immediately: publish-now <day> <number>
        day, num = argv[1], int(argv[2])
        q = state.load_queue(day)
        post = next(p for p in q["posts"] if p["number"] == num)
        if post["status"] != "approved":
            raise SystemExit(f"Post {num} is {post['status']}, not approved")
        link = publish(cfg, post)
        post.update(status="posted", permalink=link, posted_at=now(cfg).isoformat())
        state.save_queue(day, q)
        print(f"[publish-now] #{num}: {link}")
    elif cmd in ("rerender-reels", "rerender"):  # rebuild media (and tidy captions) for unposted posts
        day = argv[1] if len(argv) > 1 else today
        q = state.load_queue(day)
        recent: list[str] = []
        for p in q["posts"]:
            if p["status"] == "posted" or p["format"] == "story":
                continue
            if cmd == "rerender-reels" and p["format"] != "reel":
                continue
            p["caption"] = re.sub(r"Source: ([^\n]*?)\. Summary written by[^\n]*\n\n", r"Source: \1.\n\n", p["caption"])
            p["caption"] = p["caption"].replace("Source: Wikipedia and public records. ", "")
            build_media(p, cfg, day, recent)
        state.save_queue(day, q)
        print("[rerender] media rebuilt")
    elif cmd == "draft":
        draft(cfg, argv[1] if len(argv) > 1 else today)
    elif cmd == "publish":
        publish_due(cfg, argv[1] if len(argv) > 1 else today, t)
    elif cmd in ("approve", "skip"):
        set_status(argv[1], argv[2:] or ["all"], "approved" if cmd == "approve" else "skipped")
    elif cmd == "comment":
        body = os.environ.get("COMMENT_BODY", "").lower()
        for verb, status in (("approve", "approved"), ("skip", "skipped")):
            m = re.search(rf"\b{verb}\b([\s\d,]*|\s+all)", body)
            if m:
                set_status(argv[1], re.findall(r"\d+|all", m.group(1)) or ["all"], status)
    elif cmd == "whoami":
        print(Instagram(env("IG_ACCESS_TOKEN"), cfg["instagram"]["api_version"]).me())
    elif cmd == "refresh-token":
        print(Instagram(env("IG_ACCESS_TOKEN"), cfg["instagram"]["api_version"]).refresh_token())
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
