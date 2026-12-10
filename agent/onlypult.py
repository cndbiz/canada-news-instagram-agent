"""Onlypult Public API: used to publish Reels when Instagram's own API rejects them."""
import os
import re
import time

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


def _req(method: str, path: str, **kw) -> dict:
    r = requests.request(method, f"{BASE}{path}", headers=_h(), timeout=120, **kw)
    if r.status_code >= 400:
        raise RuntimeError(f"Onlypult {method} {path} {r.status_code}: {r.text[:400]}")
    return r.json() if r.text else {}


def create_reel(profile_id: str, video_url: str, caption: str, draft: bool = False) -> dict:
    """Create an Instagram Reel on Onlypult from a public video URL; publishes now unless draft."""
    body = {
        "profile_ids": [str(profile_id)],
        "content": caption,
        "media_urls": [video_url],
        "platform_options": {"instagram": {"is_reels": True}},
    }
    body["is_draft" if draft else "publish_now"] = True
    return _one(_req("POST", "/posts", json=body)["data"])


def _one(data):
    """POST /posts answers with one post per profile (a list); GET answers with one."""
    return data[0] if isinstance(data, list) else data


def get_post(post_id: str) -> dict:
    return _one(_req("GET", f"/posts/{post_id}")["data"])


def list_posts(**params) -> list:
    return _req("GET", "/posts", params=params).get("data", [])


def delete_post(post_id: str) -> None:
    requests.delete(f"{BASE}/posts/{post_id}", headers=_h(), timeout=60)


def publish_reel(profile_id: str, video_url: str, caption: str, wait_s: int = 600) -> str:
    """Publish a Reel through Onlypult and wait for the outcome. Returns the Onlypult post id.

    Raises RuntimeError if Onlypult reports the post failed. If it is still in progress when
    the wait ends, it returns anyway: Onlypult keeps going, and posting a fallback would duplicate it.
    """
    post = create_reel(profile_id, video_url, caption)
    pid = post["id"]
    print(f"[onlypult] created post {pid} status={post.get('status')}")
    deadline = time.time() + wait_s
    while time.time() < deadline:
        time.sleep(20)
        post = get_post(pid)
        status = post.get("status")
        if status == "published":
            print(f"[onlypult] {pid} published")
            return pid
        if status == "failed":
            raise RuntimeError(f"Onlypult post {pid} failed: {post.get('error_code')} {post.get('error')}")
    print(f"[onlypult] {pid} still {post.get('status')} after {wait_s}s; leaving it to Onlypult")
    return pid
