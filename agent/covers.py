"""Visual Reel covers: a big photo or the brand's logo, plus the hook in large type.

The profile grid shows the middle 3:4 of a Reel cover (y 240-1680 of 1080x1920), so everything
that matters sits inside that window.
"""
import io
from pathlib import Path

import requests
from PIL import Image, ImageDraw, ImageStat

from .config import ROOT
from .render import _cover, _font, _hex, _wrap, draw_leaf

W, H = 1080, 1920
TOP, BOTTOM = 240, 1680  # visible on the grid
PAD = 80


def logo_for(wiki_title: str) -> Image.Image | None:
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
        if not claims:
            return None
        fname = claims[0]["mainsnak"]["datavalue"]["value"]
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
    subj = (post.get("subjects") or [{}])[0]
    if subj.get("kind") == "brand":
        logo = logo_for(subj.get("wiki", ""))
        if logo is not None:
            return logo_cover(post, cfg, logo)
    if photo:
        return photo_cover(post, cfg, photo)
    return None
