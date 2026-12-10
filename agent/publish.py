"""Publish a single image post through the Instagram API with Instagram Login."""
import time

import requests

BASE = "https://graph.instagram.com"
FB_BASE = "https://graph.facebook.com"


class Instagram:
    """Works with both token kinds:
    - Instagram-login tokens (start with "IG") -> graph.instagram.com
    - Facebook / system-user tokens from "Unified login" (start with "EAA") -> graph.facebook.com,
      which needs the Instagram account ID (IG_USER_ID)."""

    def __init__(self, token: str, version: str = "v24.0"):
        self.token = token
        self.facebook = not token.startswith("IG")
        self.base = f"{FB_BASE if self.facebook else BASE}/{version}"

    def _get(self, path, **params):
        r = requests.get(f"{self.base}/{path}", params={**params, "access_token": self.token}, timeout=30)
        if not r.ok:
            raise RuntimeError(f"Instagram GET {path} failed: {r.status_code} {r.text}")
        return r.json()

    def _post(self, path, **data):
        r = requests.post(f"{self.base}/{path}", data={**data, "access_token": self.token}, timeout=60)
        if not r.ok:
            raise RuntimeError(f"Instagram POST {path} failed: {r.status_code} {r.text}")
        return r.json()

    def me(self) -> dict:
        if self.facebook:
            import os
            uid = os.environ.get("IG_USER_ID", "")
            if not uid:
                raise RuntimeError("IG_USER_ID is required with a Facebook/system-user token")
            info = self._get(uid, fields="id,username,name")
            return {"user_id": info["id"], "username": info.get("username"), "name": info.get("name")}
        return self._get("me", fields="user_id,username,account_type")

    def publish_image(self, user_id: str, image_url: str, caption: str, tags: list[str] | None = None) -> str:
        extra = {"user_tags": user_tags(tags)} if tags else {}
        try:
            container = self._post(f"{user_id}/media", image_url=image_url, caption=caption, **extra)["id"]
        except RuntimeError as exc:
            if not extra:
                raise
            print("[publish] photo tags refused, posting without them:", str(exc)[:200])
            container = self._post(f"{user_id}/media", image_url=image_url, caption=caption)["id"]
        for _ in range(30):
            status = self._get(container, fields="status_code").get("status_code")
            if status == "FINISHED":
                break
            if status in ("ERROR", "EXPIRED"):
                raise RuntimeError(f"Instagram could not process the image (status {status})")
            time.sleep(5)
        media_id = self._post(f"{user_id}/media_publish", creation_id=container)["id"]
        link = self._get(media_id, fields="permalink").get("permalink", "")
        return link or media_id

    def refresh_token(self) -> dict:
        if self.facebook:
            return {"note": "system-user tokens do not expire; nothing to refresh"}
        r = requests.get(f"{BASE}/refresh_access_token",
                         params={"grant_type": "ig_refresh_token", "access_token": self.token}, timeout=30)
        r.raise_for_status()
        return r.json()


def _wait(ig: "Instagram", container: str, tries: int = 60, delay: int = 5) -> None:
    for _ in range(tries):
        status = ig._get(container, fields="status_code").get("status_code")
        if status == "FINISHED":
            return
        if status in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Instagram could not process media (status {status})")
        time.sleep(delay)
    raise RuntimeError("Instagram took too long to process media")


def _finish(ig: "Instagram", user_id: str, container: str) -> str:
    media_id = ig._post(f"{user_id}/media_publish", creation_id=container)["id"]
    try:
        return ig._get(media_id, fields="permalink").get("permalink") or media_id
    except RuntimeError:
        return media_id  # stories have no permalink


def user_tags(tags: list[str]) -> str:
    """Photo tags spread along the lower part of the image (handles were verified when drafting)."""
    import json
    n = len(tags)
    return json.dumps([{"username": h, "x": round((i + 1) / (n + 1), 2), "y": 0.85} for i, h in enumerate(tags)])


def publish_carousel(ig: "Instagram", user_id: str, image_urls: list[str], caption: str,
                     tags: list[str] | None = None) -> str:
    children = []
    for i, url in enumerate(image_urls[:10]):
        if i == 0 and tags:  # tag the subject on the cover slide
            try:
                cid = ig._post(f"{user_id}/media", image_url=url, is_carousel_item="true", user_tags=user_tags(tags))["id"]
                _wait(ig, cid)
                children.append(cid)
                continue
            except RuntimeError as exc:
                print("[publish] photo tags refused, cover without them:", str(exc)[:200])
        cid = ig._post(f"{user_id}/media", image_url=url, is_carousel_item="true")["id"]
        _wait(ig, cid)
        children.append(cid)
    parent = ig._post(f"{user_id}/media", media_type="CAROUSEL", children=",".join(children), caption=caption)["id"]
    _wait(ig, parent)
    return _finish(ig, user_id, parent)


def publish_reel(ig: "Instagram", user_id: str, video_path, caption: str, cover_url: str = "",
                 video_url: str = "") -> str:
    """Tries the resumable upload first; if Instagram rejects it, retries without the custom cover,
    then by letting Instagram fetch the video from its public URL."""
    attempts = [(cover_url, "")]
    if video_url:
        attempts.append(("", video_url))
    last = None
    for cover, url in attempts:
        try:
            return _publish_reel_once(ig, user_id, video_path, caption, cover, url)
        except RuntimeError as exc:
            last = exc
            print(f"[reel] attempt failed (cover={'yes' if cover else 'no'}, via={'url' if url else 'upload'}): {str(exc)[:200]}")
    raise last


def _publish_reel_once(ig: "Instagram", user_id: str, video_path, caption: str, cover_url: str = "",
                       video_url: str = "") -> str:
    """Uploads the video file directly (resumable upload), so it needs no public video host."""
    params = {"media_type": "REELS", "caption": caption}
    if cover_url:
        params["cover_url"] = cover_url
    if video_url:
        container = ig._post(f"{user_id}/media", video_url=video_url, **params)["id"]
    else:
        res = ig._post(f"{user_id}/media", upload_type="resumable", **params)
        container = res["id"]
        data = open(video_path, "rb").read()
        up = requests.post(
            res.get("uri") or f"https://rupload.facebook.com/ig-api-upload/{ig.base.rsplit('/', 1)[-1]}/{container}",
            headers={"Authorization": f"OAuth {ig.token}", "offset": "0", "file_size": str(len(data))},
            data=data, timeout=300,
        )
        if not up.ok:
            raise RuntimeError(f"Reel upload failed: {up.status_code} {up.text}")
    _wait(ig, container, tries=120, delay=5)
    for i in range(2):  # Reels sometimes report FINISHED a little before they can be published
        time.sleep(15 + 30 * i)
        try:
            return _finish(ig, user_id, container)
        except RuntimeError as exc:
            if i == 1 or '"is_transient":false' in str(exc):
                raise
            print(f"[reel] publish not ready yet, retrying: {str(exc)[:120]}")


def publish_story(ig: "Instagram", user_id: str, image_url: str) -> str:
    container = ig._post(f"{user_id}/media", media_type="STORIES", image_url=image_url)["id"]
    _wait(ig, container)
    return _finish(ig, user_id, container)
