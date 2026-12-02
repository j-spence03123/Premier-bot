"""Render a player's current rank in the rank-up card style, with their peak and act record."""

import re

from PIL import Image, ImageDraw

from .assets import (
    AMBER,
    BACKGROUND,
    BLUE,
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
from .player_history import rank_summary
from .rank_change import faded

WIDTH, HEIGHT, PAD = 1200, 334, 44
BADGE_CENTRE = WIDTH - PAD - 150
# Glow and RR bar colour for each rank group (Iron, Bronze, ... Radiant), matching the badge art.
RANK_COLOURS = ((150, 152, 160), (190, 132, 90), (205, 212, 222), (236, 192, 74), (86, 200, 212),
                (196, 120, 240), (96, 206, 146), (232, 86, 116), (255, 228, 140))


def rank_colour(tier_id):
    if not isinstance(tier_id, int) or tier_id < 3:
        return BLUE
    return RANK_COLOURS[min((tier_id - 3) // 3, len(RANK_COLOURS) - 1)]


def act_label(short):
    """'e9a3' -> 'Episode 9 Act 3'; anything else is returned upper-cased."""
    match = re.fullmatch(r"e(\d+)a(\d+)", str(short or "").strip().casefold())
    return f"Episode {match[1]} Act {match[2]}" if match else str(short or "").upper()


def short_act(short):
    match = re.fullmatch(r"e(\d+)a(\d+)", str(short or "").strip().casefold())
    return f"E{match[1]} A{match[2]}" if match else str(short or "").upper()


def at_peak(current, peak):
    """True when the player is currently sitting at their peak rank."""
    cur, top = current.get('tier') or {}, peak.get('tier') or {}
    if cur.get('id') is not None and top.get('id') is not None:
        return cur['id'] == top['id'] and cur['id'] > 2  # tiers 0-2 are unrated/unused
    name = cur.get('name')
    return bool(name) and name == top.get('name') and name.casefold() != 'unrated'


def draw_rank_profile(player_name, current, peak, current_icon=None, peak_icon=None, mmr=None):
    """``player_name`` is "Name#TAG"; ``mmr`` is the full v3 MMR response, used for the act record."""
    tier = current.get('tier') or {}
    tier_id = tier.get('id')
    colour = rank_colour(tier_id)
    image = Image.new('RGB', (WIDTH, HEIGHT), BACKGROUND)
    draw_glow(image, (round(WIDTH * 0.84), HEIGHT // 2), (1040, 640), colour, 0.28)
    draw = ImageDraw.Draw(image)

    act = rank_summary(mmr) if mmr else {"act": "", "wins": None, "games": None}
    season = (peak.get('season') or {}).get('short') or act["act"]
    placement = (current.get('leaderboard_placement') or {}).get('rank')
    context = " · ".join(part for part in (player_name, act_label(act["act"]) if act["act"] else "",
                                            f"Leaderboard #{placement}" if placement else "") if part)
    _, pill_right = draw_pill(image, PAD, 34, "RANK", colour, match_font(15, True))
    draw = ImageDraw.Draw(image)
    draw.text((pill_right + 14, 49), fit_text(draw, context, match_font(17), 660 - pill_right), font=match_font(17),
              fill=MUTED, anchor="lm")
    name = player_name.rsplit('#', 1)[0]
    name_font = readable_font(name, 52, True)
    draw.text((PAD, 84), fit_text(draw, name, name_font, 760), font=name_font, fill=TEXT, anchor="lt")

    label = (tier.get('name') or 'Unrated').upper()
    draw.text((PAD, 162), fit_text(draw, label, match_font(36, True), 760), font=match_font(36, True), fill=TEXT,
              anchor="lt")
    rr = current.get('rr')
    if isinstance(rr, int) and not isinstance(rr, bool):
        draw_bar(draw, (PAD, 218, PAD + 300, 228), rr / 100, colour)
        draw.text((PAD + 316, 223), f"{rr} / 100 RR" if rr <= 100 else f"{rr} RR", font=match_font(16), fill=MUTED,
                  anchor="lm")
    else:
        draw.text((PAD, 223), "RR unavailable", font=match_font(16), fill=MUTED, anchor="lm")

    # Peak rank and the act record on one quiet line.
    peak_tier = peak.get('tier') or {}
    peak_name = peak_tier.get('name')
    x = PAD
    if peak_name:
        paste_contained(image, faded(peak_icon, 0.85, 0.9), (x, 252, x + 44, 296))
        draw = ImageDraw.Draw(image)
        heading = "PEAK" + (f" · {short_act(season)}" if season else "")
        draw.text((x + 56, 262), heading, font=match_font(12, True), fill=MUTED, anchor="lm")
        draw.text((x + 56, 284), peak_name, font=match_font(18, True), fill=TEXT, anchor="lm")
        note_x = x + 56 + draw.textlength(peak_name, font=match_font(18, True))
        gap = (peak_tier.get('id') or 0) - (tier_id or 0) if isinstance(tier_id, int) else 0
        if at_peak(current, peak):
            draw.text((note_x, 284), "  ·  at peak", font=match_font(15), fill=GREEN, anchor="lm")
            note_x += draw.textlength("  ·  at peak", font=match_font(15))
        elif gap > 0:
            note = f"  ·  {gap} rank{'s' if gap != 1 else ''} below"
            draw.text((note_x, 284), note, font=match_font(15), fill=AMBER, anchor="lm")
            note_x += draw.textlength(note, font=match_font(15))
        x = round(note_x) + 48
    wins, games = act["wins"], act["games"]
    if isinstance(wins, int) and isinstance(games, int) and 0 <= wins <= games and games:
        losses = games - wins
        draw.text((x, 262), f"THIS ACT · {games} GAMES", font=match_font(12, True), fill=MUTED, anchor="lm")
        record_font = match_font(18, True)
        draw.text((x, 284), f"{wins}W", font=record_font, fill=GREEN, anchor="lm")
        offset = draw.textlength(f"{wins}W ", font=record_font)
        draw.text((x + offset, 284), f"{losses}L", font=record_font, fill=RED, anchor="lm")
        bar_x = x + offset + draw.textlength(f"{losses}L", font=record_font) + 12
        if bar_x + 180 < BADGE_CENTRE - 170:
            draw_bar(draw, (bar_x, 280, bar_x + 120, 288), wins / games, GREEN, track=RED)
            draw.text((bar_x + 132, 284), f"{round(100 * wins / games)}%", font=match_font(15), fill=MUTED,
                      anchor="lm")

    paste_contained(image, current_icon, (BADGE_CENTRE - 100, 34, BADGE_CENTRE + 100, 234))
    change = current.get('last_change')
    if isinstance(change, int) and not isinstance(change, bool):
        pill_colour = GREEN if change > 0 else RED if change < 0 else MUTED
        draw_pill(image, BADGE_CENTRE, 256, f"{change:+d} RR last game", pill_colour, match_font(21, True), height=38,
                  padding=16, align="center")
    return encode_png(image)
