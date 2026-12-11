"""Draw branded 1080x1350 post images with Pillow."""
import io
import re
import textwrap
from pathlib import Path

import requests
from PIL import Image, ImageDraw, ImageFont, ImageFilter

from .config import ROOT

W, H = 1080, 1350
FONTS = ROOT / "fonts"

# Maple leaf outline (flag-style), traced from relative path segments; arcs approximated as lines.
_LEAF_PATH = (
    "m-90 2030 45-863 -111-98 -859 151 116-320 -20-73 -941-762 212-99 34-79 -186-572 542 115 73-38 "
    "105-247 423 454 111-57 -204-1052 327 189 91-27 332-652 332 652 91 27 327-189 -204 1052 111 57 "
    "423-454 105 247 73 38 542-115 -186 572 34 79 212 99 -941 762 -20 73 116 320 -859-151 -111 98 45 863z"
)


def _leaf_points():
    nums = [int(n) for n in re.findall(r"-?\d+", _LEAF_PATH)]
    x, y = 0, 0
    pts = []
    for i in range(0, len(nums), 2):
        x, y = x + nums[i], y + nums[i + 1]
        pts.append((x, y))
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    minx, miny, w, h = min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)
    return [((px - minx) / w, (py - miny) / h) for px, py in pts], w / h


LEAF, LEAF_RATIO = _leaf_points()


def draw_leaf(draw: ImageDraw.ImageDraw, cx: float, cy: float, height: float, fill) -> None:
    width = height * LEAF_RATIO
    pts = [(cx - width / 2 + u * width, cy - height / 2 + v * height) for u, v in LEAF]
    draw.polygon(pts, fill=fill)


def _font(name: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONTS / name), size)


def _hex(c: str):
    c = c.lstrip("#")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))


def _wrap(draw, text, font, max_width):
    words, lines, line = text.split(), [], ""
    for w in words:
        test = f"{line} {w}".strip()
        if draw.textlength(test, font=font) <= max_width:
            line = test
        else:
            if line:
                lines.append(line)
            line = w
    if line:
        lines.append(line)
    return lines


def _fit_headline(draw, text, max_width, max_height):
    for size in range(96, 44, -4):
        font = _font("InterDisplay-Black.otf", size)
        lines = _wrap(draw, text, font, max_width)
        line_h = int(size * 1.12)
        if len(lines) * line_h <= max_height:
            return font, lines, line_h
    font = _font("InterDisplay-Black.otf", 44)
    return font, _wrap(draw, text, font, max_width), 50


def fetch_photo(query: str, api_key: str) -> tuple[Image.Image, str] | None:
    """Free-licence photo from Pexels. Returns (image, credit) or None."""
    try:
        r = requests.get(
            "https://api.pexels.com/v1/search",
            params={"query": query, "orientation": "landscape", "per_page": 1},
            headers={"Authorization": api_key}, timeout=20,
        )
        r.raise_for_status()
        photos = r.json().get("photos") or []
        if not photos:
            return None
        p = photos[0]
        img = Image.open(io.BytesIO(requests.get(p["src"]["large2x"], timeout=30).content)).convert("RGB")
        return img, f"Photo: {p['photographer']} / Pexels"
    except Exception as exc:
        print(f"[render] photo skipped: {exc}")
        return None


def _cover(img: Image.Image, w: int, h: int) -> Image.Image:
    scale = max(w / img.width, h / img.height)
    img = img.resize((int(img.width * scale) + 1, int(img.height * scale) + 1), Image.LANCZOS)
    left, top = (img.width - w) // 2, (img.height - h) // 2
    return img.crop((left, top, left + w, top + h))


def render_post(post: dict, cfg: dict, out_path: Path, photo: tuple[Image.Image, str] | None = None) -> Path:
    b = cfg["brand"]
    red, dark, light, muted = _hex(b["primary"]), _hex(b["dark"]), _hex(b["light"]), _hex(b["muted"])
    img = Image.new("RGB", (W, H), light)
    d = ImageDraw.Draw(img)
    pad = 80

    # Top band: leaf + category
    band_h = 120
    d.rectangle([0, 0, W, band_h], fill=red)
    draw_leaf(d, pad + 28, band_h / 2, 62, light)
    cat_font = _font("Inter-Bold.otf", 34)
    d.text((pad + 80, band_h / 2), label(post), font=cat_font, fill=light, anchor="lm")

    y = band_h
    credit = ""
    if photo:
        ph_h = 560
        img.paste(_cover(photo[0], W, ph_h), (0, y))
        credit = photo[1]
        y += ph_h
        d.rectangle([0, y, W, y + 12], fill=red)
        y += 12
    else:
        # Large faint leaf watermark
        wm = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        draw_leaf(ImageDraw.Draw(wm), W * 0.72, H * 0.52, 900, red + (22,))
        img.paste(wm, (0, 0), wm)
        d = ImageDraw.Draw(img)
        y += 60

    footer_h = 130
    body_top = y + 50
    body_bottom = H - footer_h - 40

    # Subline sizing first so the headline gets the remaining room
    sub_font = _font("Inter-Regular.otf", 36)
    sub_lines = _wrap(d, post["subline"], sub_font, W - 2 * pad)[:3]
    sub_h = len(sub_lines) * 48

    head_font, head_lines, line_h = _fit_headline(
        d, post["headline"], W - 2 * pad, body_bottom - body_top - sub_h - 60
    )
    block_h = len(head_lines) * line_h + 18 + 38 + sub_h
    ty = body_top if photo else body_top + max(0, (body_bottom - body_top - block_h) // 2)
    for line in head_lines:
        d.text((pad, ty), line, font=head_font, fill=dark)
        ty += line_h
    ty += 18
    d.rectangle([pad, ty, pad + 120, ty + 10], fill=red)
    ty += 38
    for line in sub_lines:
        d.text((pad, ty), line, font=sub_font, fill=muted)
        ty += 48

    # Footer
    d.rectangle([0, H - footer_h, W, H], fill=dark)
    hfont = _font("Inter-Bold.otf", 36)
    d.text((pad, H - footer_h / 2), f"@{cfg['handle']}", font=hfont, fill=light, anchor="lm")
    sfont = _font("Inter-Regular.otf", 24)
    credit = credit[:48]
    if credit:  # photo licence credit only; the news source is credited in the caption when needed
        d.text((W - pad, H - footer_h / 2), credit, font=_font("Inter-Regular.otf", 18), fill=(190, 190, 190), anchor="rm")

    logo = b.get("logo")
    if logo and (ROOT / logo).exists():
        lg = Image.open(ROOT / logo).convert("RGBA")
        lg.thumbnail((90, 90))
        img.paste(lg, (W - pad - lg.width, (band_h - lg.height) // 2), lg)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, "JPEG", quality=92)
    return out_path


def label(post: dict) -> str:
    """On-image label. Topic categories are not shown; only breaking news is flagged."""
    return "BREAKING" if post.get("category") == "BREAKING" or post.get("slot") == "breaking" else ""


def render_spotlight(post: dict, cfg: dict, out_path: Path) -> Path:
    """Dark evergreen card: name, headline, three facts. No photos or logos of the subject."""
    b = cfg["brand"]
    red, dark, light = _hex(b["primary"]), _hex(b["dark"]), _hex(b["light"])
    img = Image.new("RGB", (W, H), dark)
    wm = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw_leaf(ImageDraw.Draw(wm), W * 0.78, H * 0.30, 760, red + (40,))
    img.paste(wm, (0, 0), wm)
    d = ImageDraw.Draw(img)
    pad = 80

    band_h = 120
    d.rectangle([0, 0, W, band_h], fill=red)
    draw_leaf(d, pad + 28, band_h / 2, 62, light)
    d.text((pad + 80, band_h / 2), label(post), font=_font("Inter-Bold.otf", 34), fill=light, anchor="lm")

    y = band_h + 110
    # Name, as large as fits on up to 2 lines
    for size in range(150, 60, -6):
        nf = _font("InterDisplay-Black.otf", size)
        name_lines = _wrap(d, post["name"].upper(), nf, W - 2 * pad)
        if len(name_lines) <= 2:
            break
    for line in name_lines:
        d.text((pad, y), line, font=nf, fill=light)
        y += int(size * 1.05)
    y += 20
    d.rectangle([pad, y, pad + 120, y + 10], fill=red)
    y += 44

    hf = _font("InterDisplay-Bold.otf", 50)
    for line in _wrap(d, post["headline"], hf, W - 2 * pad)[:3]:
        d.text((pad, y), line, font=hf, fill=light)
        y += 62
    y += 40

    ff = _font("Inter-Regular.otf", 36)
    for fact in post.get("facts", [])[:3]:
        lines = _wrap(d, fact, ff, W - 2 * pad - 60)[:2]
        draw_leaf(d, pad + 18, y + 22, 34, red)
        for line in lines:
            d.text((pad + 60, y), line, font=ff, fill=(225, 225, 225))
            y += 48
        y += 22

    footer_h = 130
    d.rectangle([0, H - footer_h, W, H], fill=red)
    d.text((pad, H - footer_h / 2), f"@{cfg['handle']}", font=_font("Inter-Bold.otf", 36), fill=light, anchor="lm")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, "JPEG", quality=92)
    return out_path


def render_slide(slide: dict, idx: int, total: int, post: dict, cfg: dict, out_path: Path) -> Path:
    """Inner carousel slide for a spotlight: numbered title and body text."""
    b = cfg["brand"]
    red, dark, light = _hex(b["primary"]), _hex(b["dark"]), _hex(b["light"])
    img = Image.new("RGB", (W, H), light)
    d = ImageDraw.Draw(img)
    pad = 80
    d.rectangle([0, 0, W, 120], fill=dark)
    draw_leaf(d, pad + 28, 60, 62, red)
    d.text((pad + 80, 60), post["name"].upper(), font=_font("Inter-Bold.otf", 34), fill=light, anchor="lm")
    d.text((W - pad, 60), f"{idx}/{total}", font=_font("Inter-Regular.otf", 30), fill=light, anchor="rm")

    tf = _font("InterDisplay-Black.otf", 80)
    lines = _wrap(d, slide["title"], tf, W - 2 * pad)[:3]
    bf = _font("Inter-Regular.otf", 44)
    body = _wrap(d, slide["body"], bf, W - 2 * pad)[:8]
    block = len(lines) * 92 + 70 + len(body) * 60
    y = 120 + max(60, (H - 120 - 130 - block) // 2)
    d.text((pad, y - 150), f"{idx - 1:02d}", font=_font("InterDisplay-Black.otf", 120), fill=red)
    for line in lines:
        d.text((pad, y), line, font=tf, fill=dark)
        y += 92
    d.rectangle([pad, y + 14, pad + 120, y + 24], fill=red)
    y += 70
    for line in body:
        d.text((pad, y), line, font=bf, fill=(60, 60, 60))
        y += 60

    d.rectangle([0, H - 130, W, H], fill=red)
    d.text((pad, H - 65), f"@{cfg['handle']}", font=_font("Inter-Bold.otf", 36), fill=light, anchor="lm")
    d.text((W - pad, H - 65), "Swipe  >", font=_font("Inter-Bold.otf", 30), fill=light, anchor="rm")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, "JPEG", quality=92)
    return out_path


def render_cta(post: dict, cfg: dict, out_path: Path) -> Path:
    """Last carousel slide: follow + nominate."""
    b = cfg["brand"]
    red, light = _hex(b["primary"]), _hex(b["light"])
    img = Image.new("RGB", (W, H), red)
    d = ImageDraw.Draw(img)
    wm = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw_leaf(ImageDraw.Draw(wm), W / 2, H * 0.42, 820, light + (28,))
    img.paste(wm, (0, 0), wm)
    d = ImageDraw.Draw(img)
    if post.get("cta"):  # e.g. holiday posts: ["Which tradition", "does your family keep?"], subline
        lines, sub = post["cta"][:2], post["cta"][2] if len(post["cta"]) > 2 else "Tell us in the comments."
    elif post["category"] == "CANADIAN HISTORY":
        lines, sub = ["Where do", "you stand?"], "Share your view in the comments."
    elif post["category"] == "MARKETS":
        lines, sub = ["Which move", "surprised you?"], "Market data, not financial advice."
    else:
        who = "brand" if post["category"] == "BRAND SPOTLIGHT" else "Canadian"
        lines, sub = ["Who should we", "feature next?"], f"Name a {who} in the comments."
    f = _font("InterDisplay-Black.otf", 96)
    y = H * 0.36
    for line in lines:
        d.text((W / 2, y), line, font=f, fill=light, anchor="mm")
        y += 110
    sf = _font("Inter-Regular.otf", 42)
    d.text((W / 2, y + 40), sub, font=sf, fill=light, anchor="mm")
    d.text((W / 2, H - 200), f"Follow @{cfg['handle']}", font=_font("Inter-Bold.otf", 52), fill=light, anchor="mm")
    d.text((W / 2, H - 135), "for daily Canadian news, brands and icons", font=_font("Inter-Regular.otf", 32),
           fill=light, anchor="mm")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, "JPEG", quality=92)
    return out_path


SW, SH = 1080, 1920


def render_story_frame(kind: str, title: str, items: list[str], cfg: dict, out_path: Path,
                       kicker: str = "", footer: str = "", photo=None) -> Path:
    """Static 9:16 Story frame. kind: cover | item | list."""
    b = cfg["brand"]
    red, dark, light = _hex(b["primary"]), _hex(b["dark"]), _hex(b["light"])
    bg = red if kind == "cover" else dark
    img = Image.new("RGBA", (SW, SH), bg + (255,))
    wm = Image.new("RGBA", (SW, SH), (0, 0, 0, 0))
    draw_leaf(ImageDraw.Draw(wm), SW * 0.7, SH * 0.4, 1150, (light if kind == "cover" else red) + (30,))
    img.alpha_composite(wm)
    if photo:
        ph = _cover(photo[0], SW, 900).convert("RGBA")
        img.alpha_composite(ph, (0, 0))
        g = Image.linear_gradient("L").resize((SW, 900))
        fade = Image.new("RGBA", (SW, 900), bg + (0,))
        fade.putalpha(g)
        img.alpha_composite(fade, (0, 0))
        top = Image.new("RGBA", (SW, 300), (0, 0, 0, 90))
        img.alpha_composite(top, (0, 0))
    d = ImageDraw.Draw(img)
    pad = 90
    if photo:
        d.text((SW - pad, 870), photo[1][:70], font=_font("Inter-Regular.otf", 20), fill=(170, 170, 170), anchor="rm")
    # keep text out of the top 250px and bottom 300px (Instagram UI)
    y = 330
    d.text((pad, y), f"@{cfg['handle']}", font=_font("Inter-Bold.otf", 40), fill=light)
    y = 940 if photo else y + 110
    if kicker:
        kf = _font("Inter-Bold.otf", 40)
        tw = d.textlength(kicker, font=kf)
        d.rectangle([pad, y, pad + tw + 50, y + 70], fill=light if kind == "cover" else red)
        d.text((pad + 25, y + 35), kicker, font=kf, fill=red if kind == "cover" else light, anchor="lm")
        y += 130
    tf = _font("InterDisplay-Black.otf", 118 if kind == "cover" else 84)
    for line in _wrap(d, title, tf, SW - 2 * pad)[:6]:
        d.text((pad, y), line, font=tf, fill=light)
        y += int(tf.size * 1.1)
    y += 30
    d.rectangle([pad, y, pad + 160, y + 12], fill=light if kind == "cover" else red)
    y += 70
    f = _font("Inter-Regular.otf", 46 if kind != "list" else 42)
    for it in items:
        lines = _wrap(d, it, f, SW - 2 * pad - (60 if kind == "list" else 0))[:4]
        if kind == "list":
            draw_leaf(d, pad + 18, y + 26, 36, red)
        for line in lines:
            d.text((pad + (60 if kind == "list" else 0), y), line, font=f, fill=(230, 230, 230))
            y += 58
        y += 34 if kind == "list" else 10
        if y > SH - 420:
            break
    if footer and y < SH - 400:
        d.text((pad, SH - 380), footer, font=_font("Inter-Bold.otf", 40), fill=light)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.convert("RGB").save(out_path, "JPEG", quality=92)
    return out_path
