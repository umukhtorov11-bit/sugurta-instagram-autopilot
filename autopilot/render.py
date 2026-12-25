"""7. DESIGN VISUALS: turn slide text into branded 1080x1350 news cards."""
import json
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from . import config
from .models import Post, Slide

W, H = 1080, 1350
PAD = 84
C = config.COLORS
FONT = str(config.ASSETS / "fonts" / "Montserrat.ttf")
ICON_FONT = str(config.ASSETS / "fonts" / "lucide.ttf")
ICONS = json.loads((config.ASSETS / "icons.json").read_text())
CATEGORY_LABEL = {"news": "YANGILIK", "literacy": "MASLAHAT", "stats": "STATISTIKA", "regulation": "QONUNCHILIK"}


def font(size: int, weight: str = "Bold") -> ImageFont.FreeTypeFont:
    f = ImageFont.truetype(FONT, size)
    try:
        f.set_variation_by_name(weight)
    except Exception:
        pass
    return f


def icon_glyph(name: str, size: int):
    return chr(ICONS.get(name, ICONS["shield"])), ImageFont.truetype(ICON_FONT, size)


_BG = None


def background() -> Image.Image:
    global _BG
    if _BG is None:
        grad = Image.new("RGB", (1, H))
        for y in range(H):
            t = y / (H - 1)
            grad.putpixel((0, y), tuple(int(a + (b - a) * t) for a, b in zip(C["bg_top"], C["bg_bottom"])))
        _BG = grad.resize((W, H)).convert("RGBA")
        # soft decorative circles
        deco = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(deco)
        d.ellipse((W - 420, -260, W + 260, 420), fill=(255, 255, 255, 10))
        d.ellipse((-300, H - 380, 360, H + 280), fill=(255, 190, 30, 14))
        _BG = Image.alpha_composite(_BG, deco)
    return _BG.copy()


def wrap(draw, text: str, fnt, max_w: int) -> list[str]:
    lines, line = [], ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if draw.textlength(trial, font=fnt) <= max_w:
            line = trial
        else:
            if line:
                lines.append(line)
            line = word
    if line:
        lines.append(line)
    return lines


def fit_text(draw, text, max_w, max_h, start, minimum, weight="Bold", spacing=1.18):
    size = start
    while size >= minimum:
        f = font(size, weight)
        lines = wrap(draw, text, f, max_w)
        h = len(lines) * size * spacing
        if h <= max_h:
            return f, lines, size
        size -= 4
    f = font(minimum, weight)
    return f, wrap(draw, text, f, max_w), minimum


def draw_lines(draw, lines, f, size, x, y, fill, spacing=1.18):
    for ln in lines:
        draw.text((x, y), ln, font=f, fill=fill)
        y += int(size * spacing)
    return y


def header(draw, category: str):
    g, f = icon_glyph("shield-check", 46)
    draw.text((PAD, PAD - 4), g, font=f, fill=C["accent"])
    draw.text((PAD + 62, PAD + 2), config.BRAND_NAME, font=font(32, "ExtraBold"), fill=C["text"])
    label = CATEGORY_LABEL.get(category, category.upper())
    lf = font(24, "Bold")
    tw = draw.textlength(label, font=lf)
    x1 = W - PAD
    draw.rounded_rectangle((x1 - tw - 44, PAD - 2, x1, PAD + 48), radius=25, fill=C["accent"])
    draw.text((x1 - tw - 22, PAD + 8), label, font=lf, fill=C["bg_top"])


def footer(draw, idx: int, total: int, last: bool):
    y = H - PAD - 30
    draw.line((PAD, y - 34, W - PAD, y - 34), fill=(60, 88, 130), width=2)
    draw.text((PAD, y), config.HANDLE, font=font(28, "SemiBold"), fill=C["muted"])
    if total > 1:
        txt = f"{idx}/{total}" + ("" if last else "   →")
        f = font(28, "Bold")
        draw.text((W - PAD - draw.textlength(txt, font=f), y), txt, font=f, fill=C["accent"])


def icon_badge(img, name: str, cx: int, cy: int, r: int):
    d = ImageDraw.Draw(img)
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=C["accent"])
    g, f = icon_glyph(name, int(r * 1.05))
    bbox = d.textbbox((0, 0), g, font=f)
    w, h = bbox[2] - bbox[0], bbox[3] - bbox[1]
    d.text((cx - w / 2 - bbox[0], cy - h / 2 - bbox[1]), g, font=f, fill=C["bg_top"])


def render_slide(slide: Slide, category: str, idx: int, total: int) -> Image.Image:
    img = background()
    d = ImageDraw.Draw(img)
    header(d, category)
    maxw = W - 2 * PAD
    top = PAD + 140

    if slide.kind == "cover":
        icon_badge(img, slide.icon, PAD + 90, top + 90, 90)
        f, lines, s = fit_text(d, slide.title, maxw, 560, 96, 56, "ExtraBold", 1.1)
        y = draw_lines(d, lines, f, s, PAD, top + 240, C["text"], 1.1)
        d.rectangle((PAD, y + 24, PAD + 140, y + 34), fill=C["accent"])
        if slide.body:
            bf, bl, bs = fit_text(d, slide.body, maxw, H - y - 300, 40, 30, "Medium", 1.3)
            draw_lines(d, bl, bf, bs, PAD, y + 70, C["muted"], 1.3)

    elif slide.kind == "stat":
        icon_badge(img, slide.icon, W // 2, top + 80, 72)
        vf, vl, vs = fit_text(d, slide.stat_value or "—", maxw, 260, 180, 90, "Black", 1.0)
        y = top + 210
        for ln in vl:
            d.text(((W - d.textlength(ln, font=vf)) / 2, y), ln, font=vf, fill=C["accent"])
            y += vs
        lf = font(40, "Bold")
        lab = slide.stat_label.upper()
        d.text(((W - d.textlength(lab, font=lf)) / 2, y + 20), lab, font=lf, fill=C["text"])
        y += 110
        tf, tl, ts = fit_text(d, slide.title, maxw, 220, 56, 38, "ExtraBold", 1.15)
        for ln in tl:
            d.text(((W - d.textlength(ln, font=tf)) / 2, y), ln, font=tf, fill=C["text"])
            y += int(ts * 1.15)
        if slide.body:
            bf, bl, bs = fit_text(d, slide.body, maxw - 40, H - y - 260, 36, 28, "Medium", 1.3)
            y += 24
            for ln in bl:
                d.text(((W - d.textlength(ln, font=bf)) / 2, y), ln, font=bf, fill=C["muted"])
                y += int(bs * 1.3)

    else:  # text, list, cta
        icon_badge(img, slide.icon, PAD + 56, top + 56, 56)
        f, lines, s = fit_text(d, slide.title, maxw, 300, 68, 44, "ExtraBold", 1.12)
        y = draw_lines(d, lines, f, s, PAD, top + 150, C["text"], 1.12) + 30
        panel_top, inner, room = y, maxw - 70, H - PAD - 110 - y - 88
        # lay out first, then draw the panel to fit the content
        blocks = []  # (kind, font, lines, size, spacing)
        used = 0
        if slide.kind == "list" and slide.bullets:
            each = room * (0.8 if slide.body else 1.0) / len(slide.bullets)
            for b in slide.bullets:
                bf, bl, bs = fit_text(d, b, inner - 60, each - 26, 42, 28, "SemiBold", 1.25)
                blocks.append(("bullet", bf, bl, bs, 1.25))
                used += len(bl) * int(bs * 1.25) + 26
        if slide.body:
            big = 46 if slide.kind != "list" else 34
            bf, bl, bs = fit_text(d, slide.body, inner, room - used, big, 28, "Medium", 1.35)
            blocks.append(("body", bf, bl, bs, 1.35))
            used += len(bl) * int(bs * 1.35)
        panel = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(panel).rounded_rectangle(
            (PAD - 10, panel_top, W - PAD + 10, panel_top + used + 88), radius=36, fill=(255, 255, 255, 20))
        img.alpha_composite(panel)
        d = ImageDraw.Draw(img)
        y = panel_top + 44
        for kind, bf, bl, bs, sp in blocks:
            if kind == "bullet":
                g, gf = icon_glyph("circle-check", 40)
                d.text((PAD + 24, y + 2), g, font=gf, fill=C["accent"])
                y = draw_lines(d, bl, bf, bs, PAD + 84, y, C["text"], sp) + 26
            else:
                color = C["muted"] if slide.kind == "list" else C["text"]
                y = draw_lines(d, bl, bf, bs, PAD + 26, y, color, sp)

    footer(ImageDraw.Draw(img), idx, total, idx == total)
    return img.convert("RGB")


def render_post(post: Post, folder: Path) -> list[Path]:
    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    for i, s in enumerate(post.slides, 1):
        p = folder / f"slide_{i}.jpg"
        render_slide(s, post.category, i, len(post.slides)).save(p, "JPEG", quality=92)
        paths.append(p)
    return paths


# ---------------------------------------------------------------------------
# News style (like the reference channel): video overlay + plain text slides
# ---------------------------------------------------------------------------
def logo(draw, x: int, y: int, size: int = 34, anchor_right: bool = False):
    g, gf = icon_glyph("shield-check", int(size * 1.35))
    tf = font(size, "ExtraBold")
    tw = draw.textlength(config.BRAND_NAME, font=tf) + size * 1.35 + 14
    if anchor_right:
        x = x - tw
    draw.text((x, y - size * 0.12), g, font=gf, fill=C["accent"])
    draw.text((x + size * 1.35 + 14, y), config.BRAND_NAME, font=tf, fill=C["text"])


_EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\uFE0F\u200D\u20E3]")


def no_emoji(text: str) -> str:
    """The brand font has no emoji (they would show as empty boxes), so on-image text drops them."""
    return re.sub(r"\s{2,}", " ", _EMOJI.sub("", text)).strip()


def no_emoji_lines(text: str) -> str:
    return "\n".join(no_emoji(p) for p in text.split("\n"))


def _highlight_tokens(text: str):
    """'Taksi *kredit ta'tili*:' -> words, each a list of (piece, highlighted)."""
    text = no_emoji(text)
    words, on = [], False
    for raw in text.split():
        pieces = []
        for j, part in enumerate(raw.split("*")):
            if j:
                on = not on
            if part:
                pieces.append((part, on))
        if pieces:
            words.append(pieces)
    return words


def _balance(draw, words, wtext, f, space, max_w, n):
    """Narrowest wrap that still takes n lines."""
    def fill(width):
        out, cur, cw = [], [], 0.0
        for wd in words:
            ww = draw.textlength(wtext(wd), font=f)
            if cur and cw + space + ww > width:
                out.append(cur)
                cur, cw = [], 0.0
            cw += (space if cur else 0) + ww
            cur.append(wd)
        return out + [cur]
    best = fill(max_w)
    for width in range(int(max_w) - 20, int(max_w * 0.5), -20):
        if width < max(draw.textlength(wtext(wd), font=f) for wd in words):
            break
        trial = fill(width)
        if len(trial) > n:
            break
        best = trial
    return best


def draw_highlighted_centered(draw, text, cx, y_bottom, max_w, start=72, minimum=44, max_lines=4):
    words = _highlight_tokens(text)
    wtext = lambda wd: "".join(p for p, _ in wd)
    size = start
    while True:
        f = font(size, "ExtraBold")
        space = draw.textlength(" ", font=f)
        lines, cur, cur_w = [], [], 0.0
        for wd in words:
            ww = draw.textlength(wtext(wd), font=f)
            if cur and cur_w + space + ww > max_w:
                lines.append(cur)
                cur, cur_w = [], 0.0
            cur_w += (space if cur else 0) + ww
            cur.append(wd)
        if cur:
            lines.append(cur)
        if len(lines) <= max_lines or size <= minimum:
            break
        size -= 4
    if len(lines) > 1:  # even line lengths, so no single word is left alone on the last line
        lines = _balance(draw, words, wtext, f, space, max_w, len(lines))
    lh = int(size * 1.2)
    y = y_bottom - lh * len(lines)
    for ln in lines:
        lw = sum(draw.textlength(wtext(wd), font=f) for wd in ln) + space * (len(ln) - 1)
        x = cx - lw / 2
        for wd in ln:
            for piece, hl in wd:
                draw.text((x, y), piece, font=f, fill=C["accent"] if hl else C["text"])
                x += draw.textlength(piece, font=f)
            x += space
        y += lh
    return y_bottom - lh * len(lines)


# --- News frame for videos and covers ------------------------------------------
# A clear picture on top fades into a solid navy panel that carries the headline. The frame (panel,
# logo, arrows) stays still for the whole Reel; only the picture and the text change.
PANEL = C["panel"]


def frame_layout(h: int) -> dict:
    """y positions. Reels: everything important stays inside y 240-1680, the profile grid's crop,
    and above Instagram's own buttons."""
    if h > 1500:
        return {"photo": 1230, "fade": 330, "logo": 270, "text": (1190, 1540), "note": 1580, "arrows": 1640}
    return {"photo": 930, "fade": 260, "logo": 70, "text": (890, 1180), "note": 1210, "arrows": 1270}


def uz(text: str) -> str:
    """Typographic Uzbek letters: o\u2018, g\u2018, and \u2019 for every other apostrophe."""
    text = re.sub(r"(?<=[oOgG])['\u2019`\u02bb]", "\u2018", text)
    return re.sub(r"['`\u02bc]", "\u2019", text)


def frame_panel(w: int, h: int, arrows: bool = True) -> Image.Image:
    """The still part of the frame: navy panel with its fade, white logo, arrows."""
    lay = frame_layout(h)
    alpha = Image.new("L", (1, h))
    start = lay["photo"] - lay["fade"]
    for y in range(h):
        t = min(1, max(0, (y - start) / lay["fade"]))
        a = 255 * t * t * (3 - 2 * t)
        if y < lay["logo"] + 190:  # light shade so the white logo reads on bright pictures
            a = max(a, 105 * (1 - y / (lay["logo"] + 190)) ** 0.8)
        alpha.putpixel((0, y), int(a))
    img = Image.new("RGBA", (w, h), PANEL + (255,))
    img.putalpha(alpha.resize((w, h)))
    d = ImageDraw.Draw(img)
    size = 40 if h > 1500 else 34
    g, gf = icon_glyph("shield-check", int(size * 1.4))
    d.text((70, lay["logo"]), g, font=gf, fill=C["text"], anchor="lm")
    d.text((70 + size * 1.4 + 12, lay["logo"]), uz(config.BRAND_NAME), font=font(size, "ExtraBold"),
           fill=C["text"], anchor="lm")
    if arrows:
        for i in range(3):
            x, y = w - 170 + i * 30, lay["arrows"]
            d.line([(x, y - 20), (x + 20, y), (x, y + 20)], fill=C["text"], width=8, joint="curve")
    return img


def frame_text(text: str, w: int, h: int, figure: str = "", note: str = "") -> Image.Image:
    """The changing part: an optional big number, the headline and a small source/credit line."""
    lay = frame_layout(h)
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    top, bottom = lay["text"]
    maxw = w - 160
    start, lines_max = (72, 4)
    fh = 0
    if figure:
        figure = uz(figure)
        fs = 150 if h > 1500 else 124
        while d.textlength(figure, font=font(fs, "Black")) > maxw:
            fs -= 4
        fh = int(fs * 1.12)
        start, lines_max = 54, 3
    # measure, then centre number + headline together in the text zone
    text = uz(text)
    scratch = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    while True:
        height = bottom - draw_highlighted_centered(scratch, text, w // 2, bottom, maxw, start, 44, lines_max)
        if fh + height <= bottom - top or start <= 44:
            break
        start -= 4
    y = top + max(0, (bottom - top - fh - height) // 2)
    if figure:
        d.text((w / 2, y + fh / 2 - 8), figure, font=font(fs, "Black"), fill=C["accent"], anchor="mm")
    draw_highlighted_centered(d, text, w // 2, y + fh + height, maxw, start, 44, lines_max)
    if note:
        nf = font(26, "Medium")
        note = uz(note) if d.textlength(note, font=nf) <= maxw else note[:58] + "..."
        d.text((w / 2, lay["note"]), note, font=nf, fill=C["muted"], anchor="mm")
    return img


def fit_photo(bg: Image.Image, w: int, h: int) -> Image.Image:
    """Crops a picture to the visible part of the frame (nothing is lost behind the panel)."""
    ph = frame_layout(h)["photo"]
    scale = max(w / bg.width, ph / bg.height)
    img = bg.convert("RGB").resize((round(bg.width * scale + 0.5), round(bg.height * scale + 0.5)), Image.LANCZOS)
    left, top = (img.width - w) // 2, (img.height - ph) // 3  # keep more of the top: that is where faces are
    return img.crop((left, top, left + w, top + ph))


def render_news_text_slide(slide: Slide, idx: int, total: int) -> Image.Image:
    """Plain navy slide with bold paragraphs, logo bottom-right (reference style)."""
    img = Image.new("RGB", (W, H), C["panel"])
    d = ImageDraw.Draw(img)
    text = slide.body or slide.title
    if slide.title and slide.body:
        text = slide.title + "\n" + slide.body
    text = uz(no_emoji_lines(text))
    paras = [p for p in text.split("\n") if p.strip()]
    maxw, maxh = W - 2 * PAD, H - 2 * PAD - 120
    size = 54
    while size > 30:
        f = font(size, "Bold")
        blocks = [wrap(d, p, f, maxw) for p in paras]
        total_h = sum(len(b) for b in blocks) * size * 1.25 + (len(blocks) - 1) * size * 0.8
        if total_h <= maxh:
            break
        size -= 2
    y = PAD + (maxh - total_h) / 2
    for i, b in enumerate(blocks):
        y = draw_lines(d, b, f, size, PAD, int(y), C["text"], 1.25) + size * 0.8
    logo(d, W - PAD, H - PAD - 30, 30, anchor_right=True)
    return img


def render_news_slides(post: Post, folder: Path) -> list[Path]:
    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    for i, s in enumerate(post.slides, 2):
        p = folder / f"slide_{i}.jpg"
        render_news_text_slide(s, i, len(post.slides) + 1).save(p, "JPEG", quality=92)
        paths.append(p)
    return paths


def reel_cover(bg: Image.Image, text: str, credit: str = "", figure: str = "") -> Image.Image:
    """1080x1920 Reel cover: the same frame as the Reel itself."""
    w, h = 1080, 1920
    img = Image.new("RGBA", (w, h), PANEL + (255,))
    img.paste(fit_photo(bg, w, h), (0, 0))
    img = Image.alpha_composite(img, frame_panel(w, h))
    return Image.alpha_composite(img, frame_text(text, w, h, figure, credit)).convert("RGB")
