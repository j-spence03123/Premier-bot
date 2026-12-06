"""Render the /recent match scoreboard, and the team tables shared with the Premier results card."""

import math

from PIL import Image, ImageDraw

from utils.formatting import parse_time, uk_time
from utils.performance_score import performance_scores, riot_performance, score_tier
from utils.recent_scoreboard import build_scoreboard

from .assets import (
    BACKGROUND,
    BLUE,
    CORAL,
    DIM,
    GOLD,
    GREEN,
    MUTED,
    PS_GRADE_COLOURS,
    RED,
    TEXT,
    draw_map_hero,
    encode_png,
    fit_text,
    match_font,
    paste_contained,
    readable_font,
)
from .round_strip import LABELLED_STRIP_HEIGHT, draw_end_legend, draw_round_strip, round_ends, round_results

# Header band colours for each side: (fill, text).
YOUR_TEAM = ((33, 72, 59), (153, 224, 185))
OPPONENTS = ((75, 38, 46), (244, 151, 158))
WIDTH, PAD = 1400, 32
# Stat columns, in groups separated by a gap and a faint divider: combat, accuracy, opening duels.
# Each is (header, width); the ratings group (PRS, PS) goes in front when the rows carry it.
STAT_GROUPS = ((("ACS", 84), ("K / D / A", 136), ("K/D", 84)), (("ADR", 84), ("HS%", 84)), (("FB / FD", 104),))
PRS_WIDTH, PS_WIDTH, GROUP_GAP = 112, 78, 26
# The lobby-best value in these columns sits on a soft gold chip.
HIGHLIGHTED = ("ACS", "K/D", "ADR", "HS%")
BEST_FILL, BEST_EDGE = (66, 56, 28), (122, 100, 44)
TEAM_HEADER, ROW = 50, 62
HEADER_TEXT = (206, 203, 212)
# Tracker-style score badge: a ring of five bars around a crown. The tier sets the colour and which bars light up.
SCORE_TIER_COLOURS = {"elite": (0, 184, 248), "great": (32, 224, 96), "good": (232, 176, 40),
                      "poor": (160, 192, 200), "bad": (196, 132, 140)}
SCORE_TIER_BARS = {"elite": {"top", "left", "right", "bottom left", "bottom right"},
                   "great": {"left", "right", "bottom left", "bottom right"},
                   "good": {"top", "bottom left", "bottom right"},
                   "poor": {"bottom left", "bottom right"},
                   "bad": {"top"}}
UNLIT_BAR = (72, 80, 88)


def column_values(row):
    """Values for each column from a normalized row: k, d, a, acs, adr, hs, fb, fd."""
    return {"ACS": row["acs"], "K/D": row["k"] / max(row["d"], 1), "ADR": row["adr"], "HS%": row["hs"]}


def lobby_best(rows):
    best = {}
    for column in HIGHLIGHTED:
        values = [column_values(row)[column] for row in rows if column_values(row)[column] is not None]
        if values and max(values) != min(values):  # a stat the whole lobby ties on has no best
            best[column] = max(values)
    return best


def table_height(teams):
    return sum(TEAM_HEADER + len(rows) * ROW + 22 for _, _, _, rows in teams)



def draw_score_emblem(image, centre, size, tier):
    """The score badge for ``tier``, drawn large and scaled down for smooth edges.

    A flat-topped pentagon of five separate bars (top, left, right, bottom left, bottom right) around a white crown.
    """
    scale = 4
    big = size * scale
    emblem = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    draw = ImageDraw.Draw(emblem)
    middle, outer, inner = big / 2, big * 0.5, big * 0.34

    def corner(index, radius):
        # Corners clockwise from the bottom point, so the edge between corners 2 and 3 is the flat top.
        angle = math.radians(90 + 72 * index)
        return middle + radius * math.cos(angle), middle + radius * math.sin(angle) * 1.02

    def along(a, b, t):
        return a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t

    lit, colour = SCORE_TIER_BARS[tier], SCORE_TIER_COLOURS[tier]
    for name, (start, stop) in {"bottom left": (0, 1), "left": (1, 2), "top": (2, 3), "right": (3, 4),
                                "bottom right": (4, 0)}.items():
        outer_a, outer_b = corner(start, outer), corner(stop, outer)
        inner_a, inner_b = corner(start, inner), corner(stop, inner)
        gap = 0.1
        draw.polygon([along(outer_a, outer_b, gap), along(outer_a, outer_b, 1 - gap),
                      along(inner_a, inner_b, 1 - gap * 1.3), along(inner_a, inner_b, gap * 1.3)],
                     fill=colour if name in lit else UNLIT_BAR)
    draw.polygon([corner(i, inner * 0.9) for i in range(5)], fill=(16, 20, 26))
    # Crown: three points over a band, in white.
    w, top = big * 0.30, middle - big * 0.10
    left = middle - w / 2
    draw.polygon([(left, top + w * 0.62), (left, top), (left + w * 0.27, top + w * 0.3), (middle, top - w * 0.12),
                  (left + w * 0.73, top + w * 0.3), (left + w, top), (left + w, top + w * 0.62)], fill=(240, 240, 244))
    emblem = emblem.resize((size, size), Image.LANCZOS)
    image.paste(emblem, (round(centre[0] - size / 2), round(centre[1] - size / 2)), emblem)


def _layout(show_scores, show_ps):
    """``(header, centre x, width)`` for every column, right-aligned, and the x of each divider between groups."""
    groups = [tuple(group) for group in STAT_GROUPS]
    ratings = ((("PRS", PRS_WIDTH),) if show_scores else ()) + ((("PS", PS_WIDTH),) if show_ps else ())
    if ratings:
        groups.insert(0, ratings)
    total = sum(width for group in groups for _, width in group) + GROUP_GAP * (len(groups) - 1)
    x, columns, dividers = WIDTH - PAD - 8 - total, [], []
    for index, group in enumerate(groups):
        if index:
            dividers.append(x + GROUP_GAP / 2)
            x += GROUP_GAP
        for header, width in group:
            columns.append((header, x + width / 2, width))
            x += width
    return columns, dividers


def _draw_split(draw, centre, middle, values, font, separator=" / "):
    """Values joined by a dim separator, centred on ``centre``."""
    pieces = []
    for index, value in enumerate(values):
        if index:
            pieces.append((separator, DIM))
        pieces.append((str(value), TEXT))
    x = centre - sum(draw.textlength(text, font=font) for text, _ in pieces) / 2
    for text, colour in pieces:
        draw.text((x, middle), text, font=font, fill=colour, anchor="lm")
        x += draw.textlength(text, font=font)


def _mvps(teams):
    """``{id(row): "MVP" or "TEAM MVP"}`` by Riot's Performance Score: MVP is the winning side's best player and
    TEAM MVP the other side's, as in game. A draw gives MVP to the best player in the lobby."""
    scored = [(score, rows) for _, score, _, rows in teams if any(row.get("ps") for row in rows)]
    if len(scored) != 2:
        return {}
    tops = [max((row for row in rows if row.get("ps")), key=lambda row: row["ps"][0]) for _, rows in scored]
    (score_a, _), (score_b, _) = scored
    if isinstance(score_a, int) and isinstance(score_b, int) and score_a != score_b:
        winner = 0 if score_a > score_b else 1
    else:
        winner = 0 if tops[0]["ps"][0] >= tops[1]["ps"][0] else 1
    return {id(tops[winner]): "MVP", id(tops[1 - winner]): "TEAM MVP"}


def draw_team_tables(image, y, teams):
    """``teams`` is a list of (title, rounds won, ours, rows); each row is normalized and may set ``me``.

    Rows carry name, tag, agent_icon, rank_icon and the stat values, plus ``rating`` (PRS) and ``ps`` (Riot's
    Performance Score as (score, grade)) when there are any. Lobby-best values sit on a soft gold chip.
    """
    every_row = [row for *_, rows in teams for row in rows]
    best = lobby_best(every_row)
    show_scores = any("rating" in row for row in every_row)
    show_ps = any(row.get("ps") for row in every_row)
    columns, dividers = _layout(show_scores, show_ps)
    first_left = columns[0][1] - columns[0][2] / 2
    mvps = _mvps(teams)
    header_font, value_font = match_font(14, True), match_font(22, True)
    draw = ImageDraw.Draw(image)
    for title, score, ours, rows in teams:
        fill, text = YOUR_TEAM if ours else OPPONENTS
        table_top = y
        draw.rounded_rectangle((PAD, y, WIDTH - PAD, y + TEAM_HEADER), radius=8, fill=fill)
        draw.rectangle((PAD, y + TEAM_HEADER - 8, WIDTH - PAD, y + TEAM_HEADER), fill=fill)
        title_font = match_font(16, True)
        title = fit_text(draw, title.upper(), title_font, 260)
        x = PAD + 108
        draw.text((x, y + TEAM_HEADER / 2), title, font=title_font, fill=text, anchor="lm")
        x += draw.textlength(title, font=title_font) + 14
        if score is not None:
            draw.text((x, y + TEAM_HEADER / 2 + 1), str(score), font=match_font(24, True), fill=text, anchor="lm")
            x += draw.textlength(str(score), font=match_font(24, True)) + 16
        ratings = [row["rating"] for row in rows if isinstance(row.get("rating"), int)]
        if ratings:
            draw.text((x, y + TEAM_HEADER / 2 + 1), f"avg PRS {round(sum(ratings) / len(ratings))}",
                      font=match_font(14), fill=text, anchor="lm")
        for header, centre, _ in columns:
            draw.text((centre, y + TEAM_HEADER / 2), header, font=header_font, fill=HEADER_TEXT, anchor="mm")
        y += TEAM_HEADER
        for index, row in enumerate(rows):
            middle = y + ROW / 2
            draw.rectangle((PAD, y, WIDTH - PAD, y + ROW - 2), fill=(28, 27, 32) if index % 2 == 0 else (33, 32, 38))
            if row.get("me"):
                draw.rectangle((PAD, y, WIDTH - PAD, y + ROW - 2), fill=(36, 40, 54))
                draw.rectangle((PAD, y, PAD + 4, y + ROW - 2), fill=BLUE)
            paste_contained(image, row.get("agent_icon"), (PAD + 14, y + 8, PAD + 60, y + 54))
            if row.get("rank_icon") is not None:
                paste_contained(image, row.get("rank_icon"), (PAD + 66, y + 14, PAD + 100, y + 48))
            draw = ImageDraw.Draw(image)
            if row.get("rank_icon") is None:  # keep the column lined up when the rank isn't known
                draw.ellipse((PAD + 72, middle - 11, PAD + 94, middle + 11), outline=(70, 68, 78), width=2)
            raw_name = row.get("name") or "Unknown"
            name_font = readable_font(raw_name, 21, True)  # falls back to a CJK font for names Roboto can't draw
            name_left = PAD + 112
            room = first_left - name_left - 20
            name = fit_text(draw, raw_name, name_font, room - 150)
            draw.text((name_left, middle - 1), name, font=name_font, fill=BLUE if row.get("me") else TEXT, anchor="lm")
            x = name_left + draw.textlength(name, font=name_font) + 8
            tag_font = match_font(15)
            if row.get("tag") and x + draw.textlength(f"#{row['tag']}", font=tag_font) < name_left + room - 90:
                draw.text((x, middle + 1), f"#{row['tag']}", font=tag_font, fill=MUTED, anchor="lm")
                x += draw.textlength(f"#{row['tag']}", font=tag_font) + 10
            label = mvps.get(id(row))
            if label:
                chip_font = match_font(12, True)
                chip_w = draw.textlength(label, font=chip_font) + 16
                chip_fill = GOLD if label == "MVP" else (178, 175, 186)
                draw.rounded_rectangle((x, middle - 11, x + chip_w, middle + 11), radius=5, fill=chip_fill)
                draw.text((x + chip_w / 2, middle), label, font=chip_font, fill=(24, 22, 28), anchor="mm")
            values = column_values(row)
            for header, centre, _ in columns:
                if header == "PRS":
                    draw_score_cell(image, centre - 44, middle, row.get("rating"))
                    draw = ImageDraw.Draw(image)
                elif header == "PS":
                    ps = row.get("ps")
                    text_value, colour = (str(ps[0]), PS_GRADE_COLOURS.get(ps[1], TEXT)) if ps else ("—", DIM)
                    draw.text((centre, middle), text_value, font=value_font, fill=colour, anchor="mm")
                elif header == "K / D / A":
                    _draw_split(draw, centre, middle, (row["k"], row["d"], row["a"]), value_font, "/")
                elif header == "FB / FD":
                    fd = row.get("fd")
                    _draw_split(draw, centre, middle, (row["fb"], "—" if fd is None else fd), value_font)
                else:
                    value = values[header]
                    shown = f"{value:.2f}" if header == "K/D" else f"{value}%" if header == "HS%" else str(value)
                    if header in best and value == best[header]:
                        chip_w = draw.textlength(shown, font=value_font) + 22
                        draw.rounded_rectangle((centre - chip_w / 2, middle - 17, centre + chip_w / 2, middle + 17),
                                               radius=8, fill=BEST_FILL, outline=BEST_EDGE)
                    draw.text((centre, middle), shown, font=value_font, fill=TEXT, anchor="mm")
            y += ROW
        for divider in dividers:
            draw.line((divider, table_top + 12, divider, y - 10), fill=(58, 55, 64), width=1)
        y += 22
    return y



def draw_score_cell(image, left, middle, score):
    """The tier-coloured emblem and the score, or a dash when there is no score."""
    draw = ImageDraw.Draw(image)
    if score is None:
        draw.text((left + 44, middle), "—", font=match_font(22, True), fill=DIM, anchor="mm")
        return
    draw_score_emblem(image, (left + 15, middle), 32, score_tier(score))
    ImageDraw.Draw(image).text((left + 38, middle), str(score), font=match_font(22, True), fill=TEXT, anchor="lm")


def draw_score(draw, right, baseline, ours, theirs, colour, label, size=68):
    """Big 'ours – theirs' score, right-aligned, with a result label above it."""
    score_font = match_font(size, True)
    draw.text((right, baseline), str(theirs), font=score_font, fill=TEXT, anchor="rs")
    x = right - draw.textlength(str(theirs), font=score_font) - 12
    draw.rounded_rectangle((x - 32, baseline - size * 0.44, x, baseline - size * 0.44 + 7), radius=3, fill=DIM)
    x -= 44
    draw.text((x, baseline), str(ours), font=score_font, fill=colour, anchor="rs")
    draw.text((right, baseline - size - 12), label, font=match_font(15, True), fill=colour, anchor="rs")


def draw_strip_block(image, top, results, ends):
    """Labelled round strip and, when round ends are known, their key; returns the y below it."""
    draw_round_strip(image, top + 42, results, WIDTH, PAD, YOUR_TEAM, OPPONENTS, ends=ends, half_labels=True)
    if ends:
        draw_end_legend(ImageDraw.Draw(image), PAD, top + 82)
    return top + LABELLED_STRIP_HEIGHT


def render_recent_scoreboard(detail, target, period, map_path, agent_icons, rank_icons):
    rows = build_scoreboard(detail, period)
    ratings = performance_scores(detail, period)
    side = target.get("team_id")
    teams = detail.get("teams") or []
    team = next((t for t in teams if t.get("team_id") == side), {})
    ordered = [side] + [t.get("team_id") for t in teams if t.get("team_id") != side]
    ordered += [r["player"].get("team_id") for r in rows if r["player"].get("team_id") not in ordered]
    ordered = list(dict.fromkeys(ordered))
    score = team.get("rounds") or {}
    rounds_by_team = {t.get("team_id"): (t.get("rounds") or {}).get("won") for t in teams}
    groups = []
    for team_id in ordered:
        # Riot's Performance Score orders the in-game scoreboard; halves, which have none, go by combat score.
        def order(r):
            ps = riot_performance(r["player"]) if period == "full" else None
            return (ps[0] if ps else -1, r["score"])
        group = sorted((r for r in rows if r["player"].get("team_id") == team_id), key=order, reverse=True)
        if not group:
            continue
        normalized = []
        for row in group:
            player = row["player"]
            normalized.append({**row, "name": str(player.get("name") or "Unknown"), "tag": player.get("tag") or "",
                               "agent_icon": agent_icons.get(player.get("puuid")),
                               "rank_icon": rank_icons.get(str((player.get("tier") or {}).get("id"))),
                               "me": player.get("puuid") == target.get("puuid"),
                               "rating": ratings.get(player.get("puuid")),
                               # Riot only scores the whole match, so the halves go without.
                               "ps": riot_performance(player) if period == "full" else None})
        ours = team_id == side
        groups.append(("Your team" if ours else "Opponents", rounds_by_team.get(team_id), ours, normalized))
    results = (round_results(detail, side, score["won"], score["lost"])
               if type(score.get("won")) is int and type(score.get("lost")) is int else None)
    ends = round_ends(detail) if results else None
    hero = 214
    strip_h = LABELLED_STRIP_HEIGHT - (0 if ends else 18) if results else 0
    height = hero + strip_h + 70 + table_height(groups) + 8
    image = Image.new("RGB", (WIDTH, height), BACKGROUND)
    draw_map_hero(image, map_path, (0, 0, WIDTH, hero))
    draw = ImageDraw.Draw(image)
    meta = detail.get("metadata") or {}
    map_name = (meta.get("map") or {}).get("name", "Unknown")
    started = parse_time(meta.get("started_at"))
    date = uk_time(started).strftime("%a %d %b, %H:%M UK") if started else "Time unavailable"
    duration = meta.get("game_length_in_ms") or 0
    facts = f"COMPETITIVE · {duration // 60000} MIN · {date.upper()}" if duration else f"COMPETITIVE · {date.upper()}"
    draw.text((PAD, 104), facts, font=match_font(14, True), fill=(207, 205, 212), anchor="ls")
    draw.text((PAD, 182), map_name.upper(), font=match_font(60, True), fill=TEXT, anchor="ls")
    won = team.get("won")
    if won is False and score.get("won") is not None and score.get("won") == score.get("lost"):
        won = None
    colour = GREEN if won else RED if won is False else MUTED
    draw_score(draw, WIDTH - PAD, 182, score.get("won", "?"), score.get("lost", "?"), colour,
               "VICTORY" if won else "DEFEAT" if won is False else "DRAW")
    y = hero
    if results:
        y = draw_strip_block(image, hero, results, ends) - (0 if ends else 18)
        draw = ImageDraw.Draw(image)
    period_title = {"full": "FULL MATCH", "first": "FIRST HALF", "second": "SECOND HALF",
                    "overtime": "OVERTIME"}[period]
    title = f"SCOREBOARD  ·  {period_title}"
    title_font = match_font(20, True)
    draw.text((PAD, y + 34), title, font=title_font, fill=CORAL, anchor="lm")
    legend_font = match_font(13)
    # Key: what PRS and PS are, the PS grade colours, and the best-in-lobby chip.
    legend = []
    if any("rating" in row for *_, rows in groups for row in rows):
        legend += [("PRS", HEADER_TEXT), (" tracker-style", MUTED), ("   ", MUTED)]
    if any(row.get("ps") for *_, rows in groups for row in rows):
        legend += [("PS", HEADER_TEXT), (" Riot: ", MUTED), ("Merit", PS_GRADE_COLOURS["merit"]), (" · ", MUTED),
                   ("Distinction", PS_GRADE_COLOURS["distinction"]), (" · ", MUTED),
                   ("500", PS_GRADE_COLOURS["perfect"]), ("   ", MUTED)]
    chip_w = 26
    legend_width = sum(draw.textlength(text, font=legend_font) for text, _ in legend) + chip_w + 6 + \
        draw.textlength("best in lobby", font=legend_font)
    x = WIDTH - PAD - legend_width
    for text, colour in legend:
        draw.text((x, y + 34), text, font=legend_font, fill=colour, anchor="lm")
        x += draw.textlength(text, font=legend_font)
    draw.rounded_rectangle((x, y + 26, x + chip_w, y + 42), radius=5, fill=BEST_FILL, outline=BEST_EDGE)
    draw.text((x + chip_w + 6, y + 34), "best in lobby", font=legend_font, fill=MUTED, anchor="lm")
    rule_left = PAD + draw.textlength(title, font=title_font) + 16
    rule_right = WIDTH - PAD - legend_width - 16
    draw.line((rule_left, y + 35, rule_right, y + 35), fill=(64, 61, 70))
    draw_team_tables(image, y + 66, groups)
    return encode_png(image)
