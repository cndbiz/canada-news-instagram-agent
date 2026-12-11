"""Visual Reel covers: a big photo or the brand's logo, plus the hook in large type.

The profile grid shows the middle 3:4 of a Reel cover (y 240-1680 of 1080x1920), so everything
that matters sits inside that window.
"""
import io
import re
from pathlib import Path

import requests
from PIL import Image, ImageDraw, ImageStat

from .config import ROOT
from .render import _cover, _font, _hex, _wrap, draw_leaf

W, H = 1080, 1920
TOP, BOTTOM = 240, 1680  # visible on the grid
PAD = 80


def _commons_logo(name: str) -> str:
    from .visuals import UA
    key = re.sub(r"[^a-z0-9]", "", name.split("(")[0].lower())
    r = requests.get("https://commons.wikimedia.org/w/api.php", headers=UA, timeout=20, params={
        "action": "query", "list": "search", "srnamespace": 6, "srsearch": f'"{name.split("(")[0].strip()}" logo',
        "srlimit": 15, "format": "json"}).json()
    for hit in r.get("query", {}).get("search", []):
        title = hit["title"]
        if key and key in re.sub(r"[^a-z0-9]", "", title.lower()) and "logo" in title.lower():
            return title.split(":", 1)[1]
    return ""


def logo_for(wiki_title: str, name: str = "") -> Image.Image | None:
    """The brand's logo from Wikidata (property P154, hosted on Wikimedia Commons)."""
    from .visuals import UA
    if not wiki_title:
        return None
    try:
        r = requests.get("https://en.wikipedia.org/w/api.php", headers=UA, timeout=20, params={
            "action": "query", "prop": "pageprops", "titles": wiki_title, "redirects": 1, "format": "json"}).json()
        page = next(iter(r.get("query", {}).get("pages", {}).values()), {})
        qid = page.get("pageprops", {}).get("wikibase_item")
        if not qid:
            return None
        cache = ROOT / "media" / "logos" / f"{qid}.png"
        if cache.exists():
            return Image.open(cache).convert("RGBA")
        c = requests.get("https://www.wikidata.org/w/api.php", headers=UA, timeout=20, params={
            "action": "wbgetclaims", "entity": qid, "property": "P154", "format": "json"}).json()
        claims = [x for x in c.get("claims", {}).get("P154", []) if x.get("rank") != "deprecated"
                  and not x.get("qualifiers", {}).get("P582")]
        claims.sort(key=lambda x: x.get("rank") != "preferred")
        if claims:
            fname = claims[0]["mainsnak"]["datavalue"]["value"]
        else:  # no logo on Wikidata: a Commons file named "<brand> ... logo"
            fname = _commons_logo(name or page.get("title", wiki_title))
            if not fname:
                print(f"[cover] no logo on record for {wiki_title}")
                return None
        img = requests.get(f"https://commons.wikimedia.org/wiki/Special:FilePath/{fname}", headers=UA,
                           params={"width": 900}, timeout=30)
        img.raise_for_status()
        logo = Image.open(io.BytesIO(img.content)).convert("RGBA")
        bbox = logo.getbbox()  # trim empty margins
        if bbox:
            logo = logo.crop(bbox)
        cache.parent.mkdir(parents=True, exist_ok=True)
        logo.save(cache)
        print(f"[cover] logo for {wiki_title}: {fname}")
        return logo
    except Exception as exc:
        print(f"[cover] no logo for {wiki_title}: {str(exc)[:150]}")
        return None


def _is_light(img: Image.Image) -> bool:
    """True if the logo's visible pixels are mostly light (needs a dark background)."""
    alpha = img.getchannel("A")
    if alpha.getextrema()[0] == 255:  # opaque logo (own background): judge its edges
        return ImageStat.Stat(img.convert("L")).mean[0] > 200
    rgb = Image.new("RGB", img.size, (0, 0, 0))
    rgb.paste(img, mask=alpha)
    stat = ImageStat.Stat(rgb.convert("L"), mask=alpha.point(lambda a: 255 if a > 128 else 0))
    return stat.mean[0] > 190


def _hook_block(d, text, color, top, bottom, max_size=132, min_size=72):
    """Wrap and size the hook to fill between top and bottom; returns (font, lines, line height)."""
    size = max_size
    while True:
        f = _font("InterDisplay-Black.otf", size)
        lines = _wrap(d, text, f, W - 2 * PAD)
        lh = int(size * 1.08)
        if (len(lines) * lh <= bottom - top and len(lines) <= 4) or size <= min_size:
            return f, lines, lh
        size -= 6


def logo_cover(post: dict, cfg: dict, logo: Image.Image) -> Image.Image:
    b = cfg["brand"]
    red, dark = _hex(b["primary"]), _hex(b["dark"])
    light_logo = _is_light(logo)
    bg, ink = ((28, 28, 28), (255, 255, 255)) if light_logo else ((246, 243, 238), dark)
    img = Image.new("RGBA", (W, H), bg + (255,))
    leaf = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw_leaf(ImageDraw.Draw(leaf), W * 0.86, TOP + 1080, 900, red + (22,))
    img.alpha_composite(leaf)
    d = ImageDraw.Draw(img)
    # logo: centred in the upper half of the grid window
    box_w, box_h = 840, 460
    s = min(box_w / logo.width, box_h / logo.height)
    lg = logo.resize((max(1, int(logo.width * s)), max(1, int(logo.height * s))), Image.LANCZOS)
    img.paste(lg, ((W - lg.width) // 2, TOP + 120 + (box_h - lg.height) // 2), lg)
    # hook under it
    hook = post.get("hook") or post.get("headline", "")
    top = TOP + 700
    d.rectangle([PAD, top - 50, PAD + 150, top - 36], fill=red)
    f, lines, lh = _hook_block(d, hook, ink, top, BOTTOM - 110)
    for i, line in enumerate(lines):
        d.text((PAD, top + i * lh), line, font=f, fill=ink)
    d.text((PAD, BOTTOM - 80), f"@{cfg['handle']}", font=_font("Inter-Bold.otf", 34), fill=red)
    return img.convert("RGB")


def photo_cover(post: dict, cfg: dict, photo) -> Image.Image:
    b = cfg["brand"]
    red, dark = _hex(b["primary"]), _hex(b["dark"])
    img = _cover(photo[0].convert("RGB"), W, H).convert("RGBA")
    # dark fade behind the text, from the middle of the grid window down
    grad = Image.linear_gradient("L").resize((W, 1060)).point(lambda v: min(255, int(v * 1.15)))
    shade = Image.new("RGBA", (W, 1060), dark + (0,))
    shade.putalpha(grad)
    img.alpha_composite(shade, (0, 700))
    lower = Image.new("RGBA", (W, H - 1760), dark + (240,))
    img.alpha_composite(lower, (0, 1760))
    d = ImageDraw.Draw(img)
    hook = post.get("hook") or post.get("headline", "")
    probe_f, lines, lh = _hook_block(d, hook, (255, 255, 255), 1180, BOTTOM - 120)
    top = BOTTOM - 110 - len(lines) * lh
    d.rectangle([PAD, top - 44, PAD + 150, top - 30], fill=red)
    for i, line in enumerate(lines):
        d.text((PAD, top + i * lh), line, font=probe_f, fill=(255, 255, 255))
    d.text((PAD, BOTTOM - 92), f"@{cfg['handle']}", font=_font("Inter-Bold.otf", 34), fill=(255, 255, 255))
    if photo[1]:
        d.text((PAD, BOTTOM - 44), photo[1][:90], font=_font("Inter-Regular.otf", 20), fill=(190, 190, 190))
    return img.convert("RGB")


def reel_cover(post: dict, cfg: dict, photo=None) -> Image.Image | None:
    """Logo cover when the Reel is about a brand with a logo on record, else a photo cover,
    else None (the caller falls back to the feed graphic)."""
    if post.get("stat_value") and (photo or post.get("_logo") is not None):
        return stat_card(post, cfg, (W, H), (TOP, BOTTOM), photo, post.get("_logo"))
    subj = (post.get("subjects") or [{}])[0]
    if subj.get("kind") == "brand":
        logo = logo_for(subj.get("wiki", ""))
        if logo is not None:
            return logo_cover(post, cfg, logo)
    if photo:
        return photo_cover(post, cfg, photo)
    return None


def ensure_visuals(post: dict, cfg: dict, day: str):
    """Make sure a stat-led post has its subject (for the logo) and a photo. Returns (photo, logo)."""
    from .main import attach_photo, load_photo
    if "subjects" not in post:
        try:
            from . import tags
            post["subjects"] = [{"name": s.name, "kind": s.kind, "wiki": s.wikipedia, "scene": s.scene}
                                for s in tags.suggest([post], cfg) if s.post == post["number"]][:2]
        except Exception as exc:
            print("[cover] subject lookup failed:", str(exc)[:150])
            post["subjects"] = []
    subj = next((s for s in post["subjects"] if s.get("kind") == "brand"), None)
    logo = logo_for(subj["wiki"], subj["name"]) if subj else None
    if not post.get("photo_file") and subj:
        # a photo of the brand itself (file named after it), else a real scene from its field;
        # never a loose keyword search on the brand name (Canopy Growth once returned a forest)
        from .visuals import commons_search, wiki_lead_photo
        word = max(re.findall(r"[A-Za-z]+", subj["name"]) or [""], key=len)
        hit = (wiki_lead_photo(subj.get("wiki", ""))
               or commons_search(subj["name"], must_contain=word)
               or (commons_search(subj["scene"]) if subj.get("scene") else None))
        if hit:
            path = ROOT / "media" / day / f"{post['number']:02d}-photo.jpg"
            path.parent.mkdir(parents=True, exist_ok=True)
            img = hit[0]
            img.thumbnail((1600, 1600))
            img.convert("RGB").save(path, "JPEG", quality=88)
            post.update(photo_file=path.relative_to(ROOT).as_posix(), photo_credit=hit[1])
    elif not post.get("photo_file"):
        post.pop("photo_file", None)
        attach_photo(post, cfg, day)
    return load_photo(post), logo


def _logo_card(img: Image.Image, logo: Image.Image, x: int, y: int, max_w=430, max_h=120):
    s = min(max_w / logo.width, max_h / logo.height)
    lg = logo.resize((max(1, int(logo.width * s)), max(1, int(logo.height * s))), Image.LANCZOS)
    padx, pady = 34, 26
    card_bg = (28, 28, 28, 255) if _is_light(logo) else (255, 255, 255, 255)
    card = Image.new("RGBA", (lg.width + 2 * padx, lg.height + 2 * pady), (0, 0, 0, 0))
    ImageDraw.Draw(card).rounded_rectangle([0, 0, card.width - 1, card.height - 1], radius=26, fill=card_bg)
    card.alpha_composite(lg, (padx, pady))
    img.alpha_composite(card, (x, y))


def stat_card(post: dict, cfg: dict, size: tuple[int, int], window: tuple[int, int], photo=None, logo=None) -> Image.Image:
    """Big statistic with a photo and the brand's logo. Everything sits inside `window` (y range)."""
    b = cfg["brand"]
    red, dark = _hex(b["primary"]), _hex(b["dark"])
    w, h = size
    y0, y1 = window
    img = Image.new("RGBA", (w, h), dark + (255,))
    photo_h = int((y1 - y0) * 0.50)
    if photo:
        ph = _cover(photo[0].convert("RGB"), w, photo_h + y0).convert("RGBA")
        img.alpha_composite(ph, (0, 0))
        fade = Image.linear_gradient("L").resize((w, 260))
        shade = Image.new("RGBA", (w, 260), dark + (0,))
        shade.putalpha(fade)
        img.alpha_composite(shade, (0, y0 + photo_h - 260))
    else:  # no photo: a soft leaf behind the logo
        leaf = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        draw_leaf(ImageDraw.Draw(leaf), w * 0.78, y0 + photo_h * 0.55, 760, red + (60,))
        img.alpha_composite(leaf)
    if logo is not None:
        _logo_card(img, logo, PAD, y0 + 60)
    d = ImageDraw.Draw(img)
    y = y0 + photo_h - 40
    value = post.get("stat_value", "")
    sz = 300
    while sz > 110 and d.textlength(value, font=_font("InterDisplay-Black.otf", sz)) > w - 2 * PAD:
        sz -= 10
    vf = _font("InterDisplay-Black.otf", sz)
    d.text((PAD - 6, y), value, font=vf, fill=red)
    y += int(sz * 1.06)
    lf = _font("Inter-Bold.otf", 42)
    for line in _wrap(d, post.get("stat_label", ""), lf, w - 2 * PAD)[:2]:
        d.text((PAD, y), line, font=lf, fill=(235, 235, 235))
        y += 54
    y += 34
    d.rectangle([PAD, y, PAD + 140, y + 10], fill=red)
    y += 44
    room = y1 - 120 - y
    size_h = 64
    while True:
        hf = _font("InterDisplay-Bold.otf", size_h)
        lines = _wrap(d, post.get("headline", ""), hf, w - 2 * PAD)
        lh = int(size_h * 1.12)
        if len(lines) * lh <= room or size_h <= 38:
            break
        size_h -= 4
    for line in lines[: max(1, room // lh)]:
        d.text((PAD, y), line, font=hf, fill=(255, 255, 255))
        y += lh
    d.text((PAD, y1 - 92), f"@{cfg['handle']}", font=_font("Inter-Bold.otf", 32), fill=(255, 255, 255))
    if photo and photo[1]:
        d.text((PAD, y1 - 48), photo[1][:90], font=_font("Inter-Regular.otf", 19), fill=(170, 170, 170))
    return img.convert("RGB")
