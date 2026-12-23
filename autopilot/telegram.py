"""Telegram cross-posting: every post published on Instagram also goes to the Telegram channel.

Reel            -> video (with its cover)
Single image    -> photo
Carousel        -> photo album (up to 10)
Video carousel  -> album with the opening clip and the text slides

Needs TELEGRAM_BOT_TOKEN and TELEGRAM_CHANNEL (@username or -100... id); the bot must be a channel admin.
"""
import json
import re
import subprocess
from pathlib import Path

import requests

from . import config

MEDIA_CAPTION_LIMIT = 1024  # Telegram limit for captions on photos/videos
TEXT_LIMIT = 4096


def _tlen(text: str) -> int:
    """Telegram counts length in UTF-16 code units (an emoji counts as 2)."""
    return len(text.encode("utf-16-le")) // 2


def enabled() -> bool:
    return bool(config.TELEGRAM_BOT_TOKEN and config.TELEGRAM_CHANNEL)


def _api(method: str, data: dict, files: dict | None = None) -> dict:
    r = requests.post(f"https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}/{method}",
                      data=data, files=files, timeout=300)
    body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    if not body.get("ok"):
        # never echo the URL: it contains the bot token
        raise RuntimeError(f"Telegram {method} failed ({r.status_code}): {body.get('description', r.text[:200])}")
    return body["result"]


def format_caption(caption: str) -> str:
    """Instagram caption -> Telegram text. Telegram channels need few hashtags, so keep the first 3,
    add the Instagram link, and drop parts in that order if the text would not fit as a media caption."""
    text = re.sub(r"\*", "", caption).strip()
    lines = text.split("\n")
    tags = []
    while lines and (lines[-1].strip().startswith("#") or not lines[-1].strip()):
        tags = lines.pop().split() + tags
    body = "\n".join(lines).strip()
    link = "" if config.IG_PAUSED else f"📲 Instagram: https://www.instagram.com/{config.HANDLE.lstrip('@')}/"
    tag_line = " ".join([t for t in tags if t.startswith("#")][:3])
    for parts in ((body, tag_line, link), (body, link), (body, tag_line), (body,)):
        out = "\n\n".join(p for p in parts if p)
        if _tlen(out) <= MEDIA_CAPTION_LIMIT:
            return out
    return "\n\n".join(p for p in (body, tag_line, link) if p)


def _thumb(src: Path, dest: Path) -> Path:
    """Telegram thumbnails: JPEG, max 320 px, under 200 KB."""
    from PIL import Image
    img = Image.open(src).convert("RGB")
    img.thumbnail((320, 320))
    img.save(dest, "JPEG", quality=85)
    return dest


def _video_size(path: Path) -> tuple[int, int, int]:
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=width,height:format=duration", "-of", "json", str(path)],
                         capture_output=True, text=True, check=True).stdout
    info = json.loads(out)
    st = info["streams"][0]
    return st["width"], st["height"], round(float(info["format"]["duration"]))


def plan_messages(folder: Path, caption: str) -> tuple[list[Path], str, bool]:
    """Which files to send, the text, and whether the text fits as the media caption."""
    media = sorted(p for p in folder.iterdir() if p.suffix in (".jpg", ".mp4")
                   and not p.name.startswith(("cover", "short")))[:10]
    text = format_caption(caption)
    return media, text, _tlen(text) <= MEDIA_CAPTION_LIMIT


def crosspost(folder: Path, record: dict) -> int:
    """Sends one published post to the channel. Returns the first message id."""
    own = folder / "caption_telegram.txt"  # optional text written only for Telegram
    caption = (own if own.exists() else folder / "caption.txt").read_text()
    media, text, fits = plan_messages(folder, caption)
    chat = config.TELEGRAM_CHANNEL
    cap = text if fits else ""
    handles = []
    try:
        if len(media) == 1 and media[0].suffix == ".mp4":
            v = media[0]
            w, h, dur = _video_size(v)
            data = {"chat_id": chat, "caption": cap, "width": w, "height": h, "duration": dur,
                    "supports_streaming": "true"}
            files = {"video": (v.name, open(v, "rb"), "video/mp4")}
            handles.append(files["video"][1])
            cover = folder / "cover.jpg"
            if cover.exists():
                files["cover"] = ("cover.jpg", open(cover, "rb"), "image/jpeg")
                thumb = _thumb(cover, folder.parent / f".tg_thumb_{folder.name}.jpg")
                files["thumbnail"] = ("thumb.jpg", open(thumb, "rb"), "image/jpeg")
                handles += [files["cover"][1], files["thumbnail"][1]]
                data["cover"] = "attach://cover"
                data["thumbnail"] = "attach://thumbnail"
            first = _api("sendVideo", data, files)["message_id"]
        elif len(media) == 1:
            f = open(media[0], "rb")
            handles.append(f)
            first = _api("sendPhoto", {"chat_id": chat, "caption": cap},
                         {"photo": (media[0].name, f, "image/jpeg")})["message_id"]
        else:
            group, files = [], {}
            for i, m in enumerate(media):
                key = f"f{i}"
                f = open(m, "rb")
                handles.append(f)
                files[key] = (m.name, f, "video/mp4" if m.suffix == ".mp4" else "image/jpeg")
                item = {"type": "video" if m.suffix == ".mp4" else "photo", "media": f"attach://{key}"}
                if m.suffix == ".mp4":
                    item["supports_streaming"] = True
                if i == 0 and cap:
                    item["caption"] = cap
                group.append(item)
            first = _api("sendMediaGroup", {"chat_id": chat, "media": json.dumps(group)}, files)[0]["message_id"]
    finally:
        for f in handles:
            f.close()
        for t in folder.parent.glob(f".tg_thumb_{folder.name}.jpg"):
            t.unlink()
    if not fits:  # long caption: send it as a text reply under the media
        _api("sendMessage", {"chat_id": chat, "text": text[:TEXT_LIMIT], "reply_parameters": json.dumps({"message_id": first}),
                             "disable_web_page_preview": "true"})
    print(f"Telegram: sent {record['slot']} ({len(media)} file(s)) as message {first}")
    return first
