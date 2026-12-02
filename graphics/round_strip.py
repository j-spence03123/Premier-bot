"""Numbered strip of won and lost rounds, shared by card renderers."""

from PIL import ImageDraw

from utils.rounds import round_ends, round_results

from .assets import GREEN, LOSS_TEXT, MUTED, draw_soft_box, match_font

__all__ = ["round_ends", "round_results"]


ROUND_WIN = ((33, 88, 58), (160, 236, 190))
ROUND_LOSS = ((104, 36, 44), (255, 168, 174))
ROUND_STRIP_HEIGHT = 58
# Extra height when the strip has half labels above it and round-end icons in the cells.
LABELLED_STRIP_HEIGHT = 96


def _draw_end(draw, kind, cx, cy, colour, size=6):
    if kind == "e":
        draw.line((cx - size, cy - size, cx + size, cy + size), fill=colour, width=2)
        draw.line((cx - size, cy + size, cx + size, cy - size), fill=colour, width=2)
    elif kind == "s":
        inner = size * 0.35
        draw.polygon([(cx, cy - size), (cx + inner, cy - inner), (cx + size, cy), (cx + inner, cy + inner), (cx, cy + size),
                      (cx - inner, cy + inner), (cx - size, cy), (cx - inner, cy - inner)], fill=colour)
    elif kind == "d":
        draw.polygon([(cx, cy - size), (cx + size, cy - size + 3), (cx + size - 1, cy + 1), (cx, cy + size),
                      (cx - size + 1, cy + 1), (cx - size, cy - size + 3)], fill=colour)
    elif kind == "t":
        draw.ellipse((cx - size, cy - size, cx + size, cy + size), outline=colour, width=2)
        draw.line((cx, cy - size + 3, cx, cy, cx + 3, cy + 2), fill=colour, width=2)


def draw_round_strip(image, center_y, results, width, side_pad, won_style=ROUND_WIN, lost_style=ROUND_LOSS,
                     *, ends=None, half_labels=False):
    """One numbered block per round across the card, green for won and red for lost, split at halftime.

    With ``half_labels`` each half gets "1ST HALF · 7–5" above it; with ``ends`` each block also shows how
    the round ended.
    """
    breaks = [index for index in (12, 24) if index < len(results)]
    divider, gap, count = 18, 4, len(results)
    cell = min(56, (width - 2 * side_pad - divider * len(breaks) - gap * (count - 1)) / count)
    x = (width - (cell * count + gap * (count - 1) + divider * len(breaks))) / 2
    half = 20 if ends else 15
    number_font, label_font = match_font(11 if ends else 13, True), match_font(12, True)
    draw = ImageDraw.Draw(image)
    starts = [0] + [index for index in (12,) if index < count]
    for index, won_round in enumerate(results):
        if index in breaks:
            line_x = x - gap / 2 + divider / 2
            draw.line((line_x, center_y - half - 4, line_x, center_y + half + 4), fill=(240, 99, 106), width=2)
            x += divider
        if half_labels and index in starts:
            stop = 12 if index == 0 else count
            rounds = results[index:stop]
            label = f"{'1ST' if index == 0 else '2ND'} HALF  ·  "
            draw.text((x, center_y - half - 10), label, font=label_font, fill=MUTED, anchor="ls")
            offset = x + draw.textlength(label, font=label_font)
            draw.text((offset, center_y - half - 10), str(sum(rounds)), font=label_font, fill=GREEN, anchor="ls")
            offset += draw.textlength(str(sum(rounds)), font=label_font)
            draw.text((offset, center_y - half - 10), f"–{len(rounds) - sum(rounds)}", font=label_font, fill=LOSS_TEXT,
                      anchor="ls")
        fill, text = won_style if won_round else lost_style
        left, right = round(x), round(x + cell)
        draw_soft_box(image, (left, center_y - half, right, center_y + half), fill, opacity=255, radius=6,
                      outline=(*text, 105))
        draw = ImageDraw.Draw(image)
        if ends:
            draw.text(((left + right) / 2, center_y - 9), str(index + 1), font=number_font, fill=text, anchor="mm")
            _draw_end(draw, ends[index], (left + right) / 2, center_y + 8, text)
        else:
            draw.text(((left + right) / 2, center_y), str(index + 1), font=number_font, fill=text, anchor="mm")
        x += cell + gap


def draw_end_legend(draw, x, y, colour=MUTED):
    """'× Elimination  ✦ Spike detonated ...' key for the round-end icons; returns the right edge."""
    legend_font = match_font(13)
    for kind, label in (("e", "Elimination"), ("s", "Spike detonated"), ("d", "Defused"), ("t", "Time ran out")):
        _draw_end(draw, kind, x + 6, y, colour, 5)
        draw.text((x + 17, y), label, font=legend_font, fill=colour, anchor="lm")
        x += 17 + draw.textlength(label, font=legend_font) + 20
    return x
