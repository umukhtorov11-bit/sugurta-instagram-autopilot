"""Video maker: free stock footage (Pixabay, optional Pexels) + branded text overlays + music -> MP4.

Reel:            1080x1920, several captioned scenes, 15-30 s.
Video carousel:  1080x1350 opening clip with the headline (news style), then image slides.
"""
import json
import os
import random
import subprocess
import tempfile
from pathlib import Path

import requests

from . import brain, config
from .models import Scene
from .render import ICONS, ICON_FONT, reel_cover, video_overlay

PIXABAY_KEY = os.getenv("PIXABAY_API_KEY", "")
PEXELS_KEY = os.getenv("PEXELS_API_KEY", "")
USED = config.STATE / "used_footage.json"
MUSIC_DIR = config.ASSETS / "music"
FPS = 30


def _ff(*args):
    subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *args], check=True)


# --- Footage ---------------------------------------------------------------
def _used() -> set:
    return set(json.loads(USED.read_text())) if USED.exists() else set()


def _mark_used(key: str):
    used = _used()
    used.add(key)
    USED.parent.mkdir(parents=True, exist_ok=True)
    USED.write_text(json.dumps(sorted(used)))


def _download(url: str, dest: Path) -> Path:
    with requests.get(url, stream=True, timeout=180) as resp:
        resp.raise_for_status()
        with open(dest, "wb") as fh:
            for chunk in resp.iter_content(1 << 20):
                fh.write(chunk)
    return dest


# Quick text filter on Pixabay tags before the visual check (see brain.AUDIENCE_RULES)
BLOCKED_TAGS = {
    "dollar", "dollars", "euro", "euros", "usd", "cash", "banknote", "banknotes", "bills", "currency",
    "girl", "girls", "woman", "women", "child", "children", "kid", "kids", "baby", "model", "fashion",
    "beauty", "bikini", "swimsuit", "beach", "lingerie", "bed", "bedroom", "couple", "kiss", "love",
    "romance", "wedding", "party", "wine", "beer", "alcohol", "bar", "nightclub", "cocktail",
    "church", "christmas", "cross", "flag", "america", "usa", "new york", "tokyo", "japan", "china",
    "london", "paris", "europe", "india", "dance", "dancing",
}


def _thumb(url: str) -> tuple[bytes, str] | None:
    try:
        r = requests.get(url, timeout=20)
        mime = r.headers.get("content-type", "").split(";")[0].strip()
        if r.status_code == 200 and mime in ("image/jpeg", "image/png", "image/webp", "image/gif"):
            return r.content, mime
    except requests.RequestException:
        pass
    return None


def _pixabay(query: str, portrait: bool, dest: Path, scene_text: str = "") -> Path | None:
    """Pixabay videos (Pixabay Content License: free to use, no attribution)."""
    if not PIXABAY_KEY:
        return None
    r = requests.get("https://pixabay.com/api/videos/", timeout=30,
                     params={"key": PIXABAY_KEY, "q": query[:100], "per_page": 30,
                             "safesearch": "true", "video_type": "film"})
    if r.status_code != 200:
        return None
    used = _used()
    candidates = []
    for hit in r.json().get("hits", []):
        key = f"pixabay:{hit['id']}"
        if key in used or hit.get("duration", 0) < 4:
            continue
        sizes = [v for v in (hit.get("videos") or {}).values() if v.get("url") and v.get("height")]
        if not sizes:
            continue
        tags = {t.strip().lower() for t in hit.get("tags", "").split(",")}
        if tags & BLOCKED_TAGS:
            continue
        vertical = any(v["height"] > v["width"] for v in sizes)
        # vertical clips first for Reels; prefer ~1080p files (4K is slow to download)
        good = [v for v in sizes if 1000 <= min(v["height"], v["width"]) <= 1440] or sizes
        best = max(good, key=lambda v: v["height"])
        thumb = next((v.get("thumbnail") for v in sizes if v.get("thumbnail")), None)
        candidates.append(((vertical == portrait), best["height"], key, best["url"], thumb))
    candidates.sort(key=lambda c: (c[0], c[1]), reverse=True)
    # Claude looks at up to 8 previews and picks one that suits the audience (or none)
    shortlist = [(c, t) for c in candidates[:12] if c[4] and (t := _thumb(c[4]))][:8]
    if not shortlist:
        return None
    pick = brain.pick_clip(scene_text or query, [t for _, t in shortlist])
    if pick < 0:
        return None
    _, _, key, url, _ = shortlist[pick][0]
    _download(url, dest)
    _mark_used(key)
    return dest


def _pexels(query: str, portrait: bool, dest: Path) -> Path | None:
    """Optional second source (Pexels License, free to use)."""
    if not PEXELS_KEY:
        return None
    r = requests.get("https://api.pexels.com/videos/search", timeout=30,
                     headers={"Authorization": PEXELS_KEY},
                     params={"query": query, "orientation": "portrait" if portrait else "landscape",
                             "per_page": 20, "size": "medium"})
    if r.status_code != 200:
        return None
    used = _used()
    for v in r.json().get("videos", []):
        key = f"pexels:{v['id']}"
        if key in used or v.get("duration", 0) < 4:
            continue
        files = [f for f in v["video_files"] if f.get("file_type") == "video/mp4" and (f.get("height") or 0) >= 1000]
        if not files:
            continue
        _download(min(files, key=lambda f: f["height"])["link"], dest)
        _mark_used(key)
        return dest
    return None


def find_footage(query: str, portrait: bool, dest: Path, scene_text: str = "") -> Path | None:
    """Free-to-use stock clip that passed the audience check, or None (brand background is used)."""
    for source in (_pixabay,):  # Pexels has no preview check yet, so it is not used for now
        try:
            clip = source(query, portrait, dest, scene_text)
        except requests.RequestException:
            clip = None
        if clip:
            return clip
    return None


def _fallback_background(w: int, h: int, seconds: float, out: Path, seed: int):
    """Animated brand background used when no stock clip is found."""
    from PIL import Image, ImageDraw, ImageFont
    rnd = random.Random(seed)
    icon = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(icon)
    f = ImageFont.truetype(ICON_FONT, int(w * 0.75))
    name = rnd.choice(["shield-check", "umbrella", "landmark", "chart-line", "hand-coins", "house", "car"])
    d.text((w * 0.12, h * 0.12), chr(ICONS[name]), font=f, fill=(255, 255, 255, 22))
    png = out.with_suffix(".icon.png")
    icon.save(png)
    _ff("-f", "lavfi", "-i",
        f"gradients=s={w}x{h}:c0=0x081B38:c1=0x0E3460:c2=0x14467F:n=3:speed=0.015:rate={FPS}",
        "-loop", "1", "-i", str(png),
        "-filter_complex", f"[1:v]scale=iw*1.08:-1,zoompan=z='min(zoom+0.0007,1.15)':d={int(seconds * FPS)}:s={w}x{h}:fps={FPS}[ic];[0:v][ic]overlay=0:0",
        "-t", str(seconds), "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", str(out))
    return out


# --- Composition -----------------------------------------------------------
def render_scene(scene: Scene, w: int, h: int, work: Path, i: int, arrows: bool) -> Path:
    seconds = max(3, min(8, scene.seconds))
    clip = find_footage(scene.footage_query, portrait=h > w, dest=work / f"src_{i}.mp4", scene_text=scene.text)
    if clip is None:
        clip = _fallback_background(w, h, seconds, work / f"bg_{i}.mp4", seed=i + len(scene.text))
    overlay = work / f"ov_{i}.png"
    video_overlay(scene.text, w, h, show_arrows=arrows).save(overlay)
    out = work / f"scene_{i}.mp4"
    # no fade on the first scene: its first frame is what Instagram shows before the cover loads
    fade = ""  # hard cuts: a dip to black between scenes looks like a glitch on Reels
    if i == 0:  # clean background still (no text) for the cover image
        _ff("-ss", "1", "-i", str(clip), "-frames:v", "1", "-vf",
            f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}", str(work / "cover_bg.jpg"))
    _ff("-stream_loop", "-1", "-i", str(clip), "-loop", "1", "-i", str(overlay),
        "-filter_complex",
        f"[0:v]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1,fps={FPS},"
        f"eq=brightness=-0.04:saturation=0.9[bg];"
        f"[bg][1:v]overlay=0:0{fade},format=yuv420p[v]",
        "-map", "[v]", "-t", str(seconds), "-an",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-maxrate", "4M", "-bufsize", "8M",
        "-r", str(FPS), str(out))
    return out


def _add_audio(video: Path, out: Path):
    tracks = sorted(MUSIC_DIR.glob("*.mp3")) if MUSIC_DIR.exists() else []
    dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                str(video)], capture_output=True, text=True, check=True).stdout.strip())
    if tracks:
        music = random.choice(tracks)
        _ff("-i", str(video), "-stream_loop", "-1", "-i", str(music),
            "-filter_complex", f"[1:a]volume=0.6,afade=t=in:d=0.5,afade=t=out:st={max(dur - 1.2, 0)}:d=1.2[a]",
            "-map", "0:v", "-map", "[a]", "-t", str(dur), "-c:v", "copy", "-c:a", "aac", "-b:a", "160k",
            "-movflags", "+faststart", str(out))
    else:  # silent track: Instagram processes videos with audio more reliably
        _ff("-i", str(video), "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
            "-map", "0:v", "-map", "1:a", "-t", str(dur), "-c:v", "copy", "-c:a", "aac",
            "-movflags", "+faststart", str(out))


def make_video(scenes: list[Scene], out: Path, reel: bool) -> Path:
    w, h = (1080, 1920) if reel else (1080, 1350)
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        parts = [render_scene(s, w, h, work, i, arrows=not reel) for i, s in enumerate(scenes)]
        listing = work / "list.txt"
        listing.write_text("".join(f"file '{p}'\n" for p in parts))
        joined = work / "joined.mp4"
        _ff("-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", str(joined))
        _add_audio(joined, out)
        bg = work / "cover_bg.jpg"
        if reel and bg.exists():
            from PIL import Image
            reel_cover(Image.open(bg), scenes[0].text).save(out.parent / "cover.jpg", "JPEG", quality=92)
    return out
