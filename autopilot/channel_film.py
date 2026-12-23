"""Uploads a horizontal film (film/film.mp4) with its thumbnail to YouTube, once. YouTube only.

film/video.json holds title, description, tags and optionally publish_at (scheduled publishing).
film/result.json records the upload. While it holds an id, later runs only retry a missing thumbnail.
"""
import json

import requests

from . import config, youtube

FILM = config.ROOT / "film"
RESULT = FILM / "result.json"


def _save(result: dict):
    RESULT.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")


def is_visible(video_id: str) -> bool:
    """True when anyone with the link can watch: oEmbed refuses private videos."""
    url = f"https://www.youtube.com/watch?v={video_id}"
    r = requests.get("https://www.youtube.com/oembed", params={"url": url, "format": "json"}, timeout=30)
    print("oEmbed:", r.status_code, r.text[:300])
    return r.status_code == 200


def main():
    result = json.loads(RESULT.read_text()) if RESULT.exists() else {}
    if not result.get("id"):
        meta = json.loads((FILM / "video.json").read_text())
        result = youtube.upload(FILM / "film.mp4", meta["title"], meta["description"], meta["tags"], synthetic=meta.get("synthetic", False),
                                publish_at=meta.get("publish_at", ""))
        _save(result)
        print("Uploaded", f"https://www.youtube.com/watch?v={result['id']}", result["privacy"])
    if not result.get("thumbnail"):
        try:
            youtube.set_thumbnail(result["id"], FILM / "thumbnail.jpg")
            result["thumbnail"] = True
        except RuntimeError as e:
            result["thumbnail"] = False
            print(f"::warning::{e}")
    result["visible"] = is_visible(result["id"])
    _save(result)
    print(json.dumps(result))


if __name__ == "__main__":
    main()
