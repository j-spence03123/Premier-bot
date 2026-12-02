"""Pure rank promotion and demotion card renderer."""

from PIL import Image, ImageDraw, ImageEnhance

from .assets import (
    BACKGROUND,
    DIM,
    GREEN,
    MUTED,
    RED,
    TEXT,
    draw_bar,
    draw_glow,
    draw_pill,
    encode_png,
    fit_text,
    match_font,
    paste_contained,
    readable_font,
)

WIDTH, HEIGHT, PAD = 1200, 322, 44
BADGE_CENTRE = WIDTH - PAD - 150


def faded(icon, opacity=0.55, colour=0.6):
    """A dimmed, less saturated copy of ``icon`` for the rank being left behind."""
    if icon is None:
        return None
    icon = icon.convert("RGBA")
    rgb = ImageEnhance.Color(icon.convert("RGB")).enhance(colour)
    alpha = icon.getchannel("A").point(lambda value: round(value * opacity))
    rgb.putalpha(alpha)
    return rgb


def draw_arrow(draw, x, y, colour, length=56):
    draw.line((x, y, x + length, y), fill=colour, width=5)
    draw.line((x + length - 13, y - 11, x + length, y, x + length - 13, y + 11), fill=colour, width=5, joint="curve")


def draw_rank_change_card(player_name, from_name, to_name, direction, old_icon, new_icon,
                          from_rr=None, to_rr=None, rr_change=None, context=None):
    """Rank up or derank: the new rank is the hero, with the old one small and faded beside it.

    ``context`` is "After a 13–8 win on Bind" optionally followed by "  ·  " and a note such as
    "First time in Diamond this act"; the note goes under the RR bar.
    """
    up = direction == "up"
    accent = GREEN if up else RED
    image = Image.new("RGB", (WIDTH, HEIGHT), BACKGROUND)
    draw_glow(image, (round(WIDTH * 0.8), round(HEIGHT * 0.55)), (1040, 660), accent, 0.30 if up else 0.24)
    draw = ImageDraw.Draw(image)
    match_text, _, note = (context or "").partition("  ·  ")

    _, pill_right = draw_pill(image, PAD, 34, "RANK UP" if up else "DERANK", accent, match_font(15, True))
    draw = ImageDraw.Draw(image)
    if match_text:
        draw.text((pill_right + 14, 49), fit_text(draw, match_text, match_font(17), 640 - pill_right),
                  font=match_font(17), fill=MUTED, anchor="lm")
    name_font = readable_font(player_name, 52, True)
    draw.text((PAD, 84), fit_text(draw, player_name, name_font, 700), font=name_font, fill=TEXT, anchor="lt")

    # Old rank, arrow, new rank with its RR bar.
    paste_contained(image, faded(old_icon), (PAD, 158, PAD + 72, 230))
    draw = ImageDraw.Draw(image)
    draw.text((PAD + 36, 246), fit_text(draw, from_name.upper(), match_font(15, True), 150), font=match_font(15, True),
              fill=DIM, anchor="mm")
    arrow_x = PAD + 72 + 32
    draw_arrow(draw, arrow_x, 194, accent)
    rank_x = arrow_x + 56 + 30
    draw.text((rank_x, 150), fit_text(draw, to_name.upper(), match_font(40, True), 560), font=match_font(40, True),
              fill=TEXT, anchor="lt")
    if isinstance(to_rr, int):
        draw_bar(draw, (rank_x, 210, rank_x + 260, 220), to_rr / 100, accent)
        draw.text((rank_x + 276, 215), f"{to_rr} / 100 RR", font=match_font(16), fill=MUTED, anchor="lm")
    else:
        draw.text((rank_x, 215), "RR unavailable", font=match_font(16), fill=MUTED, anchor="lm")
    if note:
        draw.text((rank_x, 246), fit_text(draw, note, match_font(15), 560), font=match_font(15), fill=MUTED,
                  anchor="lm")

    # The new badge, large and glowing, with the last game's RR under it.
    paste_contained(image, new_icon, (BADGE_CENTRE - 100, 30, BADGE_CENTRE + 100, 230))
    change_text = f"{rr_change:+d} RR last game" if isinstance(rr_change, int) else "RR unavailable"
    draw_pill(image, BADGE_CENTRE, 246, change_text, accent if isinstance(rr_change, int) else MUTED,
              match_font(21, True), height=38, padding=16, align="center")
    return encode_png(image)
