"""Onlypult Public API: used to publish Reels when Instagram's own API rejects them."""
import os
import re

import requests

BASE = "https://api.onlypult.com/v1"


def _h():
    return {"Authorization": f"Bearer {os.environ['ONLYPULT_API_KEY']}"}


def probe() -> None:
    """Print connected profiles and the API's documented paths (no secrets)."""
    r = requests.get(f"{BASE}/profiles", headers=_h(), timeout=30)
    print("[onlypult] profiles", r.status_code, r.text[:1500])
    for url in ("https://onlypult.com/dev/api.html", "https://onlypult.com/dev/index.html"):
        try:
            html = requests.get(url, timeout=30).text
            specs = set(re.findall(r'["\']([^"\']+\.(?:json|ya?ml))["\']', html))
            print("[onlypult] spec links on", url, specs)
            for s in specs:
                full = s if s.startswith("http") else requests.compat.urljoin(url, s)
                txt = requests.get(full, timeout=30).text
                paths = re.findall(r'"(/v1/[^"]+|/[a-z_/{}]+)"\s*:\s*\{', txt)
                print("[onlypult] spec", full, len(txt), "paths:", sorted(set(paths))[:60])
                for kw in ("media", "reel", "video", "upload"):
                    for m in re.finditer(kw, txt, re.I):
                        print(f"[onlypult] ...{txt[max(0, m.start()-150):m.start()+250]!r}")
                        break
        except Exception as exc:
            print("[onlypult] spec fetch failed", url, exc)
