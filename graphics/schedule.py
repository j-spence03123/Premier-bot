"""Premier season schedule: finished weeks with their results, this week up front, then what's coming."""

from datetime import date
from pathlib import Path

from PIL import Image, ImageDraw, ImageOps

from utils.formatting import fmt_range

from .assets import (
    BACKGROUND,
    BODY_TEXT,
    CORAL,
    GOLD,
    GREEN,
    MUTED,
    PANEL,
    PANEL_EDGE,
    TEXT,
    draw_dashed_box,
    draw_gradient_box,
    draw_pill,
    encode_png,
    fit_text,
    match_font,
    paste_contained,
    wrap_image_text,
)

WIDTH, MARGIN, GAP = 1200, 28, 8
ROW_HEIGHTS = {"done": 58, "current": 168, "upcoming": 84, "playoffs": 84}
WEEKDAYS = ("MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY", "SUNDAY")


def is_playoffs(week):
    return "playoff" in str(week.get("map", "")).casefold() or "playoff" in str(week.get("label", "")).casefold()


def week_states(weeks, today):
    """'done', 'current' (the first week not finished), 'upcoming' or 'playoffs' for each week."""
    states, marked = [], False
    for week in weeks:
        end = week.get("end", "")
        if end and end < today:
            states.append("done")
        elif is_playoffs(week):
            states.append("playoffs")
            marked = True
        elif not marked:
            states.append("current")
            marked = True
        else:
            states.append("upcoming")
    return states


def _art(map_art, map_name, size, darkness):
    path = (map_art or {}).get(str(map_name).casefold())
    if not path or not Path(path).exists():
        return None
    try:
        with Image.open(path) as source:
            art = ImageOps.fit(source.convert("RGB"), size, method=Image.Resampling.LANCZOS)
    except (OSError, ValueError):
        return None
    across = Image.linear_gradient("L").rotate(90).resize(size)
    shade = Image.new("RGB", size, BACKGROUND)
    return Image.composite(shade, art, across.point(lambda value: round(darkness[1] + value * (darkness[0] - darkness[1]) / 255)))


def _days_note(week, today, started):
    try:
        today_date = date.fromisoformat(today)
        target = date.fromisoformat(week["end"] if started else week["start"])
    except (KeyError, ValueError):
        return ""
    days = (target - today_date).days
    weekday = target.strftime("%A")
    if started:
        return "Ends today" if days <= 0 else f"Ends {weekday} · {days} day{'s' if days != 1 else ''} left"
    return f"Starts {weekday} · in {days} day{'s' if days != 1 else ''}" if days > 0 else "Starts today"


def draw_schedule_card(season, map_art, today, *, week_results=None, picks=None, pick_icons=None, queue=None):
    """``week_results`` maps a week's start date to {"wins", "losses", "points"}; ``picks`` lists this week's agent
    names (``pick_icons`` maps them, casefolded, to images); ``queue`` is (["WED 19:00", ...], "UK time")."""
    weeks = season.get("weeks", [])
    week_results = week_results or {}
    states = week_states(weeks, today)
    note = (season.get("note") or "").strip()
    measure = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    note_font = match_font(19)
    note_lines = wrap_image_text(measure, note, note_font, WIDTH - MARGIN * 2, 3) if note else []
    queue_chips = (queue or ([], ""))[0]
    footer = (46 if queue_chips or note_lines else 0) + (50 if queue_chips else 0) + len(note_lines) * 28
    header = 140
    height = header + sum(ROW_HEIGHTS[state] + GAP for state in states) + footer + 26
    image = Image.new("RGB", (WIDTH, height), BACKGROUND)
    draw = ImageDraw.Draw(image)

    draw.text((MARGIN, 44), str(season.get("stage", "Premier")).upper(), font=match_font(15, True), fill=CORAL,
              anchor="lm")
    draw.text((MARGIN, 92), "PREMIER SCHEDULE", font=match_font(40, True), fill=TEXT, anchor="lm")
    known = [week_results[week.get("start")] for week in weeks if week.get("start") in week_results]
    if known:
        wins, losses = sum(r["wins"] for r in known), sum(r["losses"] for r in known)
        points = sum(r["points"] for r in known if isinstance(r.get("points"), int))
        record_font = match_font(26, True)
        draw.text((WIDTH - MARGIN, 62), "SEASON SO FAR", font=match_font(13, True), fill=MUTED, anchor="rm")
        points_text = f"{points:+d}"
        draw.text((WIDTH - MARGIN, 96), points_text, font=record_font, fill=GREEN, anchor="rm")
        draw.text((WIDTH - MARGIN - draw.textlength(points_text, font=record_font), 96), f"{wins}W {losses}L · ",
                  font=record_font, fill=TEXT, anchor="rm")

    y = header
    for week, state in zip(weeks, states):
        y = _draw_week(image, week, state, y, map_art, today, week_results.get(week.get("start")), picks, pick_icons)
        y += GAP
    draw = ImageDraw.Draw(image)

    if queue_chips or note_lines:
        y += 14
        draw.text((MARGIN, y + 8), "QUEUE WINDOWS", font=match_font(14, True), fill=CORAL, anchor="lm")
        y += 26
    if queue_chips:
        x = MARGIN
        chip_font = match_font(18, True)
        for chip in queue_chips:
            day, _, clock = chip.partition(" ")
            box_w = int(chip_font.getlength(day) + match_font(18).getlength(clock)) + 44
            draw.rounded_rectangle((x, y, x + box_w, y + 40), radius=8, fill=PANEL, outline=PANEL_EDGE)
            draw.text((x + 16, y + 20), day, font=chip_font, fill=CORAL, anchor="lm")
            draw.text((x + 16 + chip_font.getlength(day) + 10, y + 20), clock, font=match_font(18), fill=TEXT,
                      anchor="lm")
            x += box_w + 10
        draw.text((x + 6, y + 20), (queue or ([], ""))[1], font=match_font(16), fill=MUTED, anchor="lm")
        y += 50
    for line in note_lines:
        draw.text((MARGIN, y + 12), line, font=note_font, fill=BODY_TEXT, anchor="lm")
        y += 28
    return image


def _draw_week(image, week, state, y, map_art, today, result, picks, pick_icons):
    row_h = ROW_HEIGHTS[state]
    box = (MARGIN, y, WIDTH - MARGIN, y + row_h)
    draw = ImageDraw.Draw(image)
    map_name = str(week.get("map", "Unknown"))
    label = str(week.get("label", "")).upper()
    start, end = week.get("start", ""), week.get("end", "")
    dates = fmt_range(start, end) if start and end else "Dates to be announced"
    inner = (box[2] - box[0] - 2, row_h - 2)
    if state == "playoffs":
        draw.rounded_rectangle(box, radius=10, fill=(26, 24, 19), outline=(107, 90, 42))
        draw_gradient_box(image, (box[0] + 1, box[1] + 1, box[2] - 1, box[3] - 1), GOLD, 36, 4, radius=9, fade_at=0.6)
        draw = ImageDraw.Draw(image)
        try:
            day_label = WEEKDAYS[date.fromisoformat(start).weekday()] if start and start == end else label
        except ValueError:
            day_label = label
        draw.text((MARGIN + 24, y + row_h / 2), day_label or "PLAYOFFS", font=match_font(14, True), fill=GOLD,
                  anchor="lm")
        draw.text((MARGIN + 220, y + row_h / 2), "PLAYOFFS", font=match_font(30, True), fill=GOLD, anchor="lm")
        draw.text((WIDTH - MARGIN - 24, y + row_h / 2), _long_date(start, end, dates), font=match_font(18, True),
                  fill=TEXT, anchor="rm")
        return y + row_h

    darkness = {"done": (245, 205), "current": (225, 90), "upcoming": (235, 140)}[state]
    art = _art(map_art, map_name, inner, darkness)
    draw.rounded_rectangle(box, radius=10, fill=(31, 30, 35), outline=PANEL_EDGE)
    if art is not None:
        mask = Image.new("L", inner, 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, inner[0] - 1, inner[1] - 1), radius=9, fill=255)
        image.paste(art, (box[0] + 1, box[1] + 1), mask)
    draw = ImageDraw.Draw(image)
    if state == "current":
        draw.rounded_rectangle((box[0] - 3, box[1] - 3, box[2] + 3, box[3] + 3), radius=13, outline=(42, 74, 58), width=3)
        draw.rounded_rectangle(box, radius=10, outline=(83, 168, 122), width=2)
        started = bool(start) and start <= today
        _, pill_right = draw_pill(image, MARGIN + 28, y + 30, "THIS WEEK" if started else "UP NEXT", GREEN,
                                  match_font(13, True), height=26, padding=10, fill_opacity=235,
                                  text_color=(13, 36, 24))
        draw = ImageDraw.Draw(image)
        draw.text((pill_right + 14, y + 43), label, font=match_font(14, True), fill=(214, 212, 218), anchor="lm")
        name_size = 58 if len(map_name) <= 12 else 46
        draw.text((MARGIN + 28, y + 122), map_name.upper(), font=match_font(name_size, True), fill=TEXT, anchor="ls")
        right = WIDTH - MARGIN - 28
        draw.text((right, y + 46), dates, font=match_font(24, True), fill=TEXT, anchor="rm")
        draw.text((right, y + 78), _days_note(week, today, started), font=match_font(16), fill=GREEN, anchor="rm")
        if picks is not None:
            note = f"{len(picks)}/5 picks"
            note_font = match_font(15)
            draw.text((right, y + 128), note, font=note_font, fill=MUTED, anchor="rm")
            x = right - draw.textlength(note, font=note_font) - 16 - 5 * 42 + 6
            for index in range(5):
                cell = (round(x), y + 110, round(x) + 36, y + 146)
                if index < len(picks):
                    draw.rounded_rectangle(cell, radius=6, fill=(17, 17, 22), outline=(58, 56, 64))
                    paste_contained(image, (pick_icons or {}).get(str(picks[index]).casefold()), cell)
                    draw = ImageDraw.Draw(image)
                else:
                    draw_dashed_box(draw, cell, (111, 108, 120), radius=6, dash=4, gap=3, width=1)
                x += 42
        return y + row_h

    dim = state == "done"
    draw.text((MARGIN + 24, y + row_h / 2), label, font=match_font(14, True), fill=MUTED, anchor="lm")
    name_font = match_font(24 if dim else 30, True)
    draw.text((MARGIN + 220, y + row_h / 2), fit_text(draw, map_name.upper(), name_font, 360), font=name_font,
              fill=(200, 198, 204) if dim else TEXT, anchor="lm")
    if dim:
        draw.text((MARGIN + 610, y + row_h / 2), dates, font=match_font(17), fill=MUTED, anchor="lm")
        if result:
            right = WIDTH - MARGIN - 24
            points = result.get("points")
            if isinstance(points, int):
                draw.text((right, y + row_h / 2), f"{points:+d}", font=match_font(18, True), fill=GREEN, anchor="rm")
                right -= 96
            draw.text((right, y + row_h / 2), f"{result['wins']}W {result['losses']}L", font=match_font(18, True),
                      fill=TEXT, anchor="rm")
        else:
            draw.text((WIDTH - MARGIN - 24, y + row_h / 2), "COMPLETE", font=match_font(14, True), fill=MUTED,
                      anchor="rm")
    else:
        draw.text((WIDTH - MARGIN - 24, y + row_h / 2), dates, font=match_font(18, True), fill=TEXT, anchor="rm")
    return y + row_h


def _long_date(start, end, fallback):
    try:
        first = date.fromisoformat(start)
    except (TypeError, ValueError):
        return fallback
    return f"{first:%a} {first:%b} {first.day}" if start == end else fallback


def render_schedule_card(season, map_art, today, **extras):
    return encode_png(draw_schedule_card(season, map_art, today, **extras))
