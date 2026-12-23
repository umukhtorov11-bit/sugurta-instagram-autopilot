"""YouTube cross-posting: every post published on Instagram also goes to YouTube as a Short.

Reels are uploaded as they are (1080x1920). Image posts, carousels and video carousels are
turned into a vertical slideshow Short (each slide centred on the brand background, with music).

Needs three secrets (see README, "YouTube"): YT_CLIENT_ID, YT_CLIENT_SECRET, YT_REFRESH_TOKEN.
Without them, nothing is uploaded and Instagram posting carries on as before.
"""
import json
import re
import subprocess
import tempfile
from pathlib import Path

import requests

from . import config

TOKEN_URL = "https://oauth2.googleapis.com/token"
UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3/videos"
THUMBNAIL_URL = "https://www.googleapis.com/upload/youtube/v3/thumbnails/set"
W, H = 1080, 1920


def enabled() -> bool:
    return bool(config.YT_CLIENT_ID and config.YT_CLIENT_SECRET and config.YT_REFRESH_TOKEN)


def _access_token() -> str:
    r = requests.post(TOKEN_URL, data={
        "client_id": config.YT_CLIENT_ID,
        "client_secret": config.YT_CLIENT_SECRET,
        "refresh_token": config.YT_REFRESH_TOKEN,
        "grant_type": "refresh_token",
    }, timeout=30)
    if r.status_code != 200:
        raise RuntimeError(f"YouTube sign-in failed ({r.status_code}): {r.text[:300]}")
    return r.json()["access_token"]


# --- Building the Short -----------------------------------------------------
def _ff(*args):
    subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *args], check=True)


def _frame() -> "Image.Image":
    """Vertical brand background; slides (which carry their own logo) sit in the middle."""
    from PIL import Image
    from .render import C
    grad = Image.new("RGB", (1, H))
    for y in range(H):
        t = y / (H - 1)
        grad.putpixel((0, y), tuple(int(a + (b - a) * t) for a, b in zip(C["bg_top"], C["bg_bottom"])))
    return grad.resize((W, H))


def _seconds(text: str) -> float:
    """Reading time for a slide: 3 s minimum, about 15 characters a second, 8 s maximum."""
    return max(3.0, min(8.0, 2.0 + len(text) / 15))


def build_short(folder: Path, media: list[Path], post: dict) -> Path:
    """Returns the vertical MP4 to upload. Reels go as they are."""
    if len(media) == 1 and media[0].name == "reel.mp4":
        return media[0]
    from PIL import Image
    from .video import _add_audio
    out = folder / "short.mp4"
    slides = post.get("slides", [])
    texts = [" ".join([s.get("title", ""), s.get("body", ""), " ".join(s.get("bullets", []))]) for s in slides]
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        frame = work / "frame.png"
        _frame().save(frame)
        parts = []
        image_i = 0
        for i, m in enumerate(media):
            part = work / f"part_{i}.mp4"
            if m.suffix == ".mp4":  # opening clip of a video carousel, 1080x1350
                _ff("-loop", "1", "-i", str(frame), "-i", str(m), "-filter_complex",
                    f"[1:v]scale={W}:-2,setsar=1[c];[0:v][c]overlay=0:(H-h)/2:shortest=1,fps=30,format=yuv420p[v]",
                    "-map", "[v]", "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
                    "-maxrate", "6M", "-bufsize", "12M", str(part))
            else:
                # image slides match post["slides"] one to one (a video carousel's slides follow its clip)
                secs = _seconds(texts[image_i]) if image_i < len(texts) else 5.0
                if image_i == 0 and not any(x.suffix == ".mp4" for x in media):
                    secs = min(secs, 4.0)  # cover slide: short hook
                img = Image.open(frame).convert("RGB")
                sl = Image.open(m).convert("RGB")
                sl = sl.resize((W, round(sl.height * W / sl.width)))
                img.paste(sl, (0, (H - sl.height) // 2))
                still = work / f"still_{i}.jpg"
                img.save(still, "JPEG", quality=93)
                _ff("-loop", "1", "-i", str(still), "-t", f"{secs:.1f}", "-vf", "fps=30,format=yuv420p",
                    "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-tune", "stillimage", str(part))
                image_i += 1
            parts.append(part)
        listing = work / "list.txt"
        listing.write_text("".join(f"file '{p}'\n" for p in parts))
        joined = work / "joined.mp4"
        _ff("-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", str(joined))
        _add_audio(joined, out)
    return out


# --- Title and description ---------------------------------------------------
def _clean(text: str) -> str:
    return re.sub(r"[<>*]", "", text).strip()  # YouTube rejects < and >


def title_for(post: dict, caption: str) -> str:
    if post.get("scenes"):
        base = post["scenes"][0]["text"]
    elif post.get("slides"):
        base = post["slides"][0]["title"]
    else:
        base = caption.split("\n", 1)[0]
    base = _clean(base)
    suffix = " #Shorts"
    limit = 100 - len(suffix)
    if len(base) > limit:
        base = base[: limit - 1].rsplit(" ", 1)[0] + "…"
    return base + suffix


def description_for(caption: str, post: dict) -> str:
    text = _clean(caption)
    if not config.IG_PAUSED:
        text += f"\n\nInstagram: https://www.instagram.com/{config.HANDLE.lstrip('@')}/"
    if post.get("sources"):
        text += "\n\nManbalar:\n" + "\n".join(post["sources"][:5])
    return text.encode("utf-8")[:4900].decode("utf-8", "ignore")


def tags_for(post: dict) -> list[str]:
    tags, total = [], 0
    for h in post.get("hashtags", []):
        t = h.lstrip("#")
        if t and total + len(t) + 2 < 450:
            tags.append(t)
            total += len(t) + 2
    return list(dict.fromkeys(tags + ["sugurta", "Shorts"]))


# --- Upload -----------------------------------------------------------------
def upload(video: Path, title: str, description: str, tags: list[str], synthetic: bool = False,
           publish_at: str = "") -> dict:
    """synthetic=True declares realistic AI-made content (YouTube's altered-content disclosure).
    publish_at (RFC 3339, e.g. 2026-12-23T05:00:00Z) keeps the video private until YouTube publishes it then."""
    token = _access_token()
    meta = {
        "snippet": {"title": title, "description": description, "tags": tags,
                    "categoryId": config.YT_CATEGORY, "defaultLanguage": "uz", "defaultAudioLanguage": "uz"},
        "status": {"privacyStatus": config.YT_PRIVACY, "selfDeclaredMadeForKids": False,
                   "embeddable": True},
    }
    if synthetic:
        meta["status"]["containsSyntheticMedia"] = True
    if publish_at:
        meta["status"].update(privacyStatus="private", publishAt=publish_at)
    size = video.stat().st_size
    r = requests.post(f"{UPLOAD_URL}?uploadType=resumable&part=snippet,status",
                      headers={"Authorization": f"Bearer {token}",
                               "Content-Type": "application/json; charset=UTF-8",
                               "X-Upload-Content-Type": "video/mp4",
                               "X-Upload-Content-Length": str(size)},
                      data=json.dumps(meta), timeout=60)
    if r.status_code != 200:
        raise RuntimeError(f"YouTube upload refused ({r.status_code}): {r.text[:400]}")
    with video.open("rb") as f:
        r2 = requests.put(r.headers["Location"], data=f,
                          headers={"Authorization": f"Bearer {token}", "Content-Type": "video/mp4"},
                          timeout=900)
    if r2.status_code not in (200, 201):
        raise RuntimeError(f"YouTube upload failed ({r2.status_code}): {r2.text[:400]}")
    body = r2.json()
    status = body.get("status", {})
    return {"id": body["id"], "privacy": status.get("privacyStatus", ""),
            **({"publish_at": status.get("publishAt", "")} if publish_at else {})}


def set_thumbnail(video_id: str, image: Path):
    r = requests.post(THUMBNAIL_URL, params={"videoId": video_id, "uploadType": "media"},
                      headers={"Authorization": f"Bearer {_access_token()}", "Content-Type": "image/jpeg"},
                      data=image.read_bytes(), timeout=120)
    if r.status_code != 200:
        raise RuntimeError(f"YouTube thumbnail refused ({r.status_code}): {r.text[:400]}")


def crosspost(folder: Path, record: dict) -> dict:
    """Builds and uploads the Short for one published Instagram post. Returns what to store."""
    post = record["post"]
    media = sorted(p for p in folder.iterdir() if p.suffix in (".jpg", ".mp4")
                   and not p.name.startswith(("cover", "short")))
    caption = (folder / "caption.txt").read_text()
    video = build_short(folder, media, post)
    title, description = title_for(post, caption), description_for(caption, post)
    own = folder / "youtube.json"  # optional title and description written only for YouTube
    if own.exists():
        meta = json.loads(own.read_text())
        title, description = meta["title"], meta["description"]
    res = upload(video, title, description, tags_for(post))
    if res["privacy"] and res["privacy"] != config.YT_PRIVACY:
        print(f"::warning::YouTube kept the video {res['privacy']}: the Google Cloud project has not passed "
              "YouTube's API audit yet, so uploads stay private until it does (see README, YouTube step 6).")
    print(f"YouTube: https://youtube.com/shorts/{res['id']} ({res['privacy']})")
    return res
