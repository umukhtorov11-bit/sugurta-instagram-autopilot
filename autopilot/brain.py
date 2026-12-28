"""Everything Claude does: research, plan, write, review, learn."""
import json
from datetime import date, datetime, timedelta, timezone

import anthropic

from . import config
import base64

from .models import ClipChoice, Plan, Post, Review, TrendList

client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY

FALLBACK_BETA = "server-side-fallback-2026-07-01"

VOICE = f"""You run the Instagram channel {config.HANDLE} ("Sug'urta olami" - "World of Insurance"),
an Uzbekistan channel about insurance: financial literacy, industry news, regulatory documents
and statistics. Audience: ordinary people in Uzbekistan plus finance professionals.
When congratulating someone (athletes, champions), never add "Rahmat" or other thanks: congratulate only.
Style reference: the Uzbek finance-news channel @bankirnews - short punchy headlines, one idea
per slide, numbers up front, clean news-card visuals, no fluff.
Write all post text in {config.LANGUAGE}. Use correct Uzbek apostrophes (o', g').
Never invent numbers, laws, dates or company facts: every fact must come from a source you were
given. If unsure, leave it out. No insurance sales pitches for specific companies, no investment
or legal advice framed as guarantees."""


def _parse(model_cls, prompt: str, effort: str = "medium", max_tokens: int = 16000, content=None):
    resp = client.beta.messages.parse(
        model=config.MODEL,
        max_tokens=max_tokens,
        betas=[FALLBACK_BETA],
        fallbacks="default",
        output_config={"effort": effort},
        system=VOICE,
        messages=[{"role": "user", "content": content or prompt}],
        output_format=model_cls,
    )
    if resp.stop_reason == "refusal" or resp.parsed_output is None:
        raise RuntimeError(f"Claude did not return a {model_cls.__name__} (stop_reason={resp.stop_reason})")
    return resp.parsed_output


# 1. COLLECT ----------------------------------------------------------------
def research(days: int = 7) -> str:
    """Search the web for fresh insurance news, regulations and statistics."""
    prompt = f"""Today is {date.today().isoformat()}. Research what happened in the last {days} days
that matters for insurance in Uzbekistan, plus useful global insurance context.
Look for: regulator decisions and new laws/decrees (lex.uz, the insurance market regulator,
Ministry of Economy and Finance, Central Bank), market statistics (premiums, payouts, number of
insurers), notable company news, new products (OSAGO/OSGO auto, health, property, agro, travel),
and practical consumer topics people are searching for.
Return a briefing: a numbered list of items, each with a one-line summary, key numbers, the date,
and the source URL. Then 5 evergreen financial-literacy ideas suited to this audience."""
    messages = [{"role": "user", "content": prompt}]
    tools = [{"type": "web_search_20260318", "name": "web_search", "max_uses": 30}]
    for _ in range(5):  # continue if the server pauses a long search turn
        # streaming: long web-research turns can run past the SDK's non-streaming limit
        with client.beta.messages.stream(
            model=config.MODEL, max_tokens=32000, betas=[FALLBACK_BETA], fallbacks="default",
            output_config={"effort": "medium"}, system=VOICE, tools=tools, messages=messages,
        ) as stream:
            resp = stream.get_final_message()
        if resp.stop_reason != "pause_turn":
            break
        messages.append({"role": "assistant", "content": resp.content})
    return "\n".join(b.text for b in resp.content if b.type == "text")


# 2-3. PICK TOPICS + PLAN ----------------------------------------------------
def make_plan(briefing: str, learnings: str, start: date, days: int = 7, recent: list[str] | None = None) -> Plan:
    times = ", ".join(config.POST_TIMES)
    mix = ", ".join(f"{k} {int(v * 100)}%" for k, v in config.CONTENT_MIX.items())
    prompt = f"""Build the content plan for {days} days starting {start.isoformat()}.
Exactly {config.POSTS_PER_DAY} posts per day at these Tashkent times: {times}.
Category mix: {mix}. Formats:
- video_carousel (news style: short video with the headline, then 2-4 text slides) for most news
  and regulation items - about 1 per day;
- reel (short vertical news video) for the most shareable topic - 3 to 4 per week;
- carousel (icon cards) for literacy explainers; single for one striking number.
Do not repeat a topic within the week, and do not repeat (or only re-word) any topic already posted
in the last 30 days:
{chr(10).join("- " + t for t in (recent or [])) or "- none"}
Every news/stats/regulation item must cite source_urls from the briefing.

What has worked so far on this channel (use it to choose topics and formats):
{learnings or "No data yet."}

Briefing:
{briefing}"""
    return _parse(Plan, prompt, effort="high")


FORMAT_RULES = {
    "single": "exactly 1 slide (kind cover or stat), no scenes",
    "carousel": "4-7 slides: cover first, cta last, no scenes",
    "video_carousel": "exactly 1 scene (opening video, its text is the news headline, like a news channel) "
                      "plus 2-4 slides of kind text that explain the news in short paragraphs (body up to 220 chars); "
                      "last slide may name the source",
    "reel": "slides empty. Default: exactly 1 scene of 8-12 seconds, one unbroken shot under one news headline "
            "that says the whole story; the details go in the caption. Only when the story needs several numbers or "
            "steps: 3-5 scenes, 15-25 seconds, first scene a hook, each key number in `figure` on its own scene. "
            "Tone: a news channel, calm and official; no emoji and no exclamation marks on screen",
}


# 4-5. WRITE CAPTIONS + SLIDE TEXT --------------------------------------------
def _film_note(films: list[dict]) -> str:
    if not films:
        return ""
    scenes = "\n".join(f"- {f['id']}: {f['shows']}. Fits: {f['topics']}" for f in films)
    return f"""
Famous film scenes you may use as the picture (set `film` to the id):
{scenes}
The audience likes it most when the film scene and the headline tell the same story, with a light touch of
humour: e.g. Chaplin repairs a broken window under a policeman's eye + "Derazangizni birov *sindirib ketsa*,
zararni *kim to\u2018laydi?*". If a scene clearly fits this topic, use it in a one-scene Reel and word the headline
so that it matches what is seen. When two scenes fit equally well, take the colour one. If none fits naturally, leave `film` empty: a well-matched stock clip is better
than a forced film scene. Never use a film scene with deaths, disasters or real victims, never next to a
company's name, and never suggest that the actor recommends anything. Keep footage_query filled in as well."""


def write_post(item: dict, briefing: str, feedback: list[str] | None = None,
               films: list[dict] | None = None) -> Post:
    films_note = _film_note(films or []) if item["format"] == "reel" else ""
    fix = ""
    if feedback:
        fix = "\nA reviewer rejected the previous draft. Fix these issues:\n- " + "\n- ".join(feedback)
    prompt = f"""Create this Instagram post.
Plan item: {json.dumps(item, ensure_ascii=False)}
Rules: format '{item['format']}' -> {FORMAT_RULES[item['format']]}.
Slide titles max 60 characters, bodies max 220. Pick an icon that matches each slide.
Caption: strong first line, short paragraphs, end with a question or a call to save/share.
Hashtags: always include #sugurtaolami and #sugurta (no apostrophes in hashtags), 5-12 total.{fix}{films_note}

Briefing for facts and sources:
{briefing}"""
    return _parse(Post, prompt, effort="medium")


# 6. AUTO CHECK ---------------------------------------------------------------
def review_post(post: Post, briefing: str) -> Review:
    prompt = f"""You are the fact-checker and editor. Approve only if ALL hold:
1. Every number, date, law and company fact is supported by the briefing or the cited sources.
2. Language is natural {config.LANGUAGE}, no spelling errors, no mixed scripts mid-word.
   Exception: a few Russian (Cyrillic) hashtags are intended for reach and are fine.
3. Nothing is misleading, defamatory, a guarantee of payouts, or advertising one insurer.
4. Slide texts fit the limits (title <= 60 chars, body <= 220) and read well on a phone.
5. Useful to an ordinary person in Uzbekistan.
Set approved=false only for blocking problems (rules 1-4, or a post that would embarrass the channel).
Small style suggestions are not a reason to reject: approve and leave issues empty.
Post: {post.model_dump_json()}

Briefing:
{briefing}"""
    return _parse(Review, prompt, effort="high", max_tokens=8000)


# FOOTAGE CHECK (part of step 5) ---------------------------------------------
AUDIENCE_RULES = """The audience is in Uzbekistan, a Muslim-majority, fairly conservative country.
REJECT a clip if it shows any of: foreign money (dollars, euros) or any banknotes that are not Uzbek
so'm; children or people who clearly do not look Central Asian / Uzbek; women or men in revealing or
very casual clothing (tank tops, T-shirts in intimate/bedroom settings, swimwear); alcohol, bars,
parties, kissing or romance; churches, Christmas or other religious symbols; flags or recognisable
foreign cities and street signs in foreign scripts (e.g. Japanese, Chinese, English shop signs);
pork or anything that looks like pork; real celebrities or athletes (we never use people's likeness).
PREFER: no visible faces at all - hands, documents, calculators, phones, cars, roads, buildings,
hospitals, nature, office desks; or modestly dressed adults in professional settings."""


def pick_clip(scene_text: str, thumbs: list[tuple[bytes, str]], person: str | None = None,
              note: str = "", labels: list[str] | None = None) -> int:
    """Look at candidate stock-clip/photo previews; return the index of the best acceptable one, or -1.
    person: for a licensed photo of a named public figure (e.g. a congratulation), allow that person."""
    if not thumbs:
        return -1
    content = []
    for i, (data, mime) in enumerate(thumbs):
        label = f" (file: {labels[i]})" if labels and i < len(labels) else ""
        content.append({"type": "text", "text": f"Candidate {i}{label}:"})
        content.append({"type": "image", "source": {"type": "base64", "media_type": mime,
                                                    "data": base64.b64encode(data).decode()}})
    rules = AUDIENCE_RULES
    if person:
        rules += f"""
EXCEPTION for this scene: it congratulates {person}. Choose a clear, flattering, well-lit photo where
{person} is the main subject (a portrait or at the chessboard), in modest dress. Reject group shots where
he is hard to see, unflattering or blurry photos, and photos that do not seem to show him."""
    if note:
        rules += f"\nNOTE for this scene: {note}"
    content.append({"type": "text", "text": f"""These are preview images (stock video frames or photos) for one
scene of an Instagram Reel. On-screen text of the scene (Uzbek): "{scene_text}"
{rules}
Choose the candidate that fits the scene's meaning best AND breaks none of the reject rules. Prefer sharp,
bright, well-composed images that look like press photography. The viewer must see at once why this picture
goes with this text: a flower, a cup, tree bark or an anonymous blur next to a news headline is a failure.
Reject any picture that shows a readable year other than this year or next year (it is {date.today().year} now), such as
an old calendar.
If every candidate breaks a rule or has only a loose link to the text, choose -1."""})
    try:
        choice = _parse(ClipChoice, "", effort="low", max_tokens=4000, content=content)
    except Exception as e:
        print(f"Image check failed: {e}")
        return -1
    print(f"Image check: picked {choice.index} - {choice.reason}")
    return choice.index if -1 <= choice.index < len(thumbs) else -1


# TRENDS (nightly) -----------------------------------------------------------
def find_trends(day: date, n: int, recent_topics: list[str]) -> TrendList:
    """Find what Uzbek social media is talking about and turn the brand-safe topics into Reel ideas."""
    prompt = f"""Today is {date.today().isoformat()} (Tashkent). Find what people in Uzbekistan are talking
about right now on Instagram, Telegram and in the news (last 1-3 days): viral videos, prices, sports wins
(chess, football, boxing), holidays and seasonal moments (e.g. New Year, winter, weddings), memes, everyday
money and city life topics. Good sources: kun.uz, daryo.uz, gazeta.uz, zamin.uz, uznews, podrobno.uz,
sports.uz, and Uzbek Telegram/Instagram trend roundups.
Then pick the {n} best topics that this insurance channel can turn into a light, clever, useful Reel for
{day.isoformat()}: link the trend to a real insurance or money-protection lesson (car, home, health,
travel, life, policy fine print, fraud, savings), with humour or national pride where it fits.
SKIP: politics, criticism of officials, accidents with victims, deaths, crime victims, religion,
ethnic topics, anything mocking a real private person or company. Never use a real person's image.
Do not repeat these recent topics: {recent_topics[-30:]}
For each pick give the verifiable facts with dates, source URLs, and the Reel idea."""
    messages = [{"role": "user", "content": prompt}]
    tools = [{"type": "web_search_20260318", "name": "web_search", "max_uses": 20}]
    for _ in range(5):
        with client.beta.messages.stream(
            model=config.MODEL, max_tokens=32000, betas=[FALLBACK_BETA], fallbacks="default",
            output_config={"effort": "medium"}, system=VOICE, tools=tools, messages=messages,
        ) as stream:
            resp = stream.get_final_message()
        if resp.stop_reason != "pause_turn":
            break
        messages.append({"role": "assistant", "content": resp.content})
    notes = "\n".join(b.text for b in resp.content if b.type == "text")
    return _parse(TrendList, f"""Turn these trend notes into exactly {n} Reel ideas (fewer only if
fewer are brand-safe and well sourced). Keep facts exactly as in the notes.

{notes}""", effort="low")


# 8. ANALYZE ------------------------------------------------------------------
def check_condition(condition: str) -> "ConditionCheck":
    """Web search: has this event (e.g. a match result) been confirmed yet?"""
    from .models import ConditionCheck
    prompt = f"""Now is {datetime.now(timezone.utc).isoformat(timespec='minutes')} UTC.
Check with a web search whether this is CONFIRMED by reliable, current sources (official site, major news,
live results): "{condition}".
Answer yes only if the final result is reported. If the event has not finished yet or sources disagree,
the answer is unknown. If the opposite result is confirmed, the answer is no."""
    messages = [{"role": "user", "content": prompt}]
    tools = [{"type": "web_search_20260318", "name": "web_search", "max_uses": 8}]
    with client.beta.messages.stream(
        model=config.MODEL, max_tokens=8000, betas=[FALLBACK_BETA], fallbacks="default",
        output_config={"effort": "low"}, tools=tools, messages=messages,
    ) as stream:
        resp = stream.get_final_message()
    notes = "\n".join(b.text for b in resp.content if b.type == "text")
    return _parse(ConditionCheck, f"Condition: {condition}\n\nFindings:\n{notes}", effort="low")


def learn(metrics: list[dict], old: str) -> str:
    if not metrics:
        return old
    prompt = f"""Here are stats for our recent Instagram posts (reach, likes, saves, shares,
comments) with their category, format and topic:
{json.dumps(metrics, ensure_ascii=False)[:60000]}

Previous learnings:
{old or 'none'}

Write updated learnings in English, max 12 bullet points: which categories, formats, topics,
hooks and posting times perform best and worst, and what to do more or less of next week.
Return only the bullets."""
    resp = client.beta.messages.create(
        model=config.MODEL, max_tokens=4000, betas=[FALLBACK_BETA], fallbacks="default",
        output_config={"effort": "low"}, messages=[{"role": "user", "content": prompt}],
    )
    return "\n".join(b.text for b in resp.content if b.type == "text").strip() or old


def next_monday(today: date) -> date:
    return today + timedelta(days=(7 - today.weekday()) % 7 or 7)
