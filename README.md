# Sug'urta olami: Instagram autopilot

Fully automatic Instagram posting for **@sugurtaolami**. Nobody touches it after setup.

| Step | What happens | Where |
|---|---|---|
| 1. Collect news | Claude searches the web for the week's Uzbek insurance news, laws and stats | `brain.research` |
| 2. Pick topics | Chooses the most useful items, mixes news / tips / stats / regulation | `brain.make_plan` |
| 3. Plan | 7-day plan, 2 posts a day (09:00 and 19:00 Tashkent) | `state/plan.json` |
| 4. Write captions | Caption, hashtags and slide text in Uzbek | `brain.write_post` |
| 5. Design visuals | Branded 1080x1350 icon cards, news-style video carousels and 9:16 Reels | `render.py`, `video.py` |
| 6. Auto check | A second Claude pass fact-checks against sources; one rewrite, else skip | `brain.review_post` |
| 7. Schedule & post | GitHub Actions fires on time and publishes via the official Instagram API | `instagram.py` |
| 8. Analyze | Weekly: pulls reach, likes, saves, shares; writes learnings that steer next week's plan | `state/learnings.md` |

## Post formats
- **Reel** (3–4 a week): 15–30 s vertical video. Claude writes 3–6 scenes; each scene gets a free
  stock clip from Pixabay, a dark gradient, and a headline with key words in gold.
- **Video carousel** (about 1 a day, news): opening clip with the headline, like a news channel,
  then 2–4 plain navy text slides with the details and the source.
- **Icon carousel** (literacy explainers) and **single image** (one striking number).

Footage comes only from free stock libraries: Pixabay (main source) and, optionally, Pexels. Both
licenses allow reuse without attribution. Clips from other accounts, films or TV are never used.
Every clip is checked for an Uzbek audience before use: Pixabay tags are filtered (no foreign money,
children, women in casual/revealing clothes, parties, alcohol, flags, foreign cities), then Claude looks at
the preview frames and picks one that fits the scene, preferring shots without faces (hands, documents,
cars, buildings). If no clip passes, an animated brand background is used instead.
Music: put licensed-for-reuse .mp3 files in `assets/music/` (see the note there); otherwise silent.

## Runs on
GitHub Actions (free), on a cron schedule:
- Sunday 20:00 Tashkent: research, learn from stats, plan next week
- Daily 09:00 and 19:00 Tashkent: write, check, design and post the slot that is due

Everything the bot decides is saved in `state/` and every image in `media/`, so you can always see what it did.

## One-time setup

1. **Instagram**: switch @sugurtaolami to a Professional account (Business or Creator).
2. **Instagram token**: in the Meta app dashboard, *Instagram API → API setup with Unified login →
   2. Generate access tokens*, click **Generate token** next to @sugurtaolami
   (account ID `17841480314520714`, already set as the default `IG_USER_ID`). Make sure the token has
   `instagram_business_content_publish` (posting) and `instagram_business_manage_insights` (stats) / their
   Unified-login names `instagram_content_publish` and `instagram_manage_insights`.
   The bot detects the token type by itself:
   - **`IGAA...`** (what *Generate token* gives): works for 60 days. The weekly run renews it automatically
     if the `GH_PAT` secret below is set.
   - **`EAA...`** (system-user token from a Unified login configuration): never expires, nothing to renew.
3. **Claude API key** from console.anthropic.com (this is what writes the posts).
   **Pixabay API key** (free): sign up at pixabay.com, then the key is shown at pixabay.com/api/docs
   (this is where the video clips come from). A Pexels key is optional as a second source.
4. **GitHub**: put this folder in a **public** repository (Instagram must be able to download the media,
   which is served through jsDelivr from the repo;
   no secrets are in the code). Then in *Settings → Secrets and variables → Actions* add:
   - Secrets: `ANTHROPIC_API_KEY`, `PIXABAY_API_KEY`, `IG_ACCESS_TOKEN` (optional: `PEXELS_API_KEY`)
   - Secret `GH_PAT` (needed for `IGAA...` tokens): a GitHub fine-grained personal access token for this repo
     with permission *Secrets: Read and write*. The bot uses it only to save its renewed Instagram token.
   - To check the token: run the workflow with command `accounts`; the log should show `@sugurtaolami`.
   - Variable `LIVE_POSTING` = `false` for the trial week.
5. In the *Actions* tab, run the workflow once with command `weekly` to make the first plan.

## Trial week, then go live
With `LIVE_POSTING=false` the bot does everything except publishing: posts land in `media/<slot>/`
with their `caption.txt`. Look them over; when happy, set `LIVE_POSTING=true`. From then on it runs alone.

## Settings (env vars)
`POSTS_PER_DAY` (default 2), `POST_TIMES` (default `09:00,19:00`; also change the cron lines),
`CLAUDE_MODEL` (default `claude-opus-5-5`), `IG_USER_ID` (default @sugurtaolami's ID), and `GRAPH_HOST` /
`GRAPH_VERSION` (picked automatically from the token type).

Brand colours, name and handle: `autopilot/config.py`. Card layout: `autopilot/render.py`.

## Notes
- Claude calls use server-side refusal fallbacks (`fallbacks="default"`), so a rare safety decline is retried
  on another model automatically instead of failing the run.
- Instagram allows up to 25 API posts per 24 hours; this uses 2.
- Videos are made with ffmpeg (installed by the workflow).
- Fonts: Montserrat (SIL OFL), icons: Lucide (ISC). Licenses in `assets/fonts/`.
