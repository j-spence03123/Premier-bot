"""Render normalized tactical markers over a supplied top-down map image, and the strategy page."""

import io
import math
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageOps, UnidentifiedImageError

from .assets import (
    BACKGROUND,
    BLUE,
    BODY_TEXT,
    CORAL,
    MUTED,
    PANEL,
    PANEL_EDGE,
    TEXT,
    draw_pill,
    encode_png,
    fit_text,
    match_font,
    paste_contained,
)
from .help_card import _wrap

SMOKE = (122, 92, 192)
UTILITY = (255, 209, 102)
PLAYER = CORAL
# Paths go under everything, then areas, then point markers, so a route never hides a player number.
DRAW_ORDER = {"path": 0, "smoke": 1, "utility": 2, "site": 3, "step": 4, "player": 4}


def side_colour(side):
    return BLUE if str(side).casefold().startswith("def") else CORAL


def _dashed_polyline(draw, points, colour, width, dash=18, gap=10):
    carry = 0.0  # how far into the current dash/gap cycle the previous segment ended
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        length = math.hypot(x1 - x0, y1 - y0)
        if not length:
            continue
        position = 0.0
        while position < length:
            cycle = (position + carry) % (dash + gap)
            if cycle < dash:
                step = min(dash - cycle, length - position)
                start, end = position / length, (position + step) / length
                draw.line((x0 + (x1 - x0) * start, y0 + (y1 - y0) * start, x0 + (x1 - x0) * end, y0 + (y1 - y0) * end),
                          fill=colour, width=width)
            else:
                step = min(dash + gap - cycle, length - position)
            position += step
        carry = (carry + length) % (dash + gap)


def _label(draw, x, y, text, label_font):
    """Text on a dark pill so it reads over any part of the map."""
    width = int(label_font.getlength(text)) + 18
    draw.rounded_rectangle((x, y - 15, x + width, y + 15), radius=6, fill=(17, 17, 22, 220), outline=(70, 67, 77))
    draw.text((x + 9, y), text, font=label_font, fill=TEXT, anchor="lm")


def _smoke(size):
    """Soft purple disc with blurred edges."""
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse((10, 10, size - 10, size - 10), fill=215)
    layer = Image.new("RGBA", (size, size), (*SMOKE, 0))
    layer.putalpha(mask.filter(ImageFilter.GaussianBlur(5)))
    return layer


def draw_markers(image, left, top, base, markers):
    """Draw markers whose coordinates are normalized to ``base`` placed at (left, top)."""
    overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    label_font, small_font = match_font(16, True), match_font(17, True)
    labels = []

    def point(x, y):
        return (left + round(x * max(base.width - 1, 0)), top + round(y * max(base.height - 1, 0)))

    def key(marker):
        return DRAW_ORDER.get(marker.get("kind") if isinstance(marker, dict) else None, 9)

    for marker in sorted(markers, key=key):
        try:
            kind = marker["kind"]
            x, y = point(marker["x"], marker["y"])
            label = str(marker.get("label", ""))[:40]
            if kind == "path":
                points = [point(px, py) for px, py in marker.get("points", [])]
                if len(points) < 2:
                    continue
                draw.line(points, fill=(17, 17, 22, 170), width=13, joint="curve")
                _dashed_polyline(draw, points, PLAYER, 7)
                end, before = points[-1], points[-2]
                angle = math.atan2(end[1] - before[1], end[0] - before[0])
                tip = (end[0] + 6 * math.cos(angle), end[1] + 6 * math.sin(angle))
                wings = [(end[0] - 16 * math.cos(angle + d * 0.5), end[1] - 16 * math.sin(angle + d * 0.5)) for d in (-1, 1)]
                draw.polygon([tip, wings[0], wings[1]], fill=PLAYER)
            elif kind == "smoke":
                smoke = _smoke(92)
                overlay.alpha_composite(smoke, (x - 46, y - 46))
            elif kind == "utility":
                draw.polygon(((x, y - 16), (x + 16, y), (x, y + 16), (x - 16, y)), fill=UTILITY, outline=(255, 243, 196))
            elif kind in ("player", "step"):
                draw.ellipse((x - 20, y - 20, x + 20, y + 20), fill=PLAYER, outline=(255, 255, 255), width=3)
            elif kind == "site":
                draw.rounded_rectangle((x - 22, y - 22, x + 22, y + 22), radius=6, fill=(17, 17, 22), outline=TEXT,
                                       width=3)
            else:
                continue
            if label:
                if kind in ("player", "step", "site") and len(label) <= 2:
                    draw.text((x, y), label, font=match_font(24 if kind == "site" else 19, True), fill=(255, 255, 255),
                              anchor="mm")
                else:
                    offset = 50 if kind == "smoke" else 26
                    labels.append((x + offset, y, label))
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
    for x, y, label in labels:
        _label(draw, x, y, label, small_font if len(label) <= 14 else label_font)
    base_rgba = image.convert("RGBA")
    base_rgba.alpha_composite(overlay)
    image.paste(base_rgba.convert("RGB"))


def draw_legend(draw, x, y):
    legend_font = match_font(15)
    items = [("player", "Player"), ("smoke", "Smoke"), ("utility", "Utility"), ("path", "Route"), ("site", "Site")]
    for kind, text in items:
        if kind == "player":
            draw.ellipse((x, y - 9, x + 18, y + 9), fill=PLAYER, outline=(255, 255, 255), width=2)
            x += 26
        elif kind == "smoke":
            draw.ellipse((x, y - 10, x + 20, y + 10), fill=SMOKE)
            x += 28
        elif kind == "utility":
            draw.polygon(((x + 8, y - 8), (x + 16, y), (x + 8, y + 8), (x, y)), fill=UTILITY)
            x += 24
        elif kind == "path":
            for start in (0, 12, 24):
                draw.line((x + start, y, x + start + 8, y), fill=PLAYER, width=4)
            x += 42
        else:
            draw.rounded_rectangle((x, y - 9, x + 18, y + 9), radius=4, fill=(17, 17, 22), outline=TEXT, width=2)
            x += 26
        draw.text((x, y), text, font=legend_font, fill=MUTED, anchor="lm")
        x += draw.textlength(text, font=legend_font) + 22


def _load_background(background, size):
    try:
        if isinstance(background, Image.Image):
            base = background.convert("RGBA")
        elif background and Path(background).is_file():
            with Image.open(background) as source:
                base = source.convert("RGBA")
        else:
            return None
        base = ImageOps.contain(base, (size, size), method=Image.Resampling.LANCZOS)
    except (OSError, ValueError, UnidentifiedImageError):
        return None
    return base if base.width and base.height else None


def render_playbook_card(map_name, side, strategy_name, background, markers, *, header=True):
    """Return a PNG buffer, or None if the map image is missing or unreadable.

    Marker coordinates are normalized to the displayed map image, not the card. `background` is a trusted local
    path or a Pillow image, never a remote URL. ``header=False`` leaves out the title, for embedding the diagram in
    the strategy page.
    """
    size = 936
    base = _load_background(background, size)
    if base is None:
        return None
    top_space = 118 if header else 0
    width = size + 88
    height = top_space + size + 56
    image = Image.new("RGB", (width, height), BACKGROUND)
    draw = ImageDraw.Draw(image)
    if header:
        _, pill_right = draw_pill(image, 44, 26, str(side).upper() or "PLAYBOOK", side_colour(side), match_font(14, True),
                                  height=28)
        draw = ImageDraw.Draw(image)
        draw.text((pill_right + 12, 40), str(map_name).upper()[:40], font=match_font(14, True), fill=MUTED, anchor="lm")
        draw.text((44, 90), fit_text(draw, strategy_name, match_font(32, True), width - 88), font=match_font(32, True),
                  fill=TEXT, anchor="lm")
    frame = (44, top_space, 44 + size, top_space + size)
    draw.rounded_rectangle(frame, radius=10, fill=(24, 23, 28))
    left, map_top = 44 + (size - base.width) // 2, top_space + (size - base.height) // 2
    dimmed = Image.blend(Image.new("RGBA", base.size, (24, 23, 28, 0)), base, 0.82)
    image.paste(dimmed, (left, map_top), dimmed)
    draw_markers(image, left, map_top, base, markers)
    draw_legend(ImageDraw.Draw(image), 44, top_space + size + 28)
    return encode_png(image)


ROLE_LINE = re.compile(r"^\s*(\d+)[.)]\s*(.+)$")


def _parse_text(page_text):
    text = str(page_text or "").replace("**", "").replace("​", "")
    text = text.replace("\n\nTactical diagram\nAvailable with this strategy.", "")
    if text.startswith("Description\n"):
        text = text[len("Description\n"):]
    return text


def render_strategy_card(strategy, page_text, image_bytes=None, agent_icons=None):
    """Strategy text with its image on the right (or underneath when there is none), without cropping either.

    Lines like "1. Jett — entry" become numbered role rows, with the agent's icon when ``agent_icons`` has it.
    """
    agent_icons = {str(name).casefold(): icon for name, icon in (agent_icons or {}).items()}
    width, pad = 1200, 32
    art = None
    if image_bytes:
        try:
            with Image.open(io.BytesIO(image_bytes)) as source:
                art = ImageOps.contain(source.convert("RGBA"), (600, 1000), method=Image.Resampling.LANCZOS)
        except (OSError, ValueError, UnidentifiedImageError):
            art = None
    column = width - 2 * pad - (art.width + 36 if art else 0)
    title_font, body_font = match_font(36, True), match_font(19)
    measure = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    title_lines = _wrap(measure, strategy.get("name") or "Playbook", title_font, column)
    blocks = []  # ("text", line) | ("heading", text) | ("role", number, text) | ("gap",)
    for paragraph in _parse_text(page_text).splitlines():
        stripped = paragraph.strip()
        if not stripped:
            blocks.append(("gap",))
        elif ROLE_LINE.match(stripped):
            number, rest = ROLE_LINE.match(stripped).groups()
            blocks.append(("role", number, rest))
        elif len(stripped) <= 24 and not stripped.endswith((".", "!", "?")) and " " not in stripped.strip(":"):
            blocks.append(("heading", stripped.rstrip(":")))
        else:
            blocks.extend(("text", line) for line in _wrap(measure, stripped, body_font, column))
    heights = {"text": 30, "heading": 48, "role": 62, "gap": 14}
    text_top = 78 + len(title_lines) * 44 + 14
    text_bottom = text_top + sum(heights[block[0]] for block in blocks)
    art_bottom = pad + art.height if art else 0
    height = max(text_bottom, art_bottom) + pad
    image = Image.new("RGB", (width, max(height, 180)), BACKGROUND)
    draw = ImageDraw.Draw(image)
    side = str(strategy.get("side", ""))
    _, pill_right = draw_pill(image, pad, 30, side.upper() or "PLAYBOOK", side_colour(side), match_font(14, True),
                              height=28)
    draw = ImageDraw.Draw(image)
    draw.text((pill_right + 12, 44), str(strategy.get("map", "")).upper(), font=match_font(14, True), fill=MUTED,
              anchor="lm")
    for index, line in enumerate(title_lines):
        draw.text((pad, 78 + index * 44), line, font=title_font, fill=TEXT, anchor="lt")
    y = text_top
    for block in blocks:
        kind = block[0]
        if kind == "text":
            draw.text((pad, y + 4), block[1], font=body_font, fill=BODY_TEXT, anchor="lt")
        elif kind == "heading":
            heading_font = match_font(15, True)
            draw.text((pad, y + 24), block[1].upper(), font=heading_font, fill=CORAL, anchor="lm")
            draw.line((pad + draw.textlength(block[1].upper(), font=heading_font) + 14, y + 25, pad + column, y + 25),
                      fill=(64, 61, 70))
        elif kind == "role":
            number, rest = block[1], block[2]
            draw.rounded_rectangle((pad, y + 4, pad + column, y + 56), radius=10, fill=PANEL, outline=PANEL_EDGE)
            draw.ellipse((pad + 12, y + 16, pad + 40, y + 44), fill=PLAYER)
            draw.text((pad + 26, y + 30), number, font=match_font(15, True), fill=(255, 255, 255), anchor="mm")
            text_x = pad + 54
            agent = next((name for name in agent_icons if rest.casefold().startswith(name)), None)
            if agent:
                paste_contained(image, agent_icons[agent], (text_x, y + 10, text_x + 40, y + 50))
                draw = ImageDraw.Draw(image)
                text_x += 52
                name_text, remainder = rest[:len(agent)], rest[len(agent):].lstrip(" —–-:").strip()
                draw.text((text_x, y + 30), name_text, font=match_font(17, True), fill=TEXT, anchor="lm")
                if remainder:
                    rem_x = text_x + draw.textlength(name_text, font=match_font(17, True)) + 10
                    draw.text((rem_x, y + 30), fit_text(draw, remainder, match_font(16), pad + column - rem_x - 12),
                              font=match_font(16), fill=BODY_TEXT, anchor="lm")
            else:
                draw.text((text_x, y + 30), fit_text(draw, rest, match_font(16), pad + column - text_x - 12),
                          font=match_font(16), fill=BODY_TEXT, anchor="lm")
        y += heights[kind]
    if art:
        image.paste(art, (width - pad - art.width, pad), art)
    return encode_png(image)
