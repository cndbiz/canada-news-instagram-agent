"""Find free-to-use photos for posts, always with a credit line.

Order: Pexels (if PEXELS_API_KEY is set) -> Wikimedia Commons (free licences only).
Only CC0, public domain, CC BY and CC BY-SA images are used; the credit goes on the image.
"""
import io
import os
import re

import requests
from PIL import Image

UA = {"User-Agent": "CanadaNewsInstagramAgent/1.0 (https://github.com/cndbiz/canada-news-instagram-agent)"}
FREE = re.compile(r"^(cc0|public domain|pd|cc[ -]by(-sa)?[ -]?\d)", re.I)


def _clean(html: str) -> str:
    text = re.sub(r"<[^>]+>", "", html or "").strip()
    return re.sub(r"\s+", " ", text)[:60]


def _download(url: str) -> Image.Image | None:
    try:
        r = requests.get(url, headers=UA, timeout=40)
        r.raise_for_status()
        return Image.open(io.BytesIO(r.content)).convert("RGB")
    except Exception as exc:
        print(f"[visuals] download failed: {exc}")
        return None


def pexels(query: str) -> tuple[Image.Image, str] | None:
    key = os.environ.get("PEXELS_API_KEY")
    if not key or not query:
        return None
    try:
        r = requests.get("https://api.pexels.com/v1/search", headers={"Authorization": key},
                         params={"query": query, "per_page": 3, "orientation": "portrait"}, timeout=20)
        r.raise_for_status()
        for p in r.json().get("photos", []):
            img = _download(p["src"]["large2x"])
            if img:
                return img, f"Photo: {p['photographer']} / Pexels"
    except Exception as exc:
        print(f"[visuals] pexels failed: {exc}")
    return None


def _commons_files(params: dict, min_width: int = 900) -> list[dict]:
    base = {"action": "query", "format": "json", "prop": "imageinfo",
            "iiprop": "url|extmetadata|size|mime", "iiurlwidth": 1600}
    r = requests.get("https://commons.wikimedia.org/w/api.php", params={**base, **params}, headers=UA, timeout=25)
    r.raise_for_status()
    pages = (r.json().get("query") or {}).get("pages") or {}
    out = []
    for page in sorted(pages.values(), key=lambda p: p.get("index", 0)):
        info = (page.get("imageinfo") or [{}])[0]
        meta = info.get("extmetadata") or {}
        lic = (meta.get("LicenseShortName") or {}).get("value", "")
        if not FREE.match(lic.strip()) or info.get("mime") not in ("image/jpeg", "image/png"):
            continue
        if info.get("width", 0) < min_width:
            continue
        artist = _clean((meta.get("Artist") or {}).get("value", "")) or "Unknown"
        out.append({"title": page.get("title", ""), "url": info.get("thumburl") or info["url"], "credit": f"Photo: {artist} / {lic} / Wikimedia Commons",
                    "w": info.get("width", 1), "h": info.get("height", 1)})
    return out


def commons_search(query: str, min_width: int = 900, must_contain: str = "") -> tuple[Image.Image, str] | None:
    if not query:
        return None
    try:
        files = _commons_files({"generator": "search", "gsrsearch": f"{query} filetype:bitmap",
                                "gsrnamespace": 6, "gsrlimit": 20}, min_width)
        for f in files:
            if must_contain and must_contain.lower() not in f["title"].lower():
                continue  # for people: the file name must name them, so we never show the wrong person
            img = _download(f["url"])
            if img:
                return img, f["credit"]
    except Exception as exc:
        print(f"[visuals] commons search failed for {query!r}: {exc}")
    return None


def wiki_lead_photo(title: str, min_width: int = 900) -> tuple[Image.Image, str] | None:
    """Lead image of an English Wikipedia article, only if it is a free Commons file."""
    if not title:
        return None
    try:
        r = requests.get("https://en.wikipedia.org/w/api.php", headers=UA, timeout=20, params={
            "action": "query", "format": "json", "prop": "pageimages", "piprop": "name",
            "titles": title, "redirects": 1})
        page = next(iter(r.json()["query"]["pages"].values()))
        name = page.get("pageimage")
        if not name:
            return None
        files = _commons_files({"titles": f"File:{name}"}, min_width)
        if files:
            img = _download(files[0]["url"])
            if img:
                return img, files[0]["credit"]
    except Exception as exc:
        print(f"[visuals] wiki lead photo failed for {title}: {exc}")
    return None


def person_photo(name: str, wiki_title: str = "") -> tuple[Image.Image, str] | None:
    """A free-licence photo of a named person: their Wikipedia lead image, else a Commons file named after them."""
    hit = wiki_lead_photo(wiki_title or name, min_width=450)
    if hit:
        return hit
    last = name.split("(")[0].split()[-1]
    for q in (name, f'"{name}"', f"{name} portrait"):
        hit = commons_search(q, min_width=450, must_contain=last)
        if hit:
            return hit
    print(f"[visuals] no free photo of {name}")
    return None


def find_photo(queries: list[str], wiki_title: str = "", person: str = "") -> tuple[Image.Image, str] | None:
    if person:
        return person_photo(person, wiki_title)
    if wiki_title:
        hit = wiki_lead_photo(wiki_title)
        if hit:
            return hit
    for q in [q for q in queries if q]:
        hit = pexels(q) or commons_search(q)
        if hit:
            return hit
    return None
