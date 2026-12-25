"""Video maker: free stock footage (Pixabay, optional Pexels) + branded text overlays + music -> MP4.

Reel:            1080x1920, several captioned scenes, 15-30 s.
Video carousel:  1080x1350 opening clip with the headline (news style), then image slides.
"""
import json
import os
import random
import subprocess
import tempfile
from datetime import date, timedelta
from pathlib import Path

import requests

from . import brain, config
from .models import Scene
from .render import fit_photo, frame_layout, frame_panel, frame_text, reel_cover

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
    used = _used()
    blocked = BLOCKED_TAGS | {"pork", "bacon", "ham", "salami", "pig", "beer"}
    hits = [h for h in r.json().get("hits", [])
            if not ({t.strip().lower() for t in h.get("tags", "").split(",")} & blocked)
            and f"pixabay-photo:{h['id']}" not in used]
    shortlist = [(h, t) for h in hits[:12] if (t := _thumb(h.get("webformatURL", "")))][:8]
    if not shortlist:
        return None
    pick = brain.pick_clip(scene_text, [t for _, t in shortlist], person=person, note=note)
    if pick < 0:
        return None
    _download(shortlist[pick][0]["largeImageURL"], dest)
    _mark_used(f"pixabay-photo:{shortlist[pick][0]['id']}")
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


FILMS = config.ASSETS / "films"
USED_FILMS = config.STATE / "used_films.json"
FILM_REST_DAYS = 21  # the same film scene does not come back sooner
STAR_REST_DAYS = {"Chaplin": 7}  # nor the same star: the channel must not look like one actor's fan page
STAR_REST_DEFAULT = 3


def film_scenes() -> list[dict]:
    """Film scenes that are free to use now: [{id, shows, topics, credit}], without recently shown ones."""
    index = FILMS / "films.json"
    if not index.exists():
        return []
    used = json.loads(USED_FILMS.read_text()) if USED_FILMS.exists() else {}
    films = json.loads(index.read_text())
    age = lambda f: (date.today() - date.fromisoformat(used.get(f["id"], "2000-01-01"))).days
    resting = {f["star"] for f in films if age(f) < STAR_REST_DAYS.get(f["star"], STAR_REST_DEFAULT)}
    return [f for f in films if age(f) >= FILM_REST_DAYS and f["star"] not in resting]


def _film(film_id: str) -> tuple[Path, str] | None:
    for f in json.loads((FILMS / "films.json").read_text()) if (FILMS / "films.json").exists() else []:
        if f["id"] == film_id and (FILMS / f"{film_id}.mp4").exists():
            used = json.loads(USED_FILMS.read_text()) if USED_FILMS.exists() else {}
            used[film_id] = date.today().isoformat()
            USED_FILMS.parent.mkdir(parents=True, exist_ok=True)
            USED_FILMS.write_text(json.dumps(used, indent=1))
            return FILMS / f"{film_id}.mp4", f["credit"]
    return None


def _too_dark(img: Path) -> bool:
    """Murky pictures make the whole Reel look cheap, so they are not used."""
    from PIL import Image, ImageStat
    return ImageStat.Stat(Image.open(img).convert("L")).mean[0] < 45


def find_picture(scene: Scene, h: int, work: Path, i: int, still: dict | None) -> tuple[Path | None, str]:
    """Picture for a scene: the requested photo, else a stock photo, else a stock clip. (path, credit)"""
    portrait = h > 1500
    if scene.film and not still and (got := _film(scene.film)):
        return got
    if still:
        got = find_still(still, scene.text, work / f"still_{i}.jpg")
        if got:
            return got
        print(f"No acceptable photo for scene {i} ({still.get('source')}); searching stock")
    for query in filter(None, (scene.footage_query, scene.footage_alt)):
        got = find_still({"source": f"pixabay:{query}"}, scene.text, work / f"photo_{i}.jpg")
        if got and not _too_dark(got[0]):
            return got
        clip = find_footage(query, portrait, work / f"src_{i}.mp4", scene.text)
        if clip:
            _ff("-ss", "1", "-i", str(clip), "-frames:v", "1", str(work / f"check_{i}.jpg"))
            if not _too_dark(work / f"check_{i}.jpg"):
                return clip, ""
    return None, ""


def find_footage(query: str, portrait: bool, dest: Path, scene_text: str = "") -> Path | None:
    """Free-to-use stock clip that passed the audience check, or None."""
    for source in (_pixabay,):  # Pexels has no preview check yet, so it is not used for now
        try:
            clip = source(query, portrait, dest, scene_text)
        except requests.RequestException:
            clip = None
        if clip:
            return clip
    return None


# --- Composition -----------------------------------------------------------
XFADE = 0.4  # seconds the pictures dissolve into each other


def _background(src: Path | None, w: int, h: int, seconds: float, out: Path, zoom_in: bool = True) -> Path:
    """The picture part of the frame for one scene: a clip, a photo with a slow move, or plain navy."""
    from PIL import Image
    ph = frame_layout(h)["photo"]
    enc = ("-t", f"{seconds:.3f}", "-an", "-r", str(FPS), "-c:v", "libx264", "-preset", "veryfast",
           "-crf", "16", "-pix_fmt", "yuv420p", str(out))
    if src is None:
        _ff("-f", "lavfi", "-i", f"color=c=0x{'%02X%02X%02X' % config.COLORS['panel']}:s={w}x{ph}:r={FPS}", *enc)
    elif src.suffix == ".mp4":
        _ff("-stream_loop", "-1", "-i", str(src), "-vf",
            f"scale={w}:{ph}:force_original_aspect_ratio=increase:flags=lanczos,crop={w}:{ph}:(iw-ow)/2:(ih-oh)/3,"
            f"setsar=1,fps={FPS}", *enc)
    else:
        n = round(seconds * FPS)
        big = out.with_suffix(".jpg")
        # 3x size before the move, otherwise the slow zoom visibly shakes
        fit_photo(Image.open(src), w, h).resize((w * 3, ph * 3), Image.BICUBIC).save(big, quality=92)
        z = f"1+0.06*on/{n}" if zoom_in else f"1.06-0.06*on/{n}"
        _ff("-i", str(big), "-vf", f"zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
            f"d={n}:s={w}x{ph}:fps={FPS},setsar=1", *enc)
    return out


def _compose(clips: list[Path], texts: list, lengths: list[float], w: int, h: int, arrows: bool,
             work: Path, out: Path):
    """Dissolves the pictures under one steady panel; each headline rises in as its scene starts."""
    inputs, chain = [], []
    for c in clips:
        inputs += ["-i", str(c)]
    last, starts, t = "0:v", [0.0], 0.0
    for i in range(1, len(clips)):
        t += lengths[i - 1]
        starts.append(t)
        chain.append(f"[{last}][{i}:v]xfade=transition=fade:duration={XFADE}:offset={t:.3f}[x{i}]")
        last = f"x{i}"
    total = t + lengths[-1]
    panel = work / "panel.png"
    frame_panel(w, h, arrows).save(panel)
    k = len(clips)
    inputs += ["-loop", "1", "-r", str(FPS), "-i", str(panel)]
    chain.append(f"[{last}]pad={w}:{h}:0:0:color=0x{'%02X%02X%02X' % config.COLORS['panel']}[p]")
    chain.append(f"[p][{k}:v]overlay=0:0:format=rgb[v0]")
    for i, img in enumerate(texts):
        box = img.getbbox() or (0, 0, 2, 2)
        png = work / f"text_{i}.png"
        img.crop(box).save(png)
        inputs += ["-loop", "1", "-r", str(FPS), "-i", str(png)]
        a, b = starts[i], starts[i] + lengths[i]
        fx = "format=rgba"
        if i:  # the first headline is there from the very first frame
            fx += f",fade=t=in:st={a + 0.15:.3f}:d=0.3:alpha=1"
        if i < len(texts) - 1:
            fx += f",fade=t=out:st={b - 0.1:.3f}:d=0.2:alpha=1"
        rise = f"+34*pow(1-min(max((t-{a + 0.15:.3f})/0.45,0),1),3)" if i else ""
        chain.append(f"[{k + 1 + i}:v]{fx}[t{i}]")
        chain.append(f"[v{i}][t{i}]overlay=x={box[0]}:y='{box[1]}{rise}':format=rgb:"
                     f"enable='between(t,{a:.3f},{b + 0.1:.3f})'[v{i + 1}]")
    chain.append(f"[v{len(texts)}]scale=out_range=tv:out_color_matrix=bt709,format=yuv420p[v]")
    _ff(*inputs, "-filter_complex", ";".join(chain), "-map", "[v]", "-t", f"{total:.3f}", "-r", str(FPS),
        "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-maxrate", "8M", "-bufsize", "16M",
        "-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", str(out))


def _duration(video: Path) -> float:
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                 str(video)], capture_output=True, text=True, check=True).stdout.strip())


def _add_audio(video: Path, out: Path):
    tracks = sorted(MUSIC_DIR.glob("*.mp3")) if MUSIC_DIR.exists() else []
    dur = _duration(video)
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
               cover_scene: int = 0, source: str = "") -> list[str]:
    """Builds the MP4 (and cover.jpg for Reels). stills: {scene index: photo spec}.
    source: shown under scenes with a key number. Returns the photo credits used, for the caption."""
    from PIL import Image
    w, h = (1080, 1920) if reel else (1080, 1350)
    out.parent.mkdir(parents=True, exist_ok=True)
    stills = stills or {}
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        found = [find_picture(s, h, work, i, stills.get(i)) for i, s in enumerate(scenes)]
        have = [i for i, (p, _) in enumerate(found) if p]
        for i, (p, _) in enumerate(found):  # nothing fits: stay on the closest scene's picture
            if not p and have:
                found[i] = found[min(have, key=lambda j: abs(j - i))]
        longest = 12 if len(scenes) == 1 else 8
        lengths = [float(max(3, min(longest, s.seconds))) for s in scenes]
        if len(scenes) == 1 and found[0][0] and found[0][0].suffix == ".mp4":
            lengths[0] = max(5.0, min(lengths[0], _duration(found[0][0])))  # one unbroken shot, no visible loop
        clips, texts, notes = [], [], []
        for i, (s, (pic, credit)) in enumerate(zip(scenes, found)):
            tail = XFADE if i < len(scenes) - 1 else 0
            clips.append(_background(pic, w, h, lengths[i] + tail, work / f"bg_{i}.mp4", zoom_in=i % 2 == 0))
            notes.append(" · ".join(filter(None, (f"Manba: {source}" if s.figure and source else "", credit))))
            texts.append(frame_text(s.text, w, h, s.figure, notes[i]))
        joined = work / "joined.mp4"
        _compose(clips, texts, lengths, w, h, True, work, joined)
        _add_audio(joined, out)
        ci = cover_scene if 0 <= cover_scene < len(scenes) else 0
        if reel:
            pic, credit = found[ci]
            still = work / "cover_src.jpg"
            if pic and pic.suffix == ".mp4":
                _ff("-ss", "1", "-i", str(pic), "-frames:v", "1", "-q:v", "2", str(still))
                pic = still
            bg = Image.open(pic) if pic else Image.new("RGB", (w, h), config.COLORS["panel"])
            reel_cover(bg, scenes[ci].text, notes[ci], scenes[ci].figure).save(
                out.parent / "cover.jpg", "JPEG", quality=93)
        return list(dict.fromkeys(c for _, c in found if c))
