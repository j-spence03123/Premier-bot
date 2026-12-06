"""Render recent player matches in the matchfeed visual style."""

import re

from PIL import Image, ImageDraw

from utils.formatting import parse_time, uk_time

from .assets import (
    BACKGROUND,
    BLUE,
    CORAL,
    DIM,
    GREEN,
    MUTED,
    PANEL,
    PANEL_EDGE,
    RED,
    TEXT,
    draw_bar,
    draw_result_chip,
    draw_result_glow,
    draw_soft_box,
    encode_png,
    fit_text,
    match_font,
    paste_contained,
)


def _date_and_time(value):
    parsed = parse_time(value)
    if not parsed:
        return "DATE UNKNOWN", "Time unavailable"
    parsed = uk_time(parsed)
    return parsed.strftime("%b %d, %Y").upper(), parsed.strftime("%H:%M UK")


def _fit(draw, text, font, width):
    text = str(text)
    if draw.textlength(text, font=font) <= width:
        return text
    while text and draw.textlength(text + "...", font=font) > width:
        text = text[:-1]
    return text.rstrip() + "..."


def rank_summary(mmr):
    """Extract the latest identifiable competitive act without assuming API order."""
    mmr = mmr if isinstance(mmr, dict) else {}
    current = mmr.get("current") or {}
    seasonal = mmr.get("seasonal") or []
    def season_key(item):
        short = str((item.get("season") or {}).get("short") or "")
        numbers = re.findall(r"\d+", short)
        return tuple(int(number) for number in numbers) if numbers else ()
    acts = [item for item in seasonal if isinstance(item, dict) and season_key(item)]
    act = max(acts, key=season_key) if acts else {}
    # "games" counts placement games but "wins" does not, so prefer the win count that includes them.
    wins = act.get("wins_with_placements")
    if not isinstance(wins, int) or isinstance(wins, bool):
        wins = act.get("wins")
    games = act.get("games")
    return {"rank": (current.get("tier") or {}).get("name") or ("Unrated" if mmr else "Unavailable"),
            "tier_id": (current.get("tier") or {}).get("id"), "rr": current.get("rr"),
            "act": str((act.get("season") or {}).get("short") or "").upper(),
            "wins": wins, "games": games}


TIER_GROUPS = ("Iron", "Bronze", "Silver", "Gold", "Platinum", "Diamond", "Ascendant", "Immortal")
LEFT, RIGHT = 24, 1176
SCORE_CENTRE = 444


def tier_name(tier_id):
    """'Diamond 1' for tier 18; Radiant for 27 and above; None for unrated or unknown."""
    if not isinstance(tier_id, int) or tier_id < 3:
        return None
    if tier_id >= 27:
        return "Radiant"
    return f"{TIER_GROUPS[(tier_id - 3) // 3]} {(tier_id - 3) % 3 + 1}"


def _triangle(draw, x, y, colour, up=True, size=7):
    points = ((x, y + size), (x + size, y - size + 1), (x + 2 * size, y + size)) if up else (
        (x, y - size + 1), (x + size, y + size), (x + 2 * size, y - size + 1))
    draw.polygon(points, fill=colour)


def _rank_chip(image, x, y, text, up):
    """'▲ DIAMOND 1' chip, green for a rank up and red for a derank; returns its right edge."""
    colour = GREEN if up else RED
    chip_font = match_font(12, True)
    width = int(chip_font.getlength(text)) + 40
    draw_soft_box(image, (x, y, x + width, y + 24), colour, opacity=30, radius=5, outline=(*colour, 130))
    draw = ImageDraw.Draw(image)
    _triangle(draw, x + 9, y + 12, colour, up, 5)
    draw.text((x + 26, y + 12), text, font=chip_font, fill=colour, anchor="lm")
    return x + width


def _columns(show_rr):
    headings = (["RR"] if show_rr else []) + ["K/D/A", "K/D", "ACS", "ADR", "HS%"]
    left = SCORE_CENTRE + 60
    cell = (RIGHT - 12 - left) / len(headings)
    return [(heading, round(left + cell * (index + 0.5))) for index, heading in enumerate(headings)]


def render_player_history(name, tag, mode, rows, icons, mmr=None, rank_icon=None):
    """Draw one dated row per match; icons are preloaded Pillow images.

    A row may carry ``rr`` (RR gained or lost in that game), which adds an RR column.
    """
    width, row_h = 1200, 68
    groups = []
    for row in rows:
        date, clock = _date_and_time(row.get("started"))
        if not groups or groups[-1][0] != date:
            groups.append((date, []))
        groups[-1][1].append((row, clock))
    show_rr = any(isinstance(row.get("rr"), int) for row in rows)
    columns = _columns(show_rr)
    header_end = 304
    height = header_end + sum(44 + len(items) * (row_h + 6) for _, items in groups) + 18
    image = Image.new("RGB", (width, height), BACKGROUND)
    draw = ImageDraw.Draw(image)
    label = match_font(12, True)

    # Player panel and act record.
    rank = rank_summary(mmr)
    split = 790
    draw.rounded_rectangle((LEFT, 24, split - 8, 136), radius=12, fill=PANEL, outline=PANEL_EDGE)
    paste_contained(image, rank_icon, (LEFT + 22, 34, LEFT + 114, 126))
    text_x = LEFT + 136
    title = match_font(34, True)
    name_text = fit_text(draw, name, title, 420)
    draw.text((text_x, 62), name_text, font=title, fill=TEXT, anchor="lm")
    draw.text((text_x + draw.textlength(name_text, font=title), 62), f"#{tag}", font=match_font(34), fill=MUTED,
              anchor="lm")
    rank_line = rank["rank"] + (f" · {rank['rr']} RR" if rank["rr"] is not None else "")
    rank_font = match_font(20, True)
    rank_line = fit_text(draw, rank_line, rank_font, 300)
    draw.text((text_x, 106), rank_line, font=rank_font, fill=TEXT, anchor="lm")
    if isinstance(rank["rr"], int):
        bar_x = text_x + draw.textlength(rank_line, font=rank_font) + 18
        draw_bar(draw, (bar_x, 102, split - 40, 110), rank["rr"] / 100, BLUE)
    draw.rounded_rectangle((split + 8, 24, RIGHT, 136), radius=12, fill=PANEL, outline=PANEL_EDGE)
    act_x = split + 32
    draw.text((act_x, 50), f"{rank['act']} RECORD" if rank["act"] else "ACT RECORD", font=label, fill=MUTED,
              anchor="lm")
    wins_act, games_act = rank["wins"], rank["games"]
    if isinstance(wins_act, int) and isinstance(games_act, int) and 0 <= wins_act <= games_act and games_act:
        record_font = match_font(28, True)
        draw.text((act_x, 84), f"{wins_act}W", font=record_font, fill=GREEN, anchor="lm")
        offset = draw.textlength(f"{wins_act}W ", font=record_font)
        draw.text((act_x + offset, 84), f"{games_act - wins_act}L", font=record_font, fill=RED, anchor="lm")
        offset += draw.textlength(f"{games_act - wins_act}L", font=record_font)
        draw.text((act_x + offset + 10, 86), f"· {round(100 * wins_act / games_act)}%", font=match_font(16),
                  fill=MUTED, anchor="lm")
        draw_bar(draw, (act_x, 112, RIGHT - 24, 120), wins_act / games_act, GREEN, track=RED)
    else:
        draw.text((act_x, 90), "Act stats unavailable", font=match_font(16), fill=MUTED, anchor="lm")

    # Form and averages for the matches below.
    draw.rounded_rectangle((LEFT, 152, RIGHT, 232), radius=12, fill=PANEL, outline=PANEL_EDGE)
    draw.text((LEFT + 24, 176), f"LAST {len(rows)} · {mode.upper()} · OLDEST FIRST", font=label, fill=MUTED,
              anchor="lm")
    x = LEFT + 24
    chip_font = match_font(12, True)
    for row in reversed(rows[:10]):
        won = row.get("won")
        colour = GREEN if won is True else RED if won is False else MUTED
        draw.rounded_rectangle((x, 196, x + 24, 220), radius=6, fill=colour)
        draw.text((x + 12, 208), "W" if won is True else "L" if won is False else "D", font=chip_font,
                  fill=(17, 17, 22), anchor="mm")
        x += 30
    wins = sum(row.get("won") is True for row in rows)
    losses = sum(row.get("won") is False for row in rows)
    record_font = match_font(20, True)
    draw.text((x + 6, 208), f"{wins}W {losses}L", font=record_font, fill=TEXT, anchor="lm")
    x += 6 + draw.textlength(f"{wins}W {losses}L", font=record_font) + 14
    if show_rr:
        total = sum(row["rr"] for row in rows if isinstance(row.get("rr"), int))
        draw.text((x, 208), f"{total:+d} RR", font=record_font, fill=GREEN if total > 0 else RED if total < 0 else MUTED,
                  anchor="lm")
    kills, deaths = sum(row["k"] for row in rows), sum(row["d"] for row in rows)
    average = lambda key: round(sum(row[key] for row in rows) / len(rows)) if rows else 0  # noqa: E731
    summaries = [("K/D", f"{kills / max(deaths, 1):.2f}"), ("AVG ACS", str(average("acs"))),
                 ("AVG ADR", str(average("adr"))), ("AVG HS", f"{average('hs')}%")]
    first_cell = 420
    cell = (RIGHT - LEFT - first_cell) / len(summaries)
    for index, (heading, text) in enumerate(summaries):
        cx = LEFT + first_cell + cell * (index + 0.5)
        draw.text((cx, 176), heading, font=label, fill=MUTED, anchor="mm")
        draw.text((cx, 206), text, font=match_font(26, True), fill=TEXT, anchor="mm")

    # Column headings once, then one row per match grouped by day.
    draw.text((LEFT + 24, 274), "MATCH", font=label, fill=MUTED, anchor="lm")
    draw.text((SCORE_CENTRE, 274), "SCORE", font=label, fill=MUTED, anchor="mm")
    for heading, cx in columns:
        draw.text((cx, 274), heading, font=label, fill=MUTED, anchor="mm")
    older_tier = {}
    for index, row in enumerate(rows):
        older = rows[index + 1] if index + 1 < len(rows) else None
        older_tier[id(row)] = older.get("tier") if older else None
    value = match_font(20, True)
    y = header_end
    for date, items in groups:
        draw.text((LEFT, y + 22), f"{date}  ·  {len(items)} MATCH{'ES' if len(items) != 1 else ''}",
                  font=match_font(15, True), fill=CORAL, anchor="lm")
        y += 44
        for row, clock in items:
            won = row.get("won")
            accent = GREEN if won is True else RED if won is False else MUTED
            draw.rounded_rectangle((LEFT, y, RIGHT, y + row_h), radius=10, fill=PANEL, outline=PANEL_EDGE)
            draw_result_glow(image, (LEFT + 1, y + 1, RIGHT - 1, y + row_h - 1), accent, opacity=40, fade_at=0.4)
            draw = ImageDraw.Draw(image)
            draw.rounded_rectangle((LEFT, y + 12, LEFT + 4, y + row_h - 12), radius=2, fill=accent)
            icon = icons.get((row.get("agent_id") or row.get("agent") or "").casefold())
            paste_contained(image, icon, (LEFT + 22, y + 10, LEFT + 70, y + 58))
            draw = ImageDraw.Draw(image)
            map_font = match_font(20, True)
            map_name = fit_text(draw, row.get("map", "?"), map_font, 150)
            draw.text((LEFT + 88, y + 25), map_name, font=map_font, fill=TEXT, anchor="lm")
            draw.text((LEFT + 88, y + 48), fit_text(draw, f"{row.get('agent', '?')} · {clock}", match_font(14), 230),
                      font=match_font(14), fill=MUTED, anchor="lm")
            now_tier, before = row.get("tier"), older_tier[id(row)]
            if isinstance(now_tier, int) and isinstance(before, int) and now_tier != before and tier_name(now_tier):
                chip_x = LEFT + 88 + draw.textlength(map_name, font=map_font) + 12
                _rank_chip(image, round(chip_x), y + 13, tier_name(now_tier).upper(), now_tier > before)
                draw = ImageDraw.Draw(image)
            draw_result_chip(image, (SCORE_CENTRE - 46, y + 18, SCORE_CENTRE + 46, y + 50), accent,
                             row.get("score") or "—", match_font(18, True), gradient=False)
            draw = ImageDraw.Draw(image)
            kd = row["k"] / max(row["d"], 1)
            values = {"K/D/A": (f"{row['k']}/{row['d']}/{row['a']}", BLUE),
                      "K/D": (f"{kd:.2f}", GREEN if kd >= 1.1 else RED if kd < 0.9 else TEXT),
                      "ACS": (str(row["acs"]), TEXT), "ADR": (str(row["adr"]), TEXT), "HS%": (f"{row['hs']}%", TEXT)}
            rr = row.get("rr")
            values["RR"] = ((f"{rr:+d}", GREEN if rr > 0 else RED if rr < 0 else MUTED) if isinstance(rr, int)
                            else ("—", DIM))
            for heading, cx in columns:
                text, colour = values[heading]
                draw.text((cx, y + row_h / 2), text, font=value, fill=colour, anchor="mm")
            y += row_h + 6
    return encode_png(image)
