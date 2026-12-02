"""Premier results scoreboard, in the same style as /recent."""

from PIL import Image, ImageDraw

from utils.formatting import parse_time, uk_time

from .assets import BACKGROUND, GREEN, MUTED, RED, TEXT, draw_map_hero, draw_pill, encode_png, fit_text, match_font
from .recent_scoreboard import PAD, WIDTH, draw_strip_block, draw_team_tables, table_height
from .round_strip import LABELLED_STRIP_HEIGHT


def _rows(rows, icons):
    return [{**row, "fd": row.get("fd"), "agent_icon": icons.get(("a", row.get("agent_id"))),
             "rank_icon": icons.get(("t", row.get("tier")))} for row in rows]


def draw_scoreboard(s, icons, map_path=None):
    """``s`` is a match summary (see utils.statistics.summarise_match), optionally with ``points`` and
    ``round_results``; ``icons`` maps ("a", agent_id) and ("t", tier) to images."""
    teams = [(s["us"], s.get("rw"), True, _rows(s["rows"], icons)),
             (s["them"], s.get("rl"), False, _rows(s["enemy_rows"], icons))]
    results = s.get("round_results") or None
    hero = 214
    strip_h = LABELLED_STRIP_HEIGHT - 18 if results else 0
    height = hero + strip_h + 26 + table_height(teams) + 8
    image = Image.new("RGB", (WIDTH, height), BACKGROUND)
    draw_map_hero(image, map_path, (0, 0, WIDTH, hero))
    draw = ImageDraw.Draw(image)
    started = parse_time(s.get("started"))
    date = uk_time(started).strftime("%a %d %b, %H:%M UK").upper() if started else "TIME UNAVAILABLE"
    draw.text((PAD, 104), f"PREMIER · {s['map'].upper()} · {date}", font=match_font(14, True), fill=(207, 205, 212),
              anchor="ls")
    won, drawn = s["won"], s.get("rw") == s.get("rl")
    colour = MUTED if drawn and not won else GREEN if won else RED
    name_font, score_font = match_font(40, True), match_font(60, True)
    x = PAD
    us = fit_text(draw, s["us"], name_font, 330)
    draw.text((x, 176), us, font=name_font, fill=TEXT, anchor="ls")
    x += draw.textlength(us, font=name_font) + 24
    draw.text((x, 180), str(s["rw"]), font=score_font, fill=colour, anchor="ls")
    x += draw.textlength(str(s["rw"]), font=score_font) + 12
    draw.rounded_rectangle((x, 154, x + 30, 160), radius=3, fill=(111, 108, 120))
    x += 42
    draw.text((x, 180), str(s["rl"]), font=score_font, fill=TEXT, anchor="ls")
    x += draw.textlength(str(s["rl"]), font=score_font) + 24
    label = "DRAW" if drawn and not won else "VICTORY" if won else "DEFEAT"
    if isinstance(s.get("points"), int):
        label += f" · {s['points']:+d} PTS"
    pill_font = match_font(21, True)
    pill_left = WIDTH - PAD - int(pill_font.getlength(label)) - 32
    draw.text((x, 176), fit_text(draw, s["them"], name_font, max(pill_left - x - 24, 60)), font=name_font,
              fill=(207, 205, 212), anchor="ls")
    draw_pill(image, WIDTH - PAD, 140, label, colour, pill_font, height=42, padding=16, align="right")
    y = hero
    if results:
        y = draw_strip_block(image, hero, results, None) - 18
    draw_team_tables(image, y + 22, teams)
    return encode_png(image)
