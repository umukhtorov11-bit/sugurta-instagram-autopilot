"""Puts the new cover on the published 2026-12-24T10:30 Reel, in place: Telegram message 149, YouTube r5J5lrx9nro."""
import json
from pathlib import Path

from autopilot import config, telegram, youtube

F = Path("media/2026-12-24T10-30")
w, h, dur = telegram._video_size(F / "reel.mp4")
media = {"type": "video", "media": "attach://video", "cover": "attach://cover", "thumbnail": "attach://thumb",
         "caption": telegram.format_caption((F / "caption.txt").read_text()),
         "width": w, "height": h, "duration": dur, "supports_streaming": True}
try:
    res = telegram._api("editMessageMedia",
                        {"chat_id": config.TELEGRAM_CHANNEL, "message_id": 149, "media": json.dumps(media)},
                        {"video": ("reel.mp4", (F / "reel.mp4").read_bytes(), "video/mp4"),
                         "cover": ("cover.jpg", (F / "cover.jpg").read_bytes(), "image/jpeg"),
                         "thumb": ("thumb.jpg", telegram._thumb(F / "cover.jpg", Path("t.jpg")).read_bytes(), "image/jpeg")})
    v = res["video"]
    print("TELEGRAM OK", res["message_id"], res.get("edit_date"), "cover sizes:", [(c["width"], c["height"]) for c in v.get("cover", [])], res.get("caption"))
except Exception as e:
    print("TELEGRAM FAILED", e)
try:
    youtube.set_thumbnail("r5J5lrx9nro", F / "cover.jpg")
    print("YOUTUBE OK")
except Exception as e:
    print("YOUTUBE FAILED", e)
