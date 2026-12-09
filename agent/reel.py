"""Animated 9:16 news Reel (1080x1920, H.264) made from the brand template with Pillow + ffmpeg."""
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw

from .config import ROOT
from .render import _cover, _font, _hex, _wrap, draw_leaf, label

W, H, FPS = 1080, 1920, 30


def _ease(x: float) -> float:
    x = max(0.0, min(1.0, x))
    return 1 - (1 - x) ** 3


def _text_layer(text, font, fill):
    probe = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    box = probe.textbbox((0, 0), text, font=font)
    layer = Image.new("RGBA", (box[2] + 4, box[3] + 8), (0, 0, 0, 0))
    ImageDraw.Draw(layer).text((0, 0), text, font=font, fill=fill)
    return layer


def _paste_fade(frame, layer, xy, alpha):
    if alpha <= 0:
        return
    if alpha < 1:
        layer = layer.copy()
        layer.putalpha(layer.getchannel("A").point(lambda a: int(a * alpha)))
    frame.alpha_composite(layer, (int(xy[0]), int(xy[1])))


def render_reel(post: dict, cfg: dict, out_path: Path, photo=None) -> Path:
    b = cfg["brand"]
    red, dark, light = _hex(b["primary"]), _hex(b["dark"]), _hex(b["light"])
    seconds = cfg.get("reels", {}).get("seconds", 9)
    frames = seconds * FPS
    pad = 90

    # Background: photo with slow zoom (top part), or a dark card with a drifting leaf
    base = Image.new("RGBA", (W, H), dark + (255,))
    photo_img = _cover(photo[0], W, 900).convert("RGBA") if photo else None

    probe = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    text_top = 1000 if photo else 560
    sub_font = _font("Inter-Regular.otf", 46)
    sub_lines = _wrap(probe, post["subline"], sub_font, W - 2 * pad)[:3]
    size = 104
    while True:
        head_font = _font("InterDisplay-Black.otf", size)
        head_lines = _wrap(probe, post["headline"], head_font, W - 2 * pad)
        line_h = int(size * 1.14)
        bottom = text_top + len(head_lines) * line_h + 70 + len(sub_lines) * 62
        if bottom <= H - 330 or size <= 56:
            break
        size -= 6
    if bottom > H - 330:  # still too tall: drop the subline
        sub_lines = []
    head_layers = [_text_layer(l, head_font, light) for l in head_lines]
    sub_layers = [_text_layer(l, sub_font, (215, 215, 215)) for l in sub_lines]
    cat_layer = _text_layer(label(post) or " ", _font("Inter-Bold.otf", 40), light)
    src_layer = _text_layer("Full story in the caption", _font("Inter-Regular.otf", 32), (200, 200, 200))
    credit_layer = _text_layer(photo[1][:70], _font("Inter-Regular.otf", 22), (190, 190, 190)) if photo else None
    handle_layer = _text_layer(f"@{cfg['handle']}", _font("Inter-Bold.otf", 44), light)

    hook_text = post.get("hook", "")
    intro = 1.6 if hook_text else 0.0
    hook_f = _font("InterDisplay-Black.otf", 110)
    hook_layers = [_text_layer(l, hook_f, light) for l in _wrap(probe, hook_text, hook_f, W - 2 * pad)[:5]]
    sub_top = text_top + len(head_lines) * line_h + 70

    cmd = ["ffmpeg", "-y", "-loglevel", "error",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-"]
    audio = cfg.get("reels", {}).get("audio")
    if audio and (ROOT / audio).exists():
        cmd += ["-i", str(ROOT / audio), "-af", f"afade=t=out:st={seconds + 1}:d=1"]
    else:
        cmd += ["-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100"]
    cmd += ["-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-profile:v", "high", "-preset", "medium",
            "-crf", "20", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", "-use_editlist", "0", str(out_path)]  # Instagram: moov first, no edit lists
    out_path.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)

    frames += int(intro * FPS)
    for f in range(frames):
        t_abs = f / FPS
        t = t_abs - intro
        frame = base.copy()
        if t < 0:  # hook intro: big curiosity line on brand red, then cut to the story
            frame = Image.new("RGBA", (W, H), red + (255,))
            leaf = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            draw_leaf(ImageDraw.Draw(leaf), W / 2, H / 2, 1300 + 120 * t_abs, light + (30,))
            frame.alpha_composite(leaf)
            total = len(hook_layers) * 125
            for i, layer in enumerate(hook_layers):
                p = _ease((t_abs - i * 0.12) / 0.35)
                _paste_fade(frame, layer, ((W - layer.width) / 2, (H - total) / 2 + i * 125 + 30 * (1 - p)), p)
            proc.stdin.write(frame.convert("RGB").tobytes())
            continue
        if photo_img:
            z = 1 + 0.08 * t / seconds
            pw, ph = int(W * z), int(900 * z)
            ph_img = photo_img.resize((pw, ph))
            frame.alpha_composite(ph_img.crop(((pw - W) // 2, (ph - 900) // 2, (pw - W) // 2 + W, (ph - 900) // 2 + 900)), (0, 0))
            grad = Image.linear_gradient("L").resize((W, 900)).point(lambda v: int(v * 0.9))
            shade = Image.new("RGBA", (W, 900), dark + (0,))
            shade.putalpha(grad)
            frame.alpha_composite(shade, (0, 0))
        else:
            leaf = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            draw_leaf(ImageDraw.Draw(leaf), W * 0.72 - 30 * t / seconds, H * 0.42, 1100 + 60 * t / seconds, red + (34,))
            frame.alpha_composite(leaf)
        d = ImageDraw.Draw(frame)

        # Category band slides in from the left
        bw = int((W * (0.62 if label(post) else 0.18)) * _ease(t / 0.5))  # short brand accent when no label
        band_y = text_top - 150
        if bw > 0:
            d.rectangle([0, band_y, bw, band_y + 90], fill=red)
            draw_leaf(d, bw - 60, band_y + 45, 54, light)
            _paste_fade(frame, cat_layer, (pad, band_y + 22), _ease((t - 0.3) / 0.3))

        # Headline lines rise in one by one
        for i, layer in enumerate(head_layers):
            p = _ease((t - 0.6 - i * 0.28) / 0.45)
            _paste_fade(frame, layer, (pad, text_top + i * line_h + 40 * (1 - p)), p)

        # Accent bar grows, then subline fades in
        start = 0.9 + len(head_layers) * 0.28
        gw = int(160 * _ease((t - start) / 0.4))
        if gw:
            d.rectangle([pad, sub_top - 40, pad + gw, sub_top - 28], fill=red)
        for i, layer in enumerate(sub_layers):
            _paste_fade(frame, layer, (pad, sub_top + i * 62), _ease((t - start - 0.3 - i * 0.15) / 0.5))

        if credit_layer:
            _paste_fade(frame, credit_layer, (W - pad - credit_layer.width, 860), 1)
        # Footer
        d.rectangle([0, H - 190, W, H], fill=red)
        _paste_fade(frame, handle_layer, (pad, H - 140), 1)
        _paste_fade(frame, src_layer, (pad, H - 300), _ease((t - start - 1.2) / 0.6))

        proc.stdin.write(frame.convert("RGB").tobytes())
    proc.stdin.close()
    if proc.wait() != 0:
        raise RuntimeError("ffmpeg failed to build the Reel")

    # Cover image for the grid
    cover = out_path.with_suffix(".jpg")
    frame.convert("RGB").save(cover, "JPEG", quality=90)
    return out_path
