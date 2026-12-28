"""SCHEDULE & POST + read stats, through the official Instagram API."""
import time

import requests

from . import config

BASE = f"https://{config.GRAPH_HOST}/{config.GRAPH_VERSION}"


def _call(method: str, path: str, **params):
    params["access_token"] = config.IG_ACCESS_TOKEN
    r = requests.request(method, f"{BASE}/{path}", params=params, timeout=60)
    data = r.json()
    if r.status_code >= 400 or "error" in data:
        raise RuntimeError(f"Instagram API error on {path}: {data.get('error', data)}")
    return data


class ContainerFailed(RuntimeError):
    """Instagram could not process an uploaded file. Nothing was published, so trying again is safe."""


def _wait_ready(container_id: str, tries: int = 30):
    for _ in range(tries):
        info = _call("GET", container_id, fields="status_code,status")
        status = info.get("status_code")
        if status == "FINISHED":
            return
        if status in ("ERROR", "EXPIRED"):
            raise ContainerFailed(f"Container {container_id} failed: {info.get('status') or status}")
        time.sleep(5)
    raise TimeoutError(f"Container {container_id} not ready")


def _wait_public(url: str, tries: int = 12):
    """The CDN can serve an error page for a minute after a new commit; Instagram then rejects the
    file ("Only photo or video can be accepted", code 9004). Wait until it serves real media."""
    for _ in range(tries):
        try:
            r = requests.head(url, timeout=20, allow_redirects=True)
            kind = r.headers.get("content-type", "")
            if r.status_code == 200 and kind.startswith(("image/", "video/")):
                return
        except requests.RequestException:
            pass
        time.sleep(10)
    print(f"::warning::{url} is still not served as media; trying anyway")


def _item(uid: str, url: str, **extra) -> str:
    _wait_public(url)
    for attempt in range(3):
        try:
            if url.lower().endswith(".mp4"):
                return _call("POST", f"{uid}/media", media_type="VIDEO", video_url=url, **extra)["id"]
            return _call("POST", f"{uid}/media", image_url=url, **extra)["id"]
        except RuntimeError as e:
            if "9004" not in str(e) or attempt == 2:
                raise
            print(f"Instagram could not fetch {url} yet; retrying in 30 s")
            time.sleep(30)


def publish(media_urls: list[str], caption: str) -> str:
    """Publish one image, or a carousel of images and/or .mp4 videos. Returns the media id."""
    uid = config.IG_USER_ID
    if len(media_urls) == 1:
        cid = _item(uid, media_urls[0], caption=caption)
    else:
        children = []
        for url in media_urls[:10]:
            child = _item(uid, url, is_carousel_item="true")
            _wait_ready(child, tries=60)
            children.append(child)
        cid = _call("POST", f"{uid}/media", media_type="CAROUSEL",
                    children=",".join(children), caption=caption)["id"]
    _wait_ready(cid, tries=60)
    return _call("POST", f"{uid}/media_publish", creation_id=cid)["id"]


def publish_reel(video_url: str, caption: str, cover_url: str | None = None) -> str:
    uid = config.IG_USER_ID
    _wait_public(video_url)
    if cover_url:
        _wait_public(cover_url)
    extra = {"cover_url": cover_url} if cover_url else {}
    for attempt in range(3):  # Instagram sometimes fails to process a good file; a new upload usually works
        cid = _call("POST", f"{uid}/media", media_type="REELS", video_url=video_url,
                    caption=caption, share_to_feed="true", **extra)["id"]
        try:
            _wait_ready(cid, tries=90)
            break
        except ContainerFailed as e:
            print(f"::warning::{e} (attempt {attempt + 1} of 3)")
            if attempt == 2:
                raise
            time.sleep(60)
    return _call("POST", f"{uid}/media_publish", creation_id=cid)["id"]


def insights(media_id: str) -> dict:
    out = {}
    try:
        data = _call("GET", f"{media_id}/insights", metric="reach,likes,comments,saved,shares,views")
        for m in data.get("data", []):
            out[m["name"]] = (m.get("values") or [{}])[0].get("value", m.get("total_value", {}).get("value"))
    except RuntimeError as e:
        out["error"] = str(e)[:200]
    return out


def assigned_accounts() -> list[dict]:
    """Instagram account(s) this token can manage (to check IG_USER_ID)."""
    if config.TOKEN_KIND == "instagram":
        me = _call("GET", "me", fields="user_id,username")
        return [{"id": me.get("user_id", me.get("id")), "username": me.get("username")}]
    return _call("GET", "me/assigned_instagram_accounts", fields="id,username").get("data", [])


def refresh_token() -> str | None:
    """Instagram user tokens last 60 days; refreshing (allowed once the token is
    24 h old) returns a new 60-day token. Facebook system-user tokens need nothing."""
    if config.TOKEN_KIND != "instagram":
        return None
    r = requests.get(f"https://{config.GRAPH_HOST}/refresh_access_token",
                     params={"grant_type": "ig_refresh_token", "access_token": config.IG_ACCESS_TOKEN},
                     timeout=60)
    data = r.json()
    if r.status_code >= 400 or "access_token" not in data:
        raise RuntimeError(f"Token refresh failed: {data.get('error', data)}")
    return data["access_token"]
