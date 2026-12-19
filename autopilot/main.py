"""Entry point.

  python -m autopilot.main weekly   # research + learn from stats + build next 7-day plan
  python -m autopilot.main post     # create, check and publish the post due now
  python -m autopilot.main post --slot 2026-12-22T09:00   # a specific slot (testing)
  python -m autopilot.main accounts # show the Instagram account(s) the token can use (IG_USER_ID)
  python -m autopilot.main refresh-token  # print a renewed 60-day token (Instagram user tokens only)
"""
import argparse
import json
import os
import sys
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from . import brain, config, instagram
from .models import Post
from .render import render_news_slides, render_post
from .video import make_video

TZ = ZoneInfo(config.TIMEZONE)
PLAN, BRIEF, HISTORY, LEARN = (config.STATE / n for n in ("plan.json", "briefing.md", "history.json", "learnings.md"))


def _load(p, default):
    return json.loads(p.read_text()) if p.exists() else default


def _save(p, data):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2))


def weekly():
    history = _load(HISTORY, [])
    # 8. ANALYZE: pull stats for posts from the last 30 days and update learnings
    if config.IG_ACCESS_TOKEN and config.LIVE:
        cutoff = (datetime.now(TZ) - timedelta(days=30)).isoformat()
        for h in history:
            if h.get("media_id") and h["slot"] >= cutoff:
                h["stats"] = instagram.insights(h["media_id"])
        _save(HISTORY, history)
    metrics = [{k: h.get(k) for k in ("slot", "category", "format", "topic", "stats")} for h in history[-60:] if h.get("stats")]
    learnings = brain.learn(metrics, LEARN.read_text() if LEARN.exists() else "")
    LEARN.write_text(learnings)

    # 1. COLLECT NEWS
    briefing = brain.research()
    BRIEF.write_text(briefing)
    # 2-3. PICK TOPICS + PLAN
    today = datetime.now(TZ).date()
    plan = brain.make_plan(briefing, learnings, today + timedelta(days=1))
    _save(PLAN, [i.model_dump() for i in plan.items])
    print(f"Planned {len(plan.items)} posts. Theme: {plan.week_theme}")


def _due_item(slot: str | None):
    plan = _load(PLAN, [])
    # In live mode a slot is done only once it was published; trial (dry-run) drafts never block it,
    # so every live post is made fresh with the current rules.
    history = _load(HISTORY, [])
    if config.LIVE:
        done = {h["slot"] for h in history if h.get("media_id")}
    else:
        done = {h["slot"] for h in history if h.get("approved")}
    now = datetime.now(TZ)
    for item in plan:
        key = f"{item['date']}T{item['time']}"
        if key in done:
            continue
        if slot:
            if key == slot:
                return key, item
            continue
        when = datetime.fromisoformat(key).replace(tzinfo=TZ)
        if timedelta(0) <= now - when <= timedelta(hours=3):
            return key, item
    # A manual run with no slot means "make the next planned post now" (trial runs).
    if os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch":
        pending = sorted((f"{i['date']}T{i['time']}", i) for i in plan
                         if f"{i['date']}T{i['time']}" not in done)
        if pending:
            print(f"Manual run: making the next planned post ({pending[0][0]})")
            return pending[0]
    return None, None


def post(slot: str | None):
    key, item = _due_item(slot)
    if not item:
        print("Nothing due right now.")
        return
    briefing = BRIEF.read_text() if BRIEF.exists() else ""

    # 4-5. WRITE  ->  6. AUTO CHECK (one rewrite allowed)
    feedback, draft, review = None, None, None
    for _attempt in range(3):  # first draft + up to two rewrites
        draft = brain.write_post(item, briefing, feedback)
        review = brain.review_post(draft, briefing)
        if review.approved:
            break
        feedback = (feedback or []) + review.issues  # keep earlier fixes in view
    record = {"slot": key, "live": config.LIVE, "category": item["category"], "format": item["format"], "topic": item["topic"],
              "approved": review.approved, "issues": review.issues, "post": draft.model_dump()}

    if not review.approved:
        print("Skipped: failed the quality check:", review.issues)
        _append_history(record)
        return

    # 7. DESIGN VISUALS (images and/or video)
    folder_name = key.replace(":", "-")
    folder = config.ROOT / "media" / folder_name
    fmt = item["format"]
    if fmt == "reel":
        media = [make_video(draft.scenes, folder / "reel.mp4", reel=True)]
    elif fmt == "video_carousel":
        media = [make_video(draft.scenes[:1], folder / "slide_1.mp4", reel=False)]
        media += render_news_slides(draft, folder)
    else:
        media = render_post(draft, folder)
    caption = draft.caption.strip() + "\n\n" + " ".join(draft.hashtags)

    # SCHEDULE & POST
    if config.LIVE:
        base = _push_media(folder_name)
        urls = [f"{base}/{folder_name}/{p.name}" for p in media]
        if fmt == "reel":
            record["media_id"] = instagram.publish_reel(urls[0], caption)
        else:
            record["media_id"] = instagram.publish(urls, caption)
        print("Published:", record["media_id"])
    else:
        print(f"DRY RUN - would publish {[p.name for p in media]} from media/{folder_name}")
        (folder / "caption.txt").write_text(caption)
    _append_history(record)


def _push_media(folder_name: str):
    """Commit the images so Instagram can download them from the public repo URL."""
    import subprocess
    import time
    run = lambda *c: subprocess.run(c, cwd=config.ROOT, check=True)
    run("git", "add", f"media/{folder_name}")
    run("git", "commit", "-m", f"media: {folder_name}")
    run("git", "push")
    if config.PUBLIC_MEDIA_BASE:
        time.sleep(10)
        return config.PUBLIC_MEDIA_BASE.rstrip("/")
    # jsDelivr serves files from public GitHub repos with proper content types (video/mp4);
    # pinning the commit avoids stale caches.
    repo = os.environ.get("GITHUB_REPOSITORY")
    if not repo:
        sys.exit("Set PUBLIC_MEDIA_BASE or run inside GitHub Actions")
    sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=config.ROOT, capture_output=True,
                         text=True, check=True).stdout.strip()
    base = f"https://cdn.jsdelivr.net/gh/{repo}@{sha}/media"
    time.sleep(10)
    return base


def _append_history(record):
    history = _load(HISTORY, [])
    history.append(record)
    _save(HISTORY, history)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=["weekly", "post", "accounts", "refresh-token"])
    ap.add_argument("--slot", help="YYYY-MM-DDTHH:MM to force a specific plan slot")
    a = ap.parse_args()
    if a.command == "accounts":
        for acc in instagram.assigned_accounts():
            print(f"IG_USER_ID={acc['id']}  (@{acc.get('username', '?')})")
    elif a.command == "refresh-token":
        new = instagram.refresh_token()
        if new:
            print(new)
    elif a.command == "weekly":
        weekly()
    else:
        post(a.slot)


if __name__ == "__main__":
    main()
