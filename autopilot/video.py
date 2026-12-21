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


# --- Still photos (Ken Burns) ---------------------------------------------------
UA = {"User-Agent": "SugurtaOlamiAutopilot/1.0 (Instagram content bot; contact via GitHub repo)"}
OK_LICENSES = ("cc0", "public domain", "cc by", "cc-by", "pd")


def _strip_html(x: str) -> str:
    import re
    return re.sub(r"<[^>]+>", "", x or "").strip()


def _pixabay_photo(query: str, scene_text: str, dest: Path, person: str | None, note: str = ""):
    if not PIXABAY_KEY:
        return None
    r = requests.get("https://pixabay.com/api/", timeout=30,
                     params={"key": PIXABAY_KEY, "q": query[:100], "image_type": "photo",
                             "orientation": "vertical", "safesearch": "true", "per_page": 30})
    if r.status_code != 200:
        return None
    blocked = BLOCKED_TAGS | {"pork", "bacon", "ham", "salami", "pig", "beer"}
    hits = [h for h in r.json().get("hits", [])
            if not ({t.strip().lower() for t in h.get("tags", "").split(",")} & blocked)]
    shortlist = [(h, t) for h in hits[:12] if (t := _thumb(h.get("webformatURL", "")))][:8]
    if not shortlist:
        return None
    pick = brain.pick_clip(scene_text, [t for _, t in shortlist], person=person, note=note)
    if pick < 0:
        return None
    _download(shortlist[pick][0]["largeImageURL"], dest)
    return dest, ""  # Pixabay Content License: no attribution required


def _commons_photo(search: str, scene_text: str, dest: Path, person: str | None, note: str = ""):
    """Freely licensed photo from Wikimedia Commons, with the credit its licence requires."""
    r = requests.get("https://commons.wikimedia.org/w/api.php", headers=UA, timeout=30, params={
        "action": "query", "format": "json", "generator": "search", "gsrsearch": search,
        "gsrnamespace": 6, "gsrlimit": 25, "prop": "imageinfo",
        "iiprop": "url|mime|extmetadata", "iiurlwidth": 1080})
    if r.status_code != 200:
        return None
    pages = (r.json().get("query") or {}).get("pages", {}).values()
    cands = []
    for pg in pages:
        ii = (pg.get("imageinfo") or [{}])[0]
        meta = ii.get("extmetadata") or {}
        lic = _strip_html((meta.get("LicenseShortName") or {}).get("value", ""))
        if ii.get("mime") not in ("image/jpeg", "image/png") or not lic.lower().startswith(OK_LICENSES):
            continue
        if "nd" in lic.lower().replace("-", " ").split():  # no-derivatives licences can't take text overlays
            continue
        author = _strip_html((meta.get("Artist") or {}).get("value", "")) or "Wikimedia Commons"
        cands.append((ii.get("thumburl") or ii["url"], f"Foto: {author[:40]}, {lic}, Wikimedia Commons",
                      pg.get("title", "")))
    shortlist = [(c, t) for c in cands[:12] if (t := _thumb_ua(c[0]))][:8]
    print(f"Commons '{search}': {len(pages)} files, {len(cands)} freely licensed, {len(shortlist)} previews")
    if not shortlist:
        return None
    pick = brain.pick_clip(scene_text, [t for _, t in shortlist], person=person, note=note,
                           labels=[c[2] for c, _ in shortlist])
    if pick < 0:
        return None
    url, credit, _title = shortlist[pick][0]
    with requests.get(url, headers=UA, timeout=60) as resp:
        resp.raise_for_status()
        dest.write_bytes(resp.content)
    return dest, credit


def _thumb_ua(url: str):
    try:
        r = requests.get(url, headers=UA, timeout=20)
        mime = r.headers.get("content-type", "").split(";")[0].strip()
        if r.status_code == 200 and mime in ("image/jpeg", "image/png"):
            return r.content, mime
    except requests.RequestException:
        pass
    return None


def find_still(spec: dict, scene_text: str, dest: Path):
    """spec: {"source": "pixabay:<query>" | "commons:<search>", "person": optional name}."""
    kind, _, q = spec.get("source", "").partition(":")
    person = spec.get("person")
    try:
        if kind == "pixabay":
            for query in q.split("|"):  # "a|b" = try several searches in order
                got = _pixabay_photo(query.strip(), scene_text, dest, person, spec.get("note", ""))
                if got:
                    return got
            return None
        if kind == "commons":
            for query in q.split("|"):
                got = _commons_photo(query.strip(), scene_text, dest, person, spec.get("note", ""))
                if got:
                    return got
            return None
    except requests.RequestException as e:
        print(f"Photo source failed ({kind}): {e}")
    return None


def _still_to_clip(img: Path, w: int, h: int, seconds: float, out: Path) -> Path:
    """Slow push-in on a photo."""
    frames = int(seconds * FPS)
    _ff("-loop", "1", "-i", str(img), "-vf",
        f"scale={w * 2}:{h * 2}:force_original_aspect_ratio=increase,crop={w * 2}:{h * 2},"
        f"zoompan=z='1+0.08*on/{frames}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={w}x{h}:fps={FPS}",
        "-t", str(seconds), "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", str(out))
    return out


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
def render_scene(scene: Scene, w: int, h: int, work: Path, i: int, arrows: bool,
                 still: dict | None = None) -> tuple[Path, str]:
    """Returns the scene video and the photo credit to show (empty if none)."""
    seconds = max(3, min(8, scene.seconds))
    clip, credit = None, ""
    if still:
        got = find_still(still, scene.text, work / f"still_{i}.jpg")
        if got:
            img, credit = got
            clip = _still_to_clip(img, w, h, seconds, work / f"stillclip_{i}.mp4")
            from shutil import copyfile
            copyfile(img, work / f"still_src_{i}.jpg")
        else:
            print(f"No acceptable photo for scene {i} ({still.get('source')}); using video footage")
    if clip is None:
        clip = find_footage(scene.footage_query, portrait=h > w, dest=work / f"src_{i}.mp4", scene_text=scene.text)
    if clip is None:
        clip = _fallback_background(w, h, seconds, work / f"bg_{i}.mp4", seed=i + len(scene.text))
    overlay = work / f"ov_{i}.png"
    video_overlay(scene.text, w, h, show_arrows=arrows, credit=credit).save(overlay)
    out = work / f"scene_{i}.mp4"
    # clean still (no text) of every scene, so the cover can use any of them
    src = work / f"still_src_{i}.jpg"
    if not src.exists():
        _ff("-ss", "1", "-i", str(clip), "-frames:v", "1", "-vf",
            f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}", str(src))
    _ff("-stream_loop", "-1", "-i", str(clip), "-loop", "1", "-i", str(overlay),
        "-filter_complex",
        f"[0:v]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1,fps={FPS},"
        f"eq=brightness=-0.04:saturation=0.9[bg];"
        f"[bg][1:v]overlay=0:0,format=yuv420p[v]",
        "-map", "[v]", "-t", str(seconds), "-an",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-maxrate", "4M", "-bufsize", "8M",
        "-r", str(FPS), str(out))
    return out, credit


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


def make_video(scenes: list[Scene], out: Path, reel: bool, stills: dict | None = None,
               cover_scene: int = 0) -> list[str]:
    """Builds the MP4 (and cover.jpg for Reels). stills: {scene index: photo spec}.
    Returns the photo credits used, for the caption."""
    w, h = (1080, 1920) if reel else (1080, 1350)
    out.parent.mkdir(parents=True, exist_ok=True)
    stills = stills or {}
    credits = []
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        parts, scene_credits = [], {}
        for i, s in enumerate(scenes):
            part, credit = render_scene(s, w, h, work, i, arrows=not reel, still=stills.get(i))
            parts.append(part)
            scene_credits[i] = credit
            if credit and credit not in credits:
                credits.append(credit)
        listing = work / "list.txt"
        listing.write_text("".join(f"file '{p}'\n" for p in parts))
        joined = work / "joined.mp4"
        _ff("-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", str(joined))
        _add_audio(joined, out)
        ci = cover_scene if 0 <= cover_scene < len(scenes) else 0
        bg = work / f"still_src_{ci}.jpg"
        if reel and bg.exists():
            from PIL import Image
            reel_cover(Image.open(bg), scenes[ci].text, scene_credits.get(ci, "")).save(
                out.parent / "cover.jpg", "JPEG", quality=92)
    return credits
