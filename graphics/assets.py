"""Shared font, color, and drawing helpers for Pillow renderers."""

import io
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageOps

FONT_REG = [
    "segoeui.ttf", "arial.ttf", "DejaVuSans.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
]
FONT_BOLD = [
    "segoeuib.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf",
]
FONT_SERIF = [
    "Georgia.ttf", "DejaVuSerif.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
    "/usr/share/fonts/truetype/liberation2/LiberationSerif-Regular.ttf",
]
FONT_SERIF_BOLD = [
    "Georgia Bold.ttf", "DejaVuSerif-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
    "/usr/share/fonts/truetype/liberation2/LiberationSerif-Bold.ttf",
]
MATCH_FONT_DIR = Path(__file__).resolve().parents[1] / "assets" / "fonts"

COLS = [("ACS", 500), ("K", 565), ("D", 610), ("A", 655), ("+/-", 715), ("K/D", 780), ("ADR", 845), ("HS%", 910), ("FB", 965)]
GREY = (150, 162, 175)
WHITE = (240, 244, 248)
# Tag chip styles: (box colour, text colour[, box opacity]). Each tag gets its own hue so
# chips are recognisable at a glance; ACE and TEAM KILLER use a solid box to stand out.
PLAY_TAG_STYLES = {
    # Gold: big moments
    "MVP": ((104, 87, 39), (238, 214, 139)),            # gold
    "ACE": ((255, 196, 60), (40, 26, 0), 235),          # solid gold
    "KNIFE": ((255, 228, 140), (45, 32, 0), 235),       # solid pale gold
    "4K": ((104, 98, 39), (238, 230, 139)),             # yellow-gold
    "3K": ((92, 84, 54), (224, 212, 160)),              # soft brass
    "CLUTCH": ((104, 77, 39), (238, 197, 139)),         # amber
    # Green and teal: good play
    "ENTRY": ((39, 104, 71), (139, 238, 189)),          # green
    "SURVIVOR": ((39, 104, 50), (139, 238, 156)),       # leaf green
    "ASSIST KING": ((39, 104, 93), (139, 238, 222)),    # teal
    "DAMAGE DEALER": ((66, 104, 39), (180, 238, 139)),  # lime
    "DINK MACHINE": ((50, 104, 39), (156, 238, 139)),   # fresh green
    "OPERATOR": ((39, 98, 104), (139, 230, 238)),       # cyan
    "PLANTER": ((50, 93, 79), (156, 222, 200)),         # sage
    "MARTYR": ((84, 80, 66), (236, 228, 196)),          # halo ivory
    # Purple: cheeky
    "ECO FRAUD": ((77, 39, 104), (197, 139, 238)),      # purple
    "EXIT FARMER": ((55, 39, 104), (164, 139, 238)),    # indigo
    "BODY SHOOTER": ((98, 39, 104), (230, 139, 238)),   # orchid
    "PASSENGER": ((56, 56, 86), (165, 165, 212)),       # dusty lavender
    "KILL STEALER": ((110, 30, 80), (255, 130, 200)),   # hot pink
    # Red: roasts
    "BAITED": ((104, 39, 55), (238, 139, 164)),         # rose
    "LVP": ((104, 39, 39), (238, 139, 139)),            # red
    "VICTIM": ((125, 16, 36), (255, 196, 204), 235),    # solid crimson
    "GIGA VICTIM": ((60, 6, 16), (255, 70, 90), 245),   # solid near-black with blood-red text
    "PI": ((150, 98, 40), (255, 236, 200), 235),        # solid pie crust: 3/14 at some point
    "TEAM KILLER": ((200, 30, 30), (255, 255, 255), 235),  # solid red
    "CHOKER": ((104, 58, 32), (240, 170, 120)),         # rust
    "TOURIST": ((88, 72, 52), (224, 196, 160)),         # sand
    "KNIFED": ((44, 44, 52), (255, 140, 140)),          # steel with red text
    "AFK": ((70, 72, 80), (205, 208, 218)),             # grey
}


def font(size, bold=False, serif=False):
    candidates = (FONT_SERIF_BOLD if bold else FONT_SERIF) if serif else (FONT_BOLD if bold else FONT_REG)
    for name in candidates:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size)
    except TypeError:
        return ImageFont.load_default()


def match_font(size, bold=False, serif=False):
    """Use bundled match-card fonts so Windows and Linux render consistently."""
    name = ("Lora-Bold.ttf" if bold else "Lora-Regular.ttf") if serif else (
        "Roboto-Bold.ttf" if bold else "Roboto-Regular.ttf"
    )
    try:
        return ImageFont.truetype(str(MATCH_FONT_DIR / name), size)
    except OSError:
        return font(size, bold=bold, serif=serif)


def supports(image_font, text):
    """True when ``image_font`` has a glyph for every visible character in ``text``."""
    try:
        missing = bytes(image_font.getmask("\ue000"))
    except Exception:
        return True
    return all(char.isspace() or bytes(image_font.getmask(char)) != missing for char in set(text))


def fallback_font(size, bold=False):
    """Noto Sans SC: Roboto's companion with Chinese, Japanese, Cyrillic, Greek and Vietnamese."""
    try:
        return ImageFont.truetype(str(MATCH_FONT_DIR / ("NotoSansSC-Bold.ttf" if bold else "NotoSansSC-Regular.ttf")), size)
    except OSError:
        return None


def readable_font(text, size, bold=False):
    """Roboto when it can draw ``text``, then Noto Sans SC, then the best system font."""
    bundled = match_font(size, bold)
    if supports(bundled, text):
        return bundled
    noto = fallback_font(size, bold)
    if noto is not None and supports(noto, text):
        return noto
    return font(size, bold=bold)


def draw_soft_box(image, box, fill, opacity=224, radius=4, *, outline=None):
    """Draw a lightly transparent, antialiased chip on an existing RGB image."""
    left, top, right, bottom = box
    width, height = right - left, bottom - top
    scale = 4
    layer = Image.new("RGBA", (width * scale, height * scale), (0, 0, 0, 0))
    ImageDraw.Draw(layer).rounded_rectangle(
        (0, 0, width * scale - 1, height * scale - 1),
        radius=radius * scale,
        fill=(*fill, opacity),
        outline=outline,
        width=2 * scale,
    )
    layer = layer.resize((width, height), Image.Resampling.LANCZOS)
    base = image.crop((left, top, right, bottom)).convert("RGBA")
    base.alpha_composite(layer)
    image.paste(base.convert("RGB"), (left, top))


def load_icon_image(path, size):
    """Load, contain, and center a cached icon image."""
    source = Image.open(path).convert("RGBA")
    fitted = ImageOps.contain(source, (size, size), method=Image.Resampling.LANCZOS)
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    canvas.alpha_composite(fitted, ((size - fitted.width) // 2, (size - fitted.height) // 2))
    return canvas


def encode_png(image):
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    buffer.seek(0)
    return buffer


def wrap_image_text(draw, text, image_font, max_width, max_lines=2, *, keep_nonbreaking_spaces=False):
    words = text.split(" ") if keep_nonbreaking_spaces else text.split()
    lines, current, truncated = [], "", False
    for word in words:
        candidate = f"{current} {word}".strip()
        if current and draw.textlength(candidate, font=image_font) > max_width:
            lines.append(current)
            current = word
            if len(lines) == max_lines:
                truncated = True
                break
        else:
            current = candidate
    if current and len(lines) < max_lines:
        lines.append(current)
    if truncated and lines:
        lines[-1] = lines[-1].rstrip(" .") + "..."
    return lines


WIN_COLOR, LOSS_COLOR, DRAW_COLOR = (102, 207, 147), (240, 99, 106), (171, 170, 182)


def result_color(won):
    """Green for a win, red for a loss, grey for a draw or unknown result."""
    return WIN_COLOR if won is True else LOSS_COLOR if won is False else DRAW_COLOR


def draw_gradient_box(image, box, color, start_opacity, end_opacity, radius=8, direction="horizontal",
                      outline=None, fade_at=1.0):
    """Rounded box filled with ``color`` fading from ``start_opacity`` to ``end_opacity``.

    ``direction`` is "horizontal" (left to right) or "vertical" (top to bottom); the fade finishes at
    ``fade_at`` of the way across and holds ``end_opacity`` after that.
    """
    left, top, right, bottom = box
    width, height = right - left, bottom - top
    if width <= 0 or height <= 0:
        return
    length = width if direction == "horizontal" else height
    stop = max(1, round(length * fade_at))
    ramp = [round(start_opacity + (end_opacity - start_opacity) * min(i / stop, 1)) for i in range(length)]
    strip = Image.new("L", (length, 1))
    strip.putdata(ramp)
    alpha = strip.resize((width, height)) if direction == "horizontal" else strip.transpose(
        Image.Transpose.ROTATE_270).resize((width, height))
    scale = 4
    mask = Image.new("L", (width * scale, height * scale), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, width * scale - 1, height * scale - 1),
                                           radius=radius * scale, fill=255)
    mask = mask.resize((width, height), Image.Resampling.LANCZOS)
    # A little noise breaks up the visible steps a slow 8-bit fade makes on a dark background.
    alpha = ImageChops.add(alpha, Image.effect_noise((width, height), 2).point(lambda v: min(max(v, 124), 132)),
                           offset=-128)
    alpha = Image.composite(alpha, Image.new("L", (width, height), 0), mask)
    layer = Image.new("RGBA", (width, height), (*color, 0))
    layer.putalpha(alpha)
    if outline is not None:
        edge = Image.new("RGBA", (width * scale, height * scale), (0, 0, 0, 0))
        ImageDraw.Draw(edge).rounded_rectangle((0, 0, width * scale - 1, height * scale - 1),
                                               radius=radius * scale, outline=outline, width=2 * scale)
        layer.alpha_composite(edge.resize((width, height), Image.Resampling.LANCZOS))
    base = image.crop(box).convert("RGBA")
    base.alpha_composite(layer)
    image.paste(base.convert(image.mode), (left, top))


def draw_tinted_box(image, box, color, radius=8, fill_opacity=40, edge_opacity=110, direction="horizontal"):
    """Win/loss tint: a gradient that is strongest at the start edge, with a matching outline."""
    draw_gradient_box(image, box, color, round(fill_opacity * 1.8), round(fill_opacity * 0.35), radius=radius,
                      direction=direction, outline=(*color, edge_opacity))


def draw_result_glow(image, box, color, radius=9, opacity=70, fade_at=0.45):
    """Soft result-coloured glow along the left of a row that fades out before the stats."""
    draw_gradient_box(image, box, color, opacity, 0, radius=radius, fade_at=fade_at)


def draw_result_chip(image, box, color, text, chip_font, fill_opacity=40, gradient=True):
    """Tinted chip with centred text in the chip colour, e.g. 'WIN 13-7'. Raise the fill over busy map art.

    ``gradient=False`` gives a flat tint instead of the fading one.
    """
    if gradient:
        draw_tinted_box(image, box, color, radius=7, fill_opacity=fill_opacity)
    else:
        draw_soft_box(image, box, color, opacity=fill_opacity, radius=7, outline=(*color, 110))
    ImageDraw.Draw(image).text(((box[0] + box[2]) / 2, (box[1] + box[3]) / 2), text, font=chip_font,
                               fill=color, anchor="mm")


def chip_width(text, chip_font, padding=14):
    return int(chip_font.getlength(text)) + padding * 2


# ---------- Shared pieces for the card designs: palette, map-art header, round bar, pills, tags, glow ----------

BACKGROUND = (17, 17, 22)
PANEL = (28, 27, 32)
PANEL_EDGE = (42, 40, 46)
TEXT = (247, 246, 248)
BODY_TEXT = (220, 219, 225)
MUTED = (160, 157, 168)
# #8e8b97: 5.1:1 on PANEL and 6.2:1 on BACKGROUND, the 4.5:1 floor for text. The website uses the same --dim.
DIM = (142, 139, 151)
CORAL = (240, 99, 106)
GREEN = (102, 207, 147)
RED = (240, 99, 106)
BLUE = (164, 194, 245)
GOLD = (255, 205, 90)
# Riot Performance Score grades; a plain pass stays white and a perfect 500 is gold, as in game.
PS_GRADE_COLOURS = {"merit": (110, 214, 160), "distinction": (200, 160, 255), "perfect": GOLD}
AMBER = (242, 180, 92)
PURPLE = (196, 120, 240)
LOSS_TEXT = (244, 151, 158)


def fit_text(draw, text, text_font, width):
    """``text`` cut with an ellipsis so it fits in ``width`` pixels."""
    text = str(text)
    if draw.textlength(text, font=text_font) <= width:
        return text
    while text and draw.textlength(text + "…", font=text_font) > width:
        text = text[:-1]
    return text.rstrip() + "…"


def paste_contained(image, icon, box):
    """Paste ``icon`` scaled to fit and centred in ``box``; does nothing without an icon."""
    if icon is None:
        return
    left, top, right, bottom = box
    fitted = ImageOps.contain(icon.convert("RGBA"), (right - left, bottom - top), method=Image.Resampling.LANCZOS)
    image.paste(fitted, (left + (right - left - fitted.width) // 2, top + (bottom - top - fitted.height) // 2), fitted)


def draw_map_hero(image, path, box):
    """Cover-crop map art into ``box``, darkest on the left (where the title sits) and fading into the card below.

    Returns False when there is no readable art, leaving the box as it was.
    """
    if not path or not Path(path).exists():
        return False
    left, top, right, bottom = box
    width, height = right - left, bottom - top
    try:
        with Image.open(path) as source:
            art = ImageOps.fit(source.convert("RGB"), (width, height), method=Image.Resampling.LANCZOS)
    except (OSError, ValueError):
        return False
    shade = Image.new("RGB", (width, height), (10, 10, 14))
    across = Image.linear_gradient("L").rotate(90).resize((width, height))  # 255 on the left, 0 on the right
    art = Image.composite(shade, art, across.point(lambda value: round(140 + value * 95 / 255)))
    down = Image.linear_gradient("L").resize((width, height))  # 0 at the top, 255 at the bottom
    art = Image.composite(Image.new("RGB", (width, height), BACKGROUND), art,
                          down.point(lambda value: max(0, value - 140) * 255 // 115))
    image.paste(art, (left, top))
    return True


def draw_pill(image, x, y, text, color, pill_font, height=30, padding=12, align="left", fill_opacity=34,
              text_color=None):
    """Outlined pill tinted in ``color`` with text in ``color`` (or ``text_color``); returns (left, right)."""
    width = int(pill_font.getlength(text)) + padding * 2
    left = x - width if align == "right" else x - width // 2 if align == "center" else x
    draw_soft_box(image, (left, y, left + width, y + height), color, opacity=fill_opacity, radius=7,
                  outline=(*color, 140))
    ImageDraw.Draw(image).text((left + width / 2, y + height / 2), text, font=pill_font, fill=text_color or color,
                               anchor="mm")
    return left, left + width


def tag_width(text, tag_font):
    return int(tag_font.getlength(text)) + 16


def draw_tag(image, x, y, text, tag_font, height=28):
    """Match feed tag chip in that tag's colours; returns the x where the next chip can start."""
    fill, colour, *opacity = PLAY_TAG_STYLES.get(text.split(" x", 1)[0], ((68, 68, 78), (235, 235, 240)))
    width = tag_width(text, tag_font)
    draw_soft_box(image, (x, y, x + width, y + height), fill, opacity=opacity[0] if opacity else 100, radius=5,
                  outline=(*colour, 110) if not opacity else None)
    bbox = tag_font.getbbox(text, anchor="mm")
    ImageDraw.Draw(image).text((x + width / 2, y + height / 2 - (bbox[1] + bbox[3]) / 2), text, font=tag_font,
                               fill=colour, anchor="mm")
    return x + width + 6


def draw_glow(image, center, size, color, strength=0.3):
    """Soft radial light in ``color`` centred on ``center``; ``size`` is the (width, height) of the glow."""
    cx, cy = center
    width, height = size
    glow = Image.radial_gradient("L").resize((width, height))  # 0 in the middle, 255 at the edge
    alpha = glow.point(lambda value: round(max(0, 255 - value * 1.4) * strength))
    layer = Image.new("RGBA", (width, height), (*color, 0))
    layer.putalpha(alpha)
    left, top = cx - width // 2, cy - height // 2
    crop_box = (max(left, 0), max(top, 0), min(left + width, image.width), min(top + height, image.height))
    if crop_box[0] >= crop_box[2] or crop_box[1] >= crop_box[3]:
        return
    layer = layer.crop((crop_box[0] - left, crop_box[1] - top, crop_box[2] - left, crop_box[3] - top))
    base = image.crop(crop_box).convert("RGBA")
    base.alpha_composite(layer)
    image.paste(base.convert(image.mode), crop_box[:2])


def draw_bar(draw, box, fraction, color, track=(46, 44, 51)):
    """Rounded progress bar filled to ``fraction`` (0-1)."""
    left, top, right, bottom = box
    radius = (bottom - top) // 2
    draw.rounded_rectangle(box, radius=radius, fill=track)
    filled = round((right - left) * max(0.0, min(fraction, 1.0)))
    if filled:
        draw.rounded_rectangle((left, top, left + max(filled, bottom - top), bottom), radius=radius, fill=color)


ROUND_BAR_HEIGHT = 52
ROUND_BAR_WIN, ROUND_BAR_LOSS = (79, 181, 127), (184, 74, 87)


def draw_round_bar(image, top, results, left, right):
    """Slim round-by-round bar: one segment per round, split at halftime with each half's score above it.

    Overtime rounds go in the second half. Round numbers show only at the ends of each half.
    """
    draw = ImageDraw.Draw(image)
    halves = [(1, results[:12]), (13, results[12:])]
    halves = [(first, rounds) for first, rounds in halves if rounds]
    gap_between, gap = 16, 2
    total = right - left - gap_between * (len(halves) - 1)
    count = len(results)
    label_font, score_font, number_font = match_font(12, True), match_font(13, True), match_font(11)
    x = left
    for first, rounds in halves:
        width = total * len(rounds) / count
        label = "1ST HALF" if first == 1 else "2ND HALF"
        baseline = top + 11
        draw.text((x, baseline), label, font=label_font, fill=MUTED, anchor="ls")
        won, lost = sum(rounds), len(rounds) - sum(rounds)
        lost_text = str(lost)
        draw.text((x + width, baseline), lost_text, font=score_font, fill=LOSS_TEXT, anchor="rs")
        offset = draw.textlength(lost_text, font=score_font)
        draw.text((x + width - offset, baseline), " – ", font=score_font, fill=DIM, anchor="rs")
        offset += draw.textlength(" – ", font=score_font)
        draw.text((x + width - offset, baseline), str(won), font=score_font, fill=GREEN, anchor="rs")
        cell = (width - gap * (len(rounds) - 1)) / len(rounds)
        for position, won_round in enumerate(rounds):
            cell_left = x + position * (cell + gap)
            draw.rounded_rectangle((round(cell_left), top + 20, round(cell_left + cell), top + 30), radius=2,
                                   fill=ROUND_BAR_WIN if won_round else ROUND_BAR_LOSS)
        draw.text((x, top + 36), str(first), font=number_font, fill=DIM, anchor="lt")
        draw.text((x + width, top + 36), str(first + len(rounds) - 1), font=number_font, fill=DIM, anchor="rt")
        x += width + gap_between
    return draw


def draw_dashed_box(draw, box, colour, radius=12, dash=9, gap=6, width=2):
    """Rounded box drawn with a dashed outline (straight edges dashed, corners solid)."""
    left, top, right, bottom = box
    for x0, y0, x1, y1 in ((left + radius, top, right - radius, top), (left + radius, bottom, right - radius, bottom),
                           (left, top + radius, left, bottom - radius), (right, top + radius, right, bottom - radius)):
        length = max(abs(x1 - x0), abs(y1 - y0))
        position = 0
        while position < length:
            end = min(position + dash, length)
            if x0 == x1:
                draw.line((x0, y0 + position, x1, y0 + end), fill=colour, width=width)
            else:
                draw.line((x0 + position, y0, x0 + end, y1), fill=colour, width=width)
            position = end + gap
    diameter = radius * 2
    for corner, start in (((left, top), 180), ((right - diameter, top), 270), ((right - diameter, bottom - diameter), 0),
                          ((left, bottom - diameter), 90)):
        draw.arc((corner[0], corner[1], corner[0] + diameter, corner[1] + diameter), start, start + 90, fill=colour,
                 width=width)
