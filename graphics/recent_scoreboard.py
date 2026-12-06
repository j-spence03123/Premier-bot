"""Render the /recent match scoreboard, and the team tables shared with the Premier results card."""

from PIL import Image, ImageDraw

from utils.formatting import parse_time, uk_time
from utils.performance_score import performance_scores, score_tier
from utils.recent_scoreboard import build_scoreboard

from .assets import (
    BACKGROUND,
    BLUE,
    CORAL,
    DIM,
    GOLD,
    GREEN,
    MUTED,
    RED,
    TEXT,
    draw_map_hero,
    encode_png,
    fit_text,
    match_font,
    paste_contained,
)
from .round_strip import LABELLED_STRIP_HEIGHT, draw_end_legend, draw_round_strip, round_ends, round_results

# Header band colours for each side: (fill, text).
YOUR_TEAM = ((33, 72, 59), (153, 224, 185))
OPPONENTS = ((75, 38, 46), (244, 151, 158))
WIDTH, PAD = 1400, 32
COLUMNS = ("ACS", "K", "D", "A", "+/−", "K/D", "ADR", "HS%", "FB", "FD")
# Lower is better for these, so they never get the lobby-best highlight.
LOWER_IS_BETTER = {"D", "FD"}
CELL = 84
# With the performance score shown, the stat columns narrow to make room for it on their left, headed PRS.
SCORE_CELL, SCORE_WIDTH = 74, 104
TEAM_HEADER, ROW = 46, 58
SCORE_TIER_COLOURS = {"elite": (80, 186, 255), "great": (84, 214, 120), "good": (232, 178, 64),
                      "poor": (150, 147, 158), "bad": (206, 110, 124)}


def column_values(row):
    """Values for each column from a normalized row: k, d, a, acs, adr, hs, fb, fd."""
    return {"ACS": row["acs"], "K": row["k"], "D": row["d"], "A": row["a"], "+/−": row["k"] - row["d"],
            "K/D": row["k"] / max(row["d"], 1), "ADR": row["adr"], "HS%": row["hs"], "FB": row["fb"],
            "FD": row.get("fd")}


def lobby_best(rows):
    best = {}
    for column in COLUMNS:
        if column in LOWER_IS_BETTER:
            continue
        values = [column_values(row)[column] for row in rows if column_values(row)[column] is not None]
        if values:
            best[column] = max(values)
    return best


def table_height(teams):
    return sum(TEAM_HEADER + len(rows) * ROW + 22 for _, _, _, rows in teams)


def draw_score_emblem(image, centre, size, colour):
    """A small crowned chevron in ``colour``, drawn large and scaled down for smooth edges."""
    scale = 4
    big = size * scale
    emblem = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    draw = ImageDraw.Draw(emblem)
    w = big
    # Crown: three points over a band.
    draw.polygon([(0.14 * w, 0.46 * w), (0.14 * w, 0.12 * w), (0.32 * w, 0.30 * w), (0.5 * w, 0.06 * w),
                  (0.68 * w, 0.30 * w), (0.86 * w, 0.12 * w), (0.86 * w, 0.46 * w)], fill=colour)
    # Chevron underneath.
    draw.polygon([(0.08 * w, 0.56 * w), (0.5 * w, 0.80 * w), (0.92 * w, 0.56 * w), (0.92 * w, 0.72 * w),
                  (0.5 * w, 0.98 * w), (0.08 * w, 0.72 * w)], fill=colour)
    emblem = emblem.resize((size, size), Image.LANCZOS)
    image.paste(emblem, (round(centre[0] - size / 2), round(centre[1] - size / 2)), emblem)


def draw_team_tables(image, y, teams):
    """``teams`` is a list of (title, rounds won, ours, rows); each row is normalized and may set ``me``.

    Rows carry name, tag, agent_icon, rank_icon and the stat values. Lobby-best values are drawn in gold.
    """
    best = lobby_best([row for *_, rows in teams for row in rows])
    # Rows that carry a "rating" add the performance score column, headed PRS, just before the stats.
    show_scores = any("rating" in row for *_, rows in teams for row in rows)
    cell = SCORE_CELL if show_scores else CELL
    stats_left = WIDTH - PAD - 10 - cell * len(COLUMNS)
    first_centre = stats_left + cell // 2
    score_left = stats_left - SCORE_WIDTH + 8
    draw = ImageDraw.Draw(image)
    for title, score, ours, rows in teams:
        fill, text = YOUR_TEAM if ours else OPPONENTS
        draw.rounded_rectangle((PAD, y, WIDTH - PAD, y + TEAM_HEADER), radius=8, fill=fill)
        draw.rectangle((PAD, y + TEAM_HEADER - 8, WIDTH - PAD, y + TEAM_HEADER), fill=fill)
        title_font = match_font(15, True)
        title = fit_text(draw, title.upper(), title_font, 320)
        draw.text((PAD + 108, y + TEAM_HEADER / 2), title, font=title_font, fill=text, anchor="lm")
        if score is not None:
            draw.text((PAD + 108 + draw.textlength(title, font=title_font) + 14, y + TEAM_HEADER / 2 + 1), str(score),
                      font=match_font(22, True), fill=text, anchor="lm")
        for index, column in enumerate(COLUMNS):
            draw.text((first_centre + index * cell, y + TEAM_HEADER / 2), column, font=match_font(13, True),
                      fill=(196, 193, 202), anchor="mm")
        if show_scores:
            draw.text((score_left + 38, y + TEAM_HEADER / 2), "PRS", font=match_font(13, True),
                      fill=(196, 193, 202), anchor="mm")
        y += TEAM_HEADER
        for index, row in enumerate(rows):
            draw.rectangle((PAD, y, WIDTH - PAD, y + ROW - 2), fill=(28, 27, 32) if index % 2 == 0 else (33, 32, 38))
            if row.get("me"):
                draw.rectangle((PAD, y, WIDTH - PAD, y + ROW - 2), fill=(36, 40, 54))
                draw.rectangle((PAD, y, PAD + 4, y + ROW - 2), fill=BLUE)
            paste_contained(image, row.get("agent_icon"), (PAD + 14, y + 7, PAD + 56, y + 49))
            paste_contained(image, row.get("rank_icon"), (PAD + 64, y + 12, PAD + 96, y + 44))
            draw = ImageDraw.Draw(image)
            name_font = match_font(19, True)
            name = fit_text(draw, row.get("name") or "Unknown", name_font, 200 if show_scores else 260)
            draw.text((PAD + 108, y + ROW / 2 - 1), name, font=name_font, fill=BLUE if row.get("me") else TEXT,
                      anchor="lm")
            if row.get("tag"):
                draw.text((PAD + 108 + draw.textlength(name, font=name_font) + 6, y + ROW / 2), f"#{row['tag']}",
                          font=match_font(14), fill=MUTED, anchor="lm")
            values = column_values(row)
            for position, column in enumerate(COLUMNS):
                value = values[column]
                if value is None:
                    text, colour = "—", DIM
                elif column == "+/−":
                    text, colour = f"{value:+d}", GREEN if value > 0 else RED if value < 0 else TEXT
                else:
                    text = f"{value:.2f}" if column == "K/D" else f"{value}%" if column == "HS%" else str(value)
                    colour = TEXT
                if column in best and value == best[column]:
                    colour = GOLD
                draw.text((first_centre + position * cell, y + ROW / 2), text, font=match_font(19, True), fill=colour,
                          anchor="mm")
            if show_scores:
                draw_score_cell(image, score_left, y + ROW / 2, row.get("rating"))
                draw = ImageDraw.Draw(image)
            y += ROW
        y += 22
    return y


def draw_score_cell(image, left, middle, score):
    """The tier-coloured emblem and the score, or a dash when there is no score."""
    draw = ImageDraw.Draw(image)
    if score is None:
        draw.text((left + 46, middle), "—", font=match_font(19, True), fill=DIM, anchor="mm")
        return
    draw_score_emblem(image, (left + 13, middle), 26, SCORE_TIER_COLOURS[score_tier(score)])
    ImageDraw.Draw(image).text((left + 34, middle), str(score), font=match_font(20, True), fill=TEXT, anchor="lm")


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
        group = sorted((r for r in rows if r["player"].get("team_id") == team_id), key=lambda r: r["score"], reverse=True)
        if not group:
            continue
        normalized = []
        for row in group:
            player = row["player"]
            normalized.append({**row, "name": str(player.get("name") or "Unknown"), "tag": player.get("tag") or "",
                               "agent_icon": agent_icons.get(player.get("puuid")),
                               "rank_icon": rank_icons.get(str((player.get("tier") or {}).get("id"))),
                               "me": player.get("puuid") == target.get("puuid"),
                               "rating": ratings.get(player.get("puuid"))})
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
    legend = " = best in lobby"
    draw.text((WIDTH - PAD, y + 34), legend, font=legend_font, fill=MUTED, anchor="rm")
    draw.text((WIDTH - PAD - draw.textlength(legend, font=legend_font), y + 34), "Gold", font=legend_font, fill=GOLD,
              anchor="rm")
    rule_left = PAD + draw.textlength(title, font=title_font) + 16
    rule_right = WIDTH - PAD - draw.textlength("Gold" + legend, font=legend_font) - 16
    draw.line((rule_left, y + 35, rule_right, y + 35), fill=(64, 61, 70))
    draw_team_tables(image, y + 66, groups)
    return encode_png(image)
