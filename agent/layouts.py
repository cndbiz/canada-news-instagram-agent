"""Feed layouts (1080x1350). Each takes (post, cfg, out_path, photo) where photo is (Image, credit) or None.

photo_hero  full-bleed photo, hook + headline over a dark gradient
stat        giant number with context
hook        curiosity question as the main visual, optional round photo
split       photo on top, text below (classic)
breaking    red alert card with ticker band
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

from .render import H, W, _cover, _font, _hex, _wrap, draw_leaf, label, render_post

PAD = 80


def _colors(cfg):
    b = cfg["brand"]
    return _hex(b["primary"]), _hex(b["dark"]), _hex(b["light"])


def _pill(d, xy, text, bg, fg, size=30):
    if not text:
        return xy[1]
    f = _font("Inter-Bold.otf", size)
    w = d.textlength(text, font=f)
    x, y = xy
    d.rounded_rectangle([x, y, x + w + 44, y + size + 26], radius=(size + 26) // 2, fill=bg)
    d.text((x + 22, y + (size + 26) / 2), text, font=f, fill=fg, anchor="lm")
    return y + size + 26


def _fit(d, text, font_name, max_w, max_h, start, stop, lh=1.1, max_lines=6):
    for size in range(start, stop, -4):
        f = _font(font_name, size)
        lines = _wrap(d, text, f, max_w)
        if len(lines) <= max_lines and len(lines) * size * lh <= max_h:
            return f, lines, int(size * lh)
    f = _font(font_name, stop)
    return f, _wrap(d, text, f, max_w)[:max_lines], int(stop * lh)


def _gradient(w, h, top_alpha, bottom_alpha, color):
    g = Image.linear_gradient("L").resize((w, h))
    g = g.point(lambda v: int(top_alpha + (bottom_alpha - top_alpha) * v / 255))
    layer = Image.new("RGBA", (w, h), color + (0,))
    layer.putalpha(g)
    return layer


def _footer(d, cfg, post, credit, dark_bg=True):
    red, dark, light = _colors(cfg)
    fg = light if dark_bg else dark
    d.text((PAD, H - 70), f"@{cfg['handle']}", font=_font("Inter-Bold.otf", 34), fill=fg, anchor="lm")
    if credit:  # photo licence credit only
        d.text((W - PAD, H - 70), credit[:58], font=_font("Inter-Regular.otf", 18), fill=(185, 185, 185) if dark_bg else (110, 110, 110), anchor="rm")


def photo_hero(post, cfg, out: Path, photo):
    red, dark, light = _colors(cfg)
    img = _cover(photo[0], W, H).convert("RGBA")
    img.alpha_composite(_gradient(W, H, 0, 245, (10, 10, 10)))
    img.alpha_composite(_gradient(W, 260, 150, 0, (10, 10, 10)), (0, 0))
    d = ImageDraw.Draw(img)
    _pill(d, (PAD, 70), label(post), red, light)
    draw_leaf(d, W - PAD - 26, 100, 56, light)

    head_f, lines, lh = _fit(d, post["headline"], "InterDisplay-Black.otf", W - 2 * PAD, 420, 104, 56, max_lines=5)
    hook = post.get("hook", "")
    hook_f = _font("Inter-Bold.otf", 38)
    hook_lines = _wrap(d, hook.upper(), hook_f, W - 2 * PAD)[:2] if hook else []
    why_f = _font("Inter-SemiBold.otf", 34)
    why = _wrap(d, f"Why it matters: {post['subline']}", why_f, W - 2 * PAD)[:2] if post.get("subline") else []
    block = len(hook_lines) * 56 + (24 if hook_lines else 0) + len(lines) * lh + (len(why) * 44 + 24 if why else 0)
    y = H - 150 - block
    for l in hook_lines:
        tw = d.textlength(l, font=hook_f)
        d.rectangle([PAD - 12, y - 6, PAD + tw + 12, y + 44], fill=red)
        d.text((PAD, y), l, font=hook_f, fill=light)
        y += 56
    y += 24 if hook_lines else 0
    for l in lines:
        d.text((PAD, y), l, font=head_f, fill=light)
        y += lh
    y += 24 if why else 0
    for l in why:
        d.text((PAD, y), l, font=why_f, fill=(225, 225, 225))
        y += 44
    d.rectangle([PAD, H - 118, W - PAD, H - 116], fill=(90, 90, 90))
    _footer(d, cfg, post, photo[1])
    return _save(img, out)


def stat(post, cfg, out: Path, photo):
    if photo or post.get("_logo") is not None:  # visual version: photo + brand logo + big number
        from .covers import stat_card
        return _save(stat_card(post, cfg, (W, H), (0, H), photo, post.get("_logo")).convert("RGBA"), out)
    red, dark, light = _colors(cfg)
    img = Image.new("RGBA", (W, H), dark + (255,))
    if photo:
        bg = _cover(photo[0], W, H).filter(ImageFilter.GaussianBlur(6)).convert("RGBA")
        img.alpha_composite(bg)
        img.alpha_composite(Image.new("RGBA", (W, H), dark + (215,)))
    wm = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw_leaf(ImageDraw.Draw(wm), W * 0.78, H * 0.30, 700, red + (45,))
    img.alpha_composite(wm)
    d = ImageDraw.Draw(img)
    _pill(d, (PAD, 70), label(post), red, light)

    if post.get("hook"):
        d.text((PAD, 230), post["hook"].upper(), font=_font("Inter-Bold.otf", 36), fill=(210, 210, 210))
    size = 330
    while size > 110 and d.textlength(post["stat_value"], font=_font("InterDisplay-Black.otf", size)) > W - 2 * PAD:
        size -= 10
    val_f = _font("InterDisplay-Black.otf", size)
    d.text((PAD - 8, 290), post["stat_value"], font=val_f, fill=red)
    y = 290 + val_f.size + 10
    lab_f = _font("Inter-Bold.otf", 44)
    for l in _wrap(d, post.get("stat_label", ""), lab_f, W - 2 * PAD)[:2]:
        d.text((PAD, y), l, font=lab_f, fill=light)
        y += 56
    y += 40
    d.rectangle([PAD, y, PAD + 140, y + 10], fill=red)
    y += 50
    head_f, lines, lh = _fit(d, post["headline"], "InterDisplay-Bold.otf", W - 2 * PAD, H - 200 - y, 64, 40, max_lines=4)
    for l in lines:
        d.text((PAD, y), l, font=head_f, fill=light)
        y += lh
    _footer(d, cfg, post, photo[1] if photo else "")
    return _save(img, out)


def hook(post, cfg, out: Path, photo):
    red, dark, light = _colors(cfg)
    cream = (247, 244, 238)
    img = Image.new("RGBA", (W, H), cream + (255,))
    d = ImageDraw.Draw(img)
    y = 90
    if photo:
        size = 420
        circle = _cover(photo[0], size, size).convert("RGBA")
        mask = Image.new("L", (size, size), 0)
        ImageDraw.Draw(mask).ellipse([0, 0, size, size], fill=255)
        ring = Image.new("RGBA", (size + 24, size + 24), (0, 0, 0, 0))
        ImageDraw.Draw(ring).ellipse([0, 0, size + 23, size + 23], fill=red + (255,))
        img.alpha_composite(ring, (W - PAD - size - 12, 78))
        img.paste(circle, (W - PAD - size, 90), mask)
    _pill(d, (PAD, y), label(post), dark, light)
    text = post.get("hook") or post["headline"]
    top = 560 if photo else 260
    q_f, lines, lh = _fit(d, text, "InterDisplay-Black.otf", W - 2 * PAD, 420, 112, 60, lh=1.08, max_lines=5)
    y = top
    for l in lines:
        d.text((PAD, y), l, font=q_f, fill=dark)
        y += lh
    y += 30
    d.rectangle([PAD, y, PAD + 140, y + 10], fill=red)
    y += 46
    sub_f, sub_lines, slh = _fit(d, post["headline"] if post.get("hook") else post.get("subline", ""),
                                 "Inter-Regular.otf", W - 2 * PAD, H - 190 - y, 44, 30, lh=1.3, max_lines=4)
    for l in sub_lines:
        d.text((PAD, y), l, font=sub_f, fill=(70, 70, 70))
        y += slh
    d.rectangle([0, H - 130, W, H], fill=red)
    d.text((W - PAD, H - 160), "Full story in the caption", font=_font("Inter-Regular.otf", 22),
           fill=(120, 120, 120), anchor="rm")
    _footer(d, cfg, post, photo[1] if photo else "")
    return _save(img, out)


def split(post, cfg, out: Path, photo):
    return render_post(post, cfg, out, photo)


def breaking(post, cfg, out: Path, photo):
    red, dark, light = _colors(cfg)
    img = Image.new("RGBA", (W, H), red + (255,))
    if photo:
        ph = _cover(photo[0], W, 620).convert("RGBA")
        img.alpha_composite(ph, (0, 0))
        img.alpha_composite(_gradient(W, 620, 0, 255, red), (0, 0))
    d = ImageDraw.Draw(img)
    band_y = 640 if photo else 200
    d.rectangle([0, band_y, W, band_y + 84], fill=dark)
    tf = _font("InterDisplay-Black.otf", 44)
    x = -40
    while x < W:
        d.text((x, band_y + 42), "BREAKING  •", font=tf, fill=light, anchor="lm")
        x += int(d.textlength("BREAKING  •  ", font=tf))
    y = band_y + 130
    head_f, lines, lh = _fit(d, post["headline"], "InterDisplay-Black.otf", W - 2 * PAD, H - 200 - y - 120, 100, 54, max_lines=5)
    for l in lines:
        d.text((PAD, y), l, font=head_f, fill=light)
        y += lh
    y += 20
    for l in _wrap(d, post.get("subline", ""), _font("Inter-Regular.otf", 38), W - 2 * PAD)[:3]:
        d.text((PAD, y), l, font=_font("Inter-Regular.otf", 38), fill=(255, 225, 225))
        y += 50
    _footer(d, cfg, post, photo[1] if photo else "")
    return _save(img, out)


def _save(img, out: Path) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    img.convert("RGB").save(out, "JPEG", quality=92)
    return out


LAYOUTS = {"photo_hero": photo_hero, "stat": stat, "hook": hook, "split": split, "breaking": breaking}


def choose(post: dict, photo, recent: list[str]) -> str:
    """Pick a layout that fits the content and differs from the last one used."""
    if post.get("category") == "BREAKING" or post.get("slot") == "breaking":
        return "breaking"
    options = []
    want = post.get("layout")
    if post.get("stat_value"):
        options.append("stat")
    if photo:
        options += ["photo_hero", "split"]
    if post.get("hook"):
        options.append("hook")
    options = options or ["hook"]
    if want in options and (not recent or recent[-1] != want):
        return want
    for o in options:
        if not recent or recent[-1] != o:
            return o
    return options[0]


def spotlight_hero(post, cfg, out: Path, photo):
    """Spotlight cover with a free-licence photo of the person or brand."""
    red, dark, light = _colors(cfg)
    img = _cover(photo[0], W, H).convert("RGBA")
    img.alpha_composite(_gradient(W, H, 0, 250, (10, 10, 10)))
    d = ImageDraw.Draw(img)
    _pill(d, (PAD, 70), label(post), red, light)
    name_f, name_lines, nlh = _fit(d, post["name"].upper(), "InterDisplay-Black.otf", W - 2 * PAD, 300, 150, 70, lh=1.0, max_lines=2)
    head_f = _font("InterDisplay-Bold.otf", 48)
    head_lines = _wrap(d, post["headline"], head_f, W - 2 * PAD)[:2]
    hook_f = _font("Inter-Bold.otf", 34)
    hook_lines = _wrap(d, post.get("hook", "").upper(), hook_f, W - 2 * PAD)[:2] if post.get("hook") else []
    block = len(hook_lines) * 52 + 16 + len(name_lines) * nlh + 30 + len(head_lines) * 60
    y = H - 170 - block
    for l in hook_lines:
        tw = d.textlength(l, font=hook_f)
        d.rectangle([PAD - 12, y - 6, PAD + tw + 12, y + 40], fill=red)
        d.text((PAD, y), l, font=hook_f, fill=light)
        y += 52
    y += 16
    for l in name_lines:
        d.text((PAD, y), l, font=name_f, fill=light)
        y += nlh
    y += 30
    for l in head_lines:
        d.text((PAD, y), l, font=head_f, fill=(230, 230, 230))
        y += 60
    d.text((W - PAD, H - 150), "Swipe  >", font=_font("Inter-Bold.otf", 30), fill=light, anchor="rm")
    _footer(d, cfg, post, photo[1])
    return _save(img, out)
