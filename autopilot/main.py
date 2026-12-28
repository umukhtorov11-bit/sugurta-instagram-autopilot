"""Entry point.

  python -m autopilot.main weekly   # research + learn from stats + build next 7-day plan
  python -m autopilot.main post     # create, check and publish the post due now
  python -m autopilot.main post --slot 2026-12-22T09:00   # a specific slot (testing)
  python -m autopilot.main preview  # build the next post without publishing; the live run then posts it as is
  python -m autopilot.main rerender --slot 2026-12-22T09:00  # rebuild a preview's visuals, same text
  python -m autopilot.main trends   # nightly: add 2-3 trend Reels for tomorrow and pre-build them
  python -m autopilot.main accounts # show the Instagram account(s) the token can use (IG_USER_ID)
  python -m autopilot.main refresh-token  # print a renewed 60-day token (Instagram user tokens only)
  python -m autopilot.main crosspost  # send recent Instagram posts to YouTube (Reels) and Telegram (also runs after each post)
  python -m autopilot.main short --slot 2026-12-20T19:00  # build the YouTube Short for a slot, no upload
"""
import argparse
import json
import os
import sys
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from . import brain, config, instagram, telegram, youtube
from .models import Post
from .render import render_news_slides, render_post
from .video import film_scenes, make_video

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
    if config.IG_ACCESS_TOKEN and config.LIVE and not config.IG_PAUSED:
        cutoff = (datetime.now(TZ) - timedelta(days=30)).isoformat()
        for h in history:
            if h.get("media_id") and h["slot"] >= cutoff:
                try:
                    h["stats"] = instagram.insights(h["media_id"])
                except Exception as e:  # keep planning even if Instagram is unreachable
                    print(f"::warning::Instagram stats unavailable: {e}")
                    break
        _save(HISTORY, history)
    metrics = [{k: h.get(k) for k in ("slot", "category", "format", "topic", "stats")} for h in history[-60:] if h.get("stats")]
    learnings = brain.learn(metrics, LEARN.read_text() if LEARN.exists() else "")
    LEARN.write_text(learnings)

    # 1. COLLECT NEWS
    briefing = brain.research()
    BRIEF.write_text(briefing)
    # 2-3. PICK TOPICS + PLAN
    now = datetime.now(TZ)
    today = now.date()
    # The Sunday run plans the next 7 days; a manual run (e.g. after a failed Sunday run) starts today.
    manual = os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
    month_ago = (today - timedelta(days=30)).isoformat()
    recent = [h["topic"] for h in history if not h.get("preview") and (h.get("media_id") or h.get("done"))
              and h["slot"] >= month_ago and h.get("topic")]
    plan = brain.make_plan(briefing, learnings, today if manual else today + timedelta(days=1), recent=recent)
    old = _load(PLAN, [])
    # keep today's items and trend Reels already added for the coming days
    kept = [i for i in old if i["date"] == today.isoformat() or (i.get("trend") and i["date"] > today.isoformat())]
    taken = {(i["date"], i["time"]) for i in kept}
    soon = now + timedelta(minutes=30)
    new = [i.model_dump() for i in plan.items
           if (i.date, i.time) not in taken and datetime.fromisoformat(f"{i.date}T{i.time}").replace(tzinfo=TZ) > soon]
    _save(PLAN, sorted(new + kept, key=lambda i: (i["date"], i["time"])))
    print(f"Planned {len(new)} posts. Theme: {plan.week_theme}")


def trends():
    """Nightly: find today's Uzbek trends, add 2-3 trend Reels for tomorrow and build them as previews."""
    tomorrow = datetime.now(TZ).date() + timedelta(days=1)
    plan = _load(PLAN, [])
    if any(i.get("owner") and i["date"] == tomorrow.isoformat() for i in plan):
        print("Tomorrow's trend Reels were given by the channel owner; no scan needed.")
        return
    recent = [i["topic"] for i in plan if i.get("trend")]
    n = config.TREND_REELS_PER_DAY
    ideas = brain.find_trends(tomorrow, n, recent).ideas[:n]
    taken = {(i["date"], i["time"]) for i in plan}
    times = [t for t in config.TREND_TIMES if (tomorrow.isoformat(), t) not in taken]
    added = []
    for idea, t in zip(ideas, times):
        item = {"date": tomorrow.isoformat(), "time": t, "category": "literacy", "topic": idea.topic,
                "angle": idea.idea, "format": "reel", "source_urls": idea.source_urls, "trend": True,
                "brief": f"TREND: {idea.what_happened}\nSources: {', '.join(idea.source_urls)}\n"
                         f"Reel idea: {idea.idea}"}
        plan.append(item)
        added.append(f"{item['date']}T{t}")
    _save(PLAN, plan)
    print("Added trend Reels:", added)
    for key in added:  # build now, so the posting run publishes exactly what passed the checks
        try:
            post(key, preview=True)
        except Exception as e:  # one failed build must not stop the others
            print(f"Preview of {key} failed: {e}")


class _Skip(Exception):
    pass


def _due_item(slot: str | None, previewing: bool = False):
    plan = _load(PLAN, [])
    history = _load(HISTORY, [])
    published = {h["slot"] for h in history if h.get("media_id") or h.get("done")}
    if previewing or not config.LIVE:
        # trial/preview: skip slots already published or already made in this mode
        # preview: only published slots are off-limits, so running preview again rebuilds the next post
        done = published if previewing else published | {h["slot"] for h in history if h.get("approved")}
    else:
        done = published  # live: trial drafts never block a slot
    now = datetime.now(TZ)
    for item in plan:
        key = f"{item['date']}T{item['time']}"
        if key in done:
            continue
        if slot:
            if key == slot:
                return key, item
            continue
        if previewing or item.get("condition"):  # conditional posts go out only via watch_conditions()
            continue
        when = datetime.fromisoformat(key).replace(tzinfo=TZ)
        # GitHub often starts scheduled runs late or skips them, so a run may also take a slot
        # starting within the next EARLY_MINUTES; post() then waits for the exact time.
        if -timedelta(minutes=config.EARLY_MINUTES) <= now - when <= timedelta(hours=3):
            return key, item
    # A manual run with no slot means "the next planned post that hasn't gone out yet".
    if not slot and (previewing or os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch"):
        pending = sorted((f"{i['date']}T{i['time']}", i) for i in plan
                         if f"{i['date']}T{i['time']}" not in done and not i.get("condition")
                         and datetime.fromisoformat(f"{i['date']}T{i['time']}").replace(tzinfo=TZ) > now - timedelta(hours=3))
        if pending:
            print(f"Manual run: next planned post ({pending[0][0]})")
            return pending[0]
    return None, None


def _approved_preview(key: str):
    """The latest preview of this slot, if one was made and passed the check."""
    for h in reversed(_load(HISTORY, [])):
        if h["slot"] == key and h.get("preview"):
            folder = config.ROOT / "media" / key.replace(":", "-")
            return h if h.get("approved") and (folder / "caption.txt").exists() else None
    return None


def post(slot: str | None, preview: bool = False, reuse_text: bool = False):
    """reuse_text (preview only): keep the approved text of the last preview and only rebuild the visuals."""
    live = config.LIVE and not preview
    key, item = _due_item(slot, previewing=preview)
    if not item:
        print("Nothing due right now.")
        return
    folder_name = key.replace(":", "-")
    folder = config.ROOT / "media" / folder_name
    fmt = item["format"]

    # A slot that was previewed goes out exactly as previewed.
    prev = _approved_preview(key) if live else None
    if prev:
        print(f"Publishing the approved preview of {key}")
        draft = Post(**prev["post"])
        media = sorted(p for p in folder.iterdir()
                       if p.suffix in (".jpg", ".mp4") and not p.name.startswith("cover"))
        caption = (folder / "caption.txt").read_text()
        record = {k: prev[k] for k in ("slot", "category", "format", "topic", "post")}
        record.update(live=True, approved=True, issues=[], from_preview=True)
    else:
        briefing = BRIEF.read_text() if BRIEF.exists() else ""
        if item.get("brief"):  # trend Reels carry their own facts and sources
            briefing = item["brief"] + "\n\n" + briefing
        old_prev = _approved_preview(key) if reuse_text else None
        if old_prev:
            print(f"Rebuilding the visuals of {key} with its approved text")
            draft = Post(**old_prev["post"])
            record = {k: old_prev[k] for k in ("slot", "category", "format", "topic", "post")}
            record.update(live=False, preview=True, approved=True, issues=[])
        else:
            # 4-5. WRITE  ->  6. AUTO CHECK (up to two rewrites)
            feedback, draft, review = None, None, None
            for _attempt in range(3):
                draft = brain.write_post(item, briefing, feedback, films=film_scenes())
                review = brain.review_post(draft, briefing)
                if review.approved:
                    break
                feedback = (feedback or []) + review.issues  # keep earlier fixes in view
            record = {"slot": key, "live": live, "preview": preview, "category": item["category"],
                      "format": fmt, "topic": item["topic"], "approved": review.approved,
                      "issues": review.issues, "post": draft.model_dump()}
        if not record["approved"]:
            print("Skipped: failed the quality check:", record["issues"])
            _append_history(record)
            return
        # 7. DESIGN VISUALS (images and/or video)
        if folder.exists():
            for old in folder.iterdir():
                old.unlink()
        credits = []
        if fmt == "reel":
            stills, cover_scene = _photo_overrides(item, draft)
            credits = make_video(draft.scenes, folder / "reel.mp4", reel=True,
                                 stills=stills, cover_scene=cover_scene,
                                 source=_source_label(draft))
            media = [folder / "reel.mp4"]
        elif fmt == "video_carousel":
            make_video(draft.scenes[:1], folder / "slide_1.mp4", reel=False, source=_source_label(draft))
            media = [folder / "slide_1.mp4"] + render_news_slides(draft, folder)
        else:
            media = render_post(draft, folder)
        caption = draft.caption.strip()
        if credits:  # licences like CC BY require the credit next to the post too
            caption += "\n\n📷 " + "; ".join(credits)
        caption += "\n\n" + " ".join(draft.hashtags)
        (folder / "caption.txt").write_text(caption)
        if live:  # keep the finished post, so a failed publish is retried without paying to rebuild it
            _append_history({**record, "preview": True, "live": False})

    # SCHEDULE & POST
    if live:
        wait = (datetime.fromisoformat(key).replace(tzinfo=TZ) - datetime.now(TZ)).total_seconds()
        if wait > 0:
            import time
            print(f"Ready early: waiting {wait / 60:.0f} min to publish at {key}")
            time.sleep(wait)
        if config.IG_PAUSED:
            if not (telegram.enabled() or youtube.enabled()):
                sys.exit("Instagram is paused and no other channel is set up")
            print("Instagram is paused: posting to the other channels only")
            record["instagram_skipped"] = "paused"
        try:
            if config.IG_PAUSED:
                raise _Skip
            base = _push_media(folder_name)
            urls = [f"{base}/{folder_name}/{p.name}" for p in media]
            if fmt == "reel":
                cover = folder / "cover.jpg"
                cover_url = f"{base}/{folder_name}/cover.jpg" if cover.exists() else None
                record["media_id"] = instagram.publish_reel(urls[0], caption, cover_url)
            else:
                record["media_id"] = instagram.publish(urls, caption)
            print("Published on Instagram:", record["media_id"])
        except _Skip:
            pass
        except Exception as e:
            # Instagram down or blocked: the post still goes out on the other channels on schedule
            if not (telegram.enabled() or youtube.enabled()):
                raise
            record["instagram_error"] = str(e)[:300]
            print(f"::warning::Instagram publish failed, posting to the other channels only: {e}")
        record["done"] = True
        record["published_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    else:
        label = "PREVIEW" if preview else "DRY RUN"
        print(f"{label} - made {[p.name for p in media]} in media/{folder_name}; nothing was published")
    _append_history(record)


def watch_conditions():
    """Posts prepared for an event (e.g. "X wins the match") go out as soon as the event is confirmed,
    and never if the opposite happens. Checked on every posting run until the item's deadline."""
    if not config.LIVE:
        return
    plan = _load(PLAN, [])
    for item in plan:
        if not item.get("condition") or item.get("status") in ("expired", "cancelled", "posted"):
            continue
        key = f"{item['date']}T{item['time']}"
        if item.get("status") == "publishing":  # confirmed earlier, publishing failed: try again
            pass
        elif datetime.now(TZ) > datetime.fromisoformat(item["deadline"]).replace(tzinfo=TZ):
            item["status"] = "expired"
            print(f"Conditional post {key} expired: never confirmed")
        elif item.get("not_before") and datetime.now(TZ) < datetime.fromisoformat(item["not_before"]).replace(tzinfo=TZ):
            continue  # the event can't be over yet
        else:
            check = brain.check_condition(item["condition"])
            print(f"Condition for {key}: {check.answer} - {check.evidence}")
            if check.answer == "unknown":
                continue
            item["evidence"] = check.evidence
            item["status"] = "cancelled" if check.answer == "no" else "publishing"
        _save(PLAN, plan)
        if item["status"] == "publishing":
            post(key)
            item["status"] = "posted"
            _save(PLAN, plan)


def crosspost_sync():
    """Sends recent Instagram posts to the other channels (also retries failures, 3 tries each).
    YouTube: Reels only (as Shorts). Telegram: every post."""
    if not config.LIVE:
        return
    targets = []
    if youtube.enabled():
        targets.append(("youtube", config.YT_LOOKBACK_HOURS, lambda r: r.get("format") == "reel",
                        lambda f, r: youtube.crosspost(f, r)["id"]))
    if telegram.enabled():
        targets.append(("telegram", config.TG_LOOKBACK_HOURS, lambda r: True, telegram.crosspost))
    if not targets:
        return
    history = _load(HISTORY, [])
    now = datetime.now(timezone.utc)
    changed = False
    for name, hours, wanted, send in targets:
        for rec in history:
            if not (rec.get("media_id") or rec.get("done")) or not wanted(rec) or rec.get(f"{name}_id"):
                continue
            if rec.get(f"{name}_tries", 0) >= 3:
                continue
            when = rec.get("published_at") or rec["slot"] + ":00+05:00"
            if datetime.fromisoformat(when) < now - timedelta(hours=hours):
                continue
            folder = config.ROOT / "media" / rec["slot"].replace(":", "-")
            if not (folder / "caption.txt").exists():
                continue
            try:
                rec[f"{name}_id"] = send(folder, rec)
            except Exception as e:  # never let another channel break Instagram posting
                rec[f"{name}_tries"] = rec.get(f"{name}_tries", 0) + 1
                rec[f"{name}_error"] = str(e)[:300]
                print(f"::warning::{name} post for {rec['slot']} failed: {e}")
            changed = True
    if changed:
        _save(HISTORY, history)


def retry_instagram(slot: str):
    """Publish on Instagram only a post that failed there but already went out on the other channels."""
    if not config.LIVE or config.IG_PAUSED:
        sys.exit("Instagram posting is switched off")
    history = _load(HISTORY, [])
    recs = [h for h in history if h["slot"] == slot and h.get("done")]
    if any(h.get("media_id") for h in recs) or not any(h.get("instagram_error") for h in recs):
        sys.exit(f"{slot} has no failed Instagram post to retry")
    rec = next(h for h in reversed(recs) if h.get("instagram_error"))
    folder_name = slot.replace(":", "-")
    folder = config.ROOT / "media" / folder_name
    media = sorted(p for p in folder.iterdir() if p.suffix in (".jpg", ".mp4")
                   and not p.name.startswith(("cover", "short")))
    base = f"{_push_media(folder_name)}/{folder_name}"
    caption = (folder / "caption.txt").read_text()
    if rec["format"] == "reel":
        cover = f"{base}/cover.jpg" if (folder / "cover.jpg").exists() else None
        rec["media_id"] = instagram.publish_reel(f"{base}/reel.mp4", caption, cover)
    else:
        rec["media_id"] = instagram.publish([f"{base}/{p.name}" for p in media], caption)
    rec.pop("instagram_error")
    _save(HISTORY, history)
    print("Published on Instagram:", rec["media_id"])


def _source_label(draft: Post) -> str:
    """Site names of the first two sources, e.g. "uzdaily.uz, gazeta.uz"."""
    from urllib.parse import urlparse
    sites = [urlparse(u).netloc.removeprefix("www.") for u in draft.sources]
    return ", ".join(list(dict.fromkeys(filter(None, sites)))[:2])


def _photo_overrides(item: dict, draft: Post):
    """Plan items may ask for specific photos: "images": [{"scene": 0 | "match": "<word in scene text>",
    "source": "pixabay:<query>" | "commons:<search>", "person": "<name>", "cover": true}]."""
    stills, cover_scene = {}, 0
    for spec in item.get("images", []):
        idx = spec.get("scene")
        if idx is None and spec.get("match"):
            idx = next((i for i, sc in enumerate(draft.scenes) if spec["match"].lower() in sc.text.lower()), None)
        if idx is None or not 0 <= idx < len(draft.scenes):
            continue
        stills[idx] = spec
        if spec.get("cover"):
            cover_scene = idx
    return stills, cover_scene


def _push_media(folder_name: str):
    """Commit the images so Instagram can download them from the public repo URL."""
    import subprocess
    import time
    run = lambda *c: subprocess.run(c, cwd=config.ROOT, check=True)
    run("git", "add", f"media/{folder_name}")
    if subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=config.ROOT).returncode:
        run("git", "commit", "-m", f"media: {folder_name}")
        for attempt in range(4):  # another run (or a code update) may have pushed meanwhile
            if subprocess.run(["git", "push"], cwd=config.ROOT).returncode == 0:
                break
            run("git", "pull", "--rebase", "--autostash")
            time.sleep(3 * (attempt + 1))
        else:
            sys.exit("Could not push the media to GitHub")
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
    ap.add_argument("command", choices=["weekly", "post", "preview", "trends", "accounts", "refresh-token", "youtube", "crosspost", "short", "rerender", "instagram"])
    ap.add_argument("--slot", help="YYYY-MM-DDTHH:MM to force a specific plan slot")
    a = ap.parse_args()
    if a.command == "accounts":
        for acc in instagram.assigned_accounts():
            print(f"IG_USER_ID={acc['id']}  (@{acc.get('username', '?')})")
    elif a.command == "refresh-token":
        new = None if config.IG_PAUSED else instagram.refresh_token()
        if new:
            print(new)
    elif a.command == "weekly":
        weekly()
    elif a.command == "trends":
        trends()
    elif a.command == "preview":
        post(a.slot, preview=True)
    elif a.command == "rerender":  # new footage/photos for a preview, same approved text (no writing cost)
        post(a.slot, preview=True, reuse_text=True)
    elif a.command in ("youtube", "crosspost"):
        crosspost_sync()
    elif a.command == "instagram":  # only for a post that failed on Instagram; other channels are not touched
        retry_instagram(a.slot)
    elif a.command == "short":
        rec = next(h for h in reversed(_load(HISTORY, [])) if h["slot"] == a.slot and h.get("post"))
        folder = config.ROOT / "media" / a.slot.replace(":", "-")
        media = sorted(p for p in folder.iterdir() if p.suffix in (".jpg", ".mp4")
                       and not p.name.startswith(("cover", "short")))
        out = youtube.build_short(folder, media, rec["post"])
        print("Built", out, "| title:", youtube.title_for(rec["post"], (folder / "caption.txt").read_text()))
    else:
        post(a.slot)
        try:
            watch_conditions()
        except Exception as e:
            print(f"::warning::conditional post check failed: {e}")
        crosspost_sync()


if __name__ == "__main__":
    main()
