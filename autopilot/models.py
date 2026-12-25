"""Shapes of the data Claude returns (validated with structured outputs)."""
from typing import List, Literal
from pydantic import BaseModel, Field

Category = Literal["news", "literacy", "stats", "regulation"]
Icon = Literal[
    "shield", "shield-check", "umbrella", "car", "house", "heart-pulse", "stethoscope",
    "plane", "briefcase", "landmark", "scale", "gavel", "file-text", "scroll", "newspaper",
    "chart-column", "chart-line", "trending-up", "trending-down", "percent", "wallet",
    "banknote", "coins", "piggy-bank", "calculator", "hand-coins", "users", "user", "baby",
    "flame", "droplets", "cloud-lightning", "tractor", "building-2", "factory", "ship",
    "truck", "lightbulb", "circle-help", "triangle-alert", "circle-check", "calendar",
    "clock", "globe", "badge-percent", "handshake", "award", "graduation-cap", "book-open",
    "info", "siren", "activity",
]


class Slide(BaseModel):
    kind: Literal["cover", "text", "stat", "list", "cta"]
    icon: Icon
    title: str = Field(description="Short headline, max ~60 characters")
    body: str = Field(default="", description="Max ~220 characters. Empty for cover/stat if not needed")
    stat_value: str = Field(default="", description="Only for kind=stat, e.g. '12,4 trln' or '+18%'")
    stat_label: str = Field(default="", description="Only for kind=stat, 1-4 words")
    bullets: List[str] = Field(default_factory=list, description="Only for kind=list, 2-5 short items")


class Scene(BaseModel):
    footage_query: str = Field(description="2-4 English words to search free stock photos and video, e.g. 'signing contract pen'. Name ONE concrete object or place that a viewer connects with the headline at once; no abstract or decorative ideas. Prefer scenes WITHOUT people's faces: hands, documents, calculator, phone, car, road, building, hospital, office desk. Never ask for money/cash/banknotes, children, women, couples, parties, flags or foreign cities. No brands or people's names")
    footage_alt: str = Field(default="", description="A second, simpler search with the same meaning, used if the first finds nothing suitable, e.g. 'contract'")
    film: str = Field(default="", description="Id of a film scene from the list in the prompt, only if it clearly illustrates this scene's text. Otherwise empty")
    figure: str = Field(default="", description="Only when the scene is about ONE key number: that number with its unit, max 14 characters, e.g. '12,5 trln so‘m' or '+27,3%'. It is shown very large, so do not repeat it in text")
    text: str = Field(description="On-screen news headline, max ~60 characters, one plain sentence, no emoji. Wrap 1-3 key words in *asterisks* to highlight them in gold")
    seconds: int = Field(description="3-8 seconds")


class Post(BaseModel):
    category: Category
    topic: str
    slides: List[Slide] = Field(description="1 slide = single image post; 3-7 = carousel. First is cover. For video_carousel: the text slides that follow the video (2-4, kind text). For reel: empty list.")
    scenes: List[Scene] = Field(default_factory=list, description="video_carousel: exactly 1 scene (the opening video). reel: 3-6 scenes telling the story. Otherwise empty.")
    caption: str = Field(description="Instagram caption, hook in first line, max ~1500 chars")
    hashtags: List[str] = Field(description="5-12 hashtags without spaces, Uzbek + Russian mix")
    sources: List[str] = Field(description="URLs the facts come from. Empty only for evergreen literacy posts")


class PlanItem(BaseModel):
    date: str = Field(description="YYYY-MM-DD")
    time: str = Field(description="HH:MM Tashkent time")
    category: Category
    topic: str
    angle: str = Field(description="What makes this post useful or interesting, one sentence")
    format: Literal["single", "carousel", "video_carousel", "reel"]
    source_urls: List[str]


class TrendIdea(BaseModel):
    topic: str = Field(description="Short name of the trend, English")
    what_happened: str = Field(description="2-3 sentences with the verifiable facts, dates and numbers")
    source_urls: List[str]
    idea: str = Field(description="How Sug'urta olami turns it into a light, useful insurance Reel: hook line in Uzbek, the 3-5 scenes in brief, the lesson")
    fit: Literal["high", "medium"]


class TrendList(BaseModel):
    ideas: List[TrendIdea]


class Plan(BaseModel):
    week_theme: str
    items: List[PlanItem]


class ClipChoice(BaseModel):
    reason: str = Field(description="One short sentence")
    index: int = Field(description="Chosen candidate number, or -1 if none is acceptable")


class Review(BaseModel):
    approved: bool
    issues: List[str] = Field(description="Concrete problems; empty if approved")


class ConditionCheck(BaseModel):
    answer: Literal["yes", "no", "unknown"] = Field(description="yes = confirmed true by reliable sources; no = confirmed false; unknown = not decided yet or unclear")
    evidence: str = Field(description="One or two sentences with the result found and its source URL")
