"""Pixabay footage for hand-made videos (reads stock/request.json, writes stock/out/).

mode "search": one contact sheet per query, with the clip ids, to choose from.
mode "fetch":  the chosen clips ("ids"), without sound, 1080p and at most 14 seconds each.
"""
import io
import json
import subprocess

import requests
from PIL import Image, ImageDraw

from .config import ROOT
from .video import BLOCKED_TAGS, PIXABAY_KEY

API = "https://pixabay.com/api/videos/"
OUT = ROOT / "stock" / "out"


def _hits(**params):
    r = requests.get(API, params={"key": PIXABAY_KEY, "safesearch": "true", **params}, timeout=30)
    r.raise_for_status()
    return r.json()["hits"]


def _size(hit):
    """The version closest to 1080p."""
    sizes = [v for v in hit["videos"].values() if v.get("url") and v.get("height")]
    return min(sizes, key=lambda v: abs(min(v["height"], v["width"]) - 1080))


def search(queries):
    for i, q in enumerate(queries):
        hits = [h for h in _hits(q=q, per_page=20, video_type="film")
                if not {t.strip().lower() for t in h["tags"].split(",")} & BLOCKED_TAGS][:8]
        sheet = Image.new("RGB", (4 * 320, 2 * 200 + 20))
        d = ImageDraw.Draw(sheet)
        d.text((4, 4), q, fill="yellow")
        for k, h in enumerate(hits):
            x, y = k % 4 * 320, 20 + k // 4 * 200
            thumb = next(v["thumbnail"] for v in h["videos"].values() if v.get("thumbnail"))
            img = Image.open(io.BytesIO(requests.get(thumb, timeout=30).content)).convert("RGB")
            img.thumbnail((316, 180))
            sheet.paste(img, (x, y))
            d.text((x + 4, y + 182), f"{h['id']}  {h['duration']}s", fill="white")
        sheet.save(OUT / f"q{i:02d}.jpg", quality=80)
        print(q, [h["id"] for h in hits])


def fetch(ids):
    for i in ids:
        dest = OUT / f"{i}.mp4"
        if dest.exists():
            continue
        url = _size(_hits(id=i)[0])["url"]
        src = OUT / "download.tmp"
        src.write_bytes(requests.get(url, timeout=180).content)
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(src), "-t", "14", "-an", "-vf",
                        "scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,fps=24",
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", str(dest)],
                       check=True)
        src.unlink()


def main():
    req = json.loads((ROOT / "stock" / "request.json").read_text())
    OUT.mkdir(parents=True, exist_ok=True)
    search(req["queries"]) if req["mode"] == "search" else fetch(req["ids"])


if __name__ == "__main__":
    main()
