"""All settings in one place. Secrets come from environment variables only."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATE = ROOT / "state"
OUT = ROOT / "out"
ASSETS = ROOT / "assets"

# --- Brand -----------------------------------------------------------------
BRAND_NAME = "SUG'URTA OLAMI"
HANDLE = "@sugurtaolami"
LANGUAGE = os.getenv("POST_LANGUAGE", "Uzbek (Latin script)")
COLORS = {
    "bg_top": (8, 27, 56),       # deep navy
    "bg_bottom": (14, 52, 96),   # ocean blue
    "panel": (0, 48, 88),       # solid news-panel blue (videos and covers)
    "accent": (255, 190, 30),    # gold
    "text": (255, 255, 255),
    "muted": (178, 196, 222),
    "card": (255, 255, 255, 22),
}

# --- Schedule --------------------------------------------------------------
TIMEZONE = "Asia/Tashkent"
POSTS_PER_DAY = int(os.getenv("POSTS_PER_DAY", "2"))
# Local posting times (Tashkent). The GitHub Actions cron fires at these.
POST_TIMES = os.getenv("POST_TIMES", "09:00,19:00").split(",")
# Extra daily "trend" Reels (found every night, posted the next day at these times)
TREND_REELS_PER_DAY = int(os.getenv("TREND_REELS_PER_DAY", "3"))
TREND_TIMES = os.getenv("TREND_TIMES", "12:00,15:00,21:00").split(",")
# A posting run that starts up to this many minutes before a slot prepares it and publishes on time.
EARLY_MINUTES = int(os.getenv("EARLY_MINUTES", "40"))
# Content mix used by the planner (share of posts per week).
CONTENT_MIX = {
    "news": 0.35,        # industry news
    "literacy": 0.30,    # financial literacy / how insurance works
    "stats": 0.15,       # numbers and market statistics
    "regulation": 0.20,  # laws, decrees, regulator decisions
}

# --- Claude ----------------------------------------------------------------
MODEL = os.getenv("CLAUDE_MODEL", "claude-opus-5-5")

# --- Instagram -------------------------------------------------------------
IG_ACCESS_TOKEN = os.getenv("IG_ACCESS_TOKEN", "")
# Two kinds of token work, detected from the token itself:
#  - "IGAA..." Instagram user token (from "Generate token" in the app dashboard):
#    graph.instagram.com, valid 60 days, refreshed automatically every week.
#  - "EAA..." Facebook/system-user token (Unified Login configuration):
#    graph.facebook.com, usually never expires.
TOKEN_KIND = "instagram" if IG_ACCESS_TOKEN.startswith("IG") else "facebook"
GRAPH_HOST = os.getenv("GRAPH_HOST") or ("graph.instagram.com" if TOKEN_KIND == "instagram" else "graph.facebook.com")
GRAPH_VERSION = os.getenv("GRAPH_VERSION", "v27.0")
IG_USER_ID = os.getenv("IG_USER_ID") or "17841480314520714"  # @sugurtaolami

# Media must be reachable by Instagram at a public URL. The workflow commits it to
# the (public) repo and, by default, serves it through jsDelivr. Set this only to
# use another host whose URL ends in the media folder.
PUBLIC_MEDIA_BASE = os.getenv("PUBLIC_MEDIA_BASE", "")

# Instagram pause switch (e.g. while the account is suspended): the file state/instagram.paused, or
# IG_PAUSED=true. While paused, nothing calls Instagram (no posts, retries, stats or token renewal);
# Telegram and YouTube carry on. Missed Instagram slots are not caught up later.
IG_PAUSED = (STATE / "instagram.paused").exists() or os.getenv("IG_PAUSED", "false").lower() == "true"

# Safety switch: nothing is published unless LIVE_POSTING=true.
LIVE = os.getenv("LIVE_POSTING", "false").lower() == "true"

# --- YouTube (cross-posting) -------------------------------------------------
# Every post published on Instagram is also uploaded to YouTube as a Short when these are set.
YT_CLIENT_ID = os.getenv("YT_CLIENT_ID", "")
YT_CLIENT_SECRET = os.getenv("YT_CLIENT_SECRET", "")
YT_REFRESH_TOKEN = os.getenv("YT_REFRESH_TOKEN", "")
YT_PRIVACY = os.getenv("YT_PRIVACY", "public")
YT_CATEGORY = os.getenv("YT_CATEGORY", "27")  # 27 = Education
# Only posts published on Instagram in the last N hours are cross-posted (so old posts aren't dumped at once).
YT_LOOKBACK_HOURS = int(os.getenv("YT_LOOKBACK_HOURS", "48"))

# --- Telegram (cross-posting) ------------------------------------------------
# Every post published on Instagram also goes to the channel when both are set.
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
def _tg_channel(v: str) -> str:
    """Accepts @name, name, t.me/name links or a -100... id."""
    v = v.strip().rstrip("/")
    for pre in ("https://", "http://", "t.me/", "telegram.me/"):
        if v.lower().startswith(pre):
            v = v[len(pre):]
    if v and not v.lstrip("-").isdigit() and not v.startswith("@"):
        v = "@" + v
    return v


TELEGRAM_CHANNEL = _tg_channel(os.getenv("TELEGRAM_CHANNEL", ""))  # the bot must be an admin
TG_LOOKBACK_HOURS = int(os.getenv("TG_LOOKBACK_HOURS", "24"))
