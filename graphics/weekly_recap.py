"""Render the weekly squad recap card in the bot's dark card style."""

import io
import logging
from pathlib import Path

from PIL import Image, ImageDraw, ImageOps

from graphics.assets import chip_width, draw_result_chip, draw_soft_box, match_font, readable_font, wrap_image_text
from graphics.weekly_awards import awards_height, draw_awards
from services.matchfeed import MATCHFEED_DAY_ZONE

logger = logging.getLogger(__name__)

WIDTH, PAD = 1200, 40
SMURF_CHIP, SMURF_TEXT = (66, 45, 104), (214, 192, 255)
BACKGROUND = (17, 17, 22)
PANEL, PANEL_EDGE = (28, 27, 32), (57, 55, 63)
TILE = (38, 37, 43)
CORAL, GREEN, GOLD, GOLD_EDGE = (240, 99, 106), (102, 207, 147), (255, 205, 90), (107, 90, 42)
SILVER, SILVER_EDGE = (205, 212, 222), (88, 92, 102)
BRONZE, BRONZE_EDGE = (214, 140, 84), (104, 70, 44)
PODIUM = ((GOLD, GOLD_EDGE), (SILVER, SILVER_EDGE), (BRONZE, BRONZE_EDGE))
WHITE, MUTED, RULE = (243, 242, 246), (171, 170, 182), (64, 61, 70)

GAME_CARD_HEIGHT = 196
GAP = 26


def _fit(measure, text, font, width):
    while text and measure.textlength(text, font=font) > width:
        text = text[:-2] + "…"
    return text


def _plural(count, word):
    return f"{count} {word}" + ("" if count == 1 else "s")


def _result(game_or_match):
    won = game_or_match.get("won")
    return ("W", GREEN) if won is True else ("L", CORAL) if won is False else ("D", MUTED)


def _section_title(draw, measure, y, title, right=WIDTH - PAD, left=PAD):
    font = match_font(20, True)
    draw.text((left, y), title, font=font, fill=CORAL)
    draw.line((left + measure.textlength(title, font=font) + 16, y + 13, right, y + 13), fill=RULE)


def _rr_text(player):
    if player["rr"] is None:
        return "RR unavailable", MUTED
    if not player["games"] and not player["rr"]:
        return "no games", MUTED
    label = f"{player['rr']:+d} RR" + ("*" if player["partial"] else "")
    return label, GREEN if player["rr"] > 0 else CORAL if player["rr"] < 0 else MUTED


def _paste_map_background(image, path, box, radius):
    """Cover-crop map art into ``box``, darken it for legible text and clip it to the card's rounded corners."""
    if not path or not Path(path).exists():
        return False
    try:
        with Image.open(path) as source:
            art = ImageOps.fit(source.convert("RGB"), (box[2] - box[0], box[3] - box[1]),
                               method=Image.Resampling.LANCZOS)
    except Exception as exc:
        logger.warning("Weekly recap map art %s could not be read: %s", path, exc)
        return False
    art = Image.blend(art, Image.new("RGB", art.size, PANEL), 0.72)
    # Slightly darker at the bottom where the stat line sits.
    shade = Image.linear_gradient("L").resize(art.size)
    art = Image.composite(Image.new("RGB", art.size, BACKGROUND), art, shade.point(lambda value: value * 0.45))
    mask = Image.new("L", art.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, art.width - 1, art.height - 1), radius=radius, fill=255)
    image.paste(art, box[:2], mask)
    return True


def _draw_game_cards(image, draw, measure, y, games, map_art):
    """Up to three side-by-side top-game cards starting at ``y``; returns the (re-created) draw handle."""
    small = match_font(19)
    card_gap = 14
    card_width = (WIDTH - PAD * 2 - card_gap * 2) // 3
    for index, game in enumerate(games):
        left = PAD + index * (card_width + card_gap)
        right = left + card_width
        box = (left, y, right, y + GAME_CARD_HEIGHT)
        rank_color, edge_color = PODIUM[index] if index < len(PODIUM) else (WHITE, PANEL_EDGE)
        has_art = _paste_map_background(image, map_art.get(str(game.get("map", "")).casefold()), box, 12)
        draw.rounded_rectangle(box, radius=12, fill=None if has_art else PANEL,
                               outline=edge_color)
        inner = left + 18
        draw.text((inner, y + 14), f"{index + 1}.", font=match_font(30, True), fill=rank_color)
        letter, color = _result(game)
        chip_text, chip_font = f"{letter} {game['score']}".strip(), match_font(20, True)
        draw_result_chip(image, (right - 16 - chip_width(chip_text, chip_font, 10), y + 16, right - 16, y + 50),
                         color, chip_text, chip_font, gradient=False)
        draw = ImageDraw.Draw(image)
        title = f"{game['player']} · {game['agent']}"
        title_font = readable_font(title, 24)
        draw.text((inner, y + 62), _fit(measure, title, title_font, card_width - 36), font=title_font, fill=WHITE)
        played = game["started_at"].astimezone(MATCHFEED_DAY_ZONE)
        draw.text((inner, y + 98), _fit(measure, f"{game['map']} · {played:%a %d %b}", small, card_width - 36),
                  font=small, fill=MUTED)
        draw.line((inner, y + 136, right - 18, y + 136), fill=RULE)
        kda = f"{game['k']}/{game['d']}/{game['a']} · "
        acs = f"{game['acs']} ACS"
        draw.text((inner, y + 152), kda, font=small, fill=MUTED)
        offset = measure.textlength(kda, font=small)
        draw.text((inner + offset, y + 152), acs, font=match_font(19, True), fill=WHITE)
        offset += measure.textlength(acs, font=match_font(19, True))
        draw.text((inner + offset, y + 152), f" · {game['hs']}% HS", font=small, fill=MUTED)
    return draw




# ---------- Layout: header, awards, RR split, top games, Premier, summary ----------

TIER_SHORT = {"Platinum": "Plat", "Diamond": "Dia", "Ascendant": "Asc", "Immortal": "Imm"}
RANK_UP, RANK_UP_TEXT = (39, 104, 71), (139, 238, 189)
RANK_DOWN, RANK_DOWN_TEXT = (104, 39, 39), (238, 139, 139)


def _short_tier(name):
    first, _, rest = str(name).partition(" ")
    return f"{TIER_SHORT.get(first, first)} {rest}".strip()


def _rank_chip_width(measure, change):
    font = match_font(14, True)
    return round(measure.textlength(_short_tier(change["from"]), font=font)
                 + measure.textlength(_short_tier(change["to"]), font=font)) + 46


def _draw_rank_chip(image, x, y, change):
    """'Plat 2 -> Plat 3' chip, green for a rank up and red for a derank; the arrow never depends on font glyphs."""
    font = match_font(14, True)
    fill, colour = (RANK_UP, RANK_UP_TEXT) if change["direction"] == "up" else (RANK_DOWN, RANK_DOWN_TEXT)
    measure = ImageDraw.Draw(image)
    width = _rank_chip_width(measure, change)
    draw_soft_box(image, (x, y, x + width, y + 26), fill, opacity=88, radius=5, outline=(*colour, 105))
    draw = ImageDraw.Draw(image)
    left, right = _short_tier(change["from"]), _short_tier(change["to"])
    draw.text((x + 8, y + 13), left, font=font, fill=colour, anchor="lm")
    arrow = x + 8 + draw.textlength(left, font=font) + 6
    draw.line((arrow, y + 13, arrow + 16, y + 13), fill=colour, width=2)
    draw.line((arrow + 11, y + 8, arrow + 16, y + 13, arrow + 11, y + 18), fill=colour, width=2)
    draw.text((arrow + 24, y + 13), right, font=font, fill=colour, anchor="lm")
    return draw


def _rank_changes_by_account(week):
    changes = {}
    for change in week["rank_changes"]:
        changes.setdefault((change["player"], bool(change.get("smurf"))), change)
    return changes


RR_ROW = 46


def _rr_height(active):
    return 44 + max(len(active), 1) * RR_ROW


def _draw_rr_rows(image, draw, measure, y, mains, smurfs, changes, rank_icons):
    """One list: main accounts with an RR bar around zero, then smurfs; rank changes sit next to the name."""
    if not mains and not smurfs:
        draw.text((PAD, y), "Nobody played this week.", font=match_font(22), fill=MUTED)
        return draw
    record_x, bar_left, bar_right = PAD + 470, PAD + 610, WIDTH - PAD - 130
    middle = (bar_left + bar_right) // 2
    biggest = max([abs(player["rr"]) for player in mains + smurfs if player["rr"]] or [1])
    for player in mains + smurfs:
        smurf = player["smurf"]
        centre = y + RR_ROW // 2
        icon = (rank_icons or {}).get(str(player.get("tier"))) if player.get("tier") else None
        if icon is not None and not smurf:
            icon = ImageOps.contain(icon.convert("RGBA"), (30, 30), method=Image.Resampling.LANCZOS)
            image.paste(icon, (PAD, centre - icon.height // 2), icon)
            draw = ImageDraw.Draw(image)
        name_x = PAD + 42
        name_font = readable_font(player["name"], 21 if not smurf else 19)
        name = _fit(measure, player["name"], name_font, 200)
        draw.text((name_x, centre), name, font=name_font, fill=WHITE if not smurf else (214, 213, 220), anchor="lm")
        x = name_x + measure.textlength(name, font=name_font) + 10
        if smurf:
            draw = _plain_chip(image, round(x), centre - 11, "SMURF", SMURF_CHIP, SMURF_TEXT)
            x += round(measure.textlength("SMURF", font=match_font(12, True))) + 26
        change = changes.get((player["name"], smurf))
        if change and x + _rank_chip_width(measure, change) < record_x - 10:
            draw = _draw_rank_chip(image, round(x), centre - 13, change)
        record = f"{player['games']} · {player['wins']}W {player['losses']}L"
        draw.text((record_x, centre), _fit(measure, record, match_font(16), bar_left - record_x - 12), font=match_font(16),
                  fill=MUTED, anchor="lm")
        if not smurf:
            draw.rounded_rectangle((bar_left, centre - 5, bar_right, centre + 5), radius=5, fill=TILE)
            if player["rr"]:
                length = max(6, round((middle - bar_left) * min(abs(player["rr"]) / biggest, 1)))
                if player["rr"] > 0:
                    draw.rounded_rectangle((middle, centre - 5, middle + length, centre + 5), radius=5, fill=GREEN)
                else:
                    draw.rounded_rectangle((middle - length, centre - 5, middle, centre + 5), radius=5, fill=CORAL)
            draw.line((middle, centre - 10, middle, centre + 10), fill=(85, 82, 92), width=2)
        label, color = _rr_text(player)
        draw.text((WIDTH - PAD, centre), label, font=match_font(21 if not smurf else 19, True), fill=color, anchor="rm")
        y += RR_ROW
    return draw


def _plain_chip(image, x, y, text, fill, colour):
    chip_font = match_font(12, True)
    width = round(ImageDraw.Draw(image).textlength(text, font=chip_font)) + 16
    draw_soft_box(image, (x, y, x + width, y + 22), fill, opacity=255, radius=5)
    draw = ImageDraw.Draw(image)
    draw.text((x + width / 2, y + 11), text, font=chip_font, fill=colour, anchor="mm")
    return draw


def _draw_smurf_best(image, draw, measure, y, game):
    """The best smurf game as one slim row instead of a second set of cards."""
    draw.rounded_rectangle((PAD, y, WIDTH - PAD, y + 64), radius=12, fill=PANEL, outline=PANEL_EDGE)
    chip_font = match_font(14, True)
    label = "BEST SMURF GAME"
    label_width = round(measure.textlength(label, font=chip_font)) + 16
    draw_soft_box(image, (PAD + 18, y + 18, PAD + 18 + label_width, y + 46), SMURF_CHIP, opacity=255, radius=5)
    draw = ImageDraw.Draw(image)
    draw.text((PAD + 18 + label_width / 2, y + 32), label, font=chip_font, fill=SMURF_TEXT, anchor="mm")
    letter, color = _result(game)
    result = f"{letter} {game['score']}".strip()
    result_font = match_font(18, True)
    result_left = WIDTH - PAD - 18 - chip_width(result, result_font, 10)
    draw_result_chip(image, (result_left, y + 17, WIDTH - PAD - 18, y + 47), color, result, result_font,
                     gradient=False)
    draw = ImageDraw.Draw(image)
    small = match_font(18)
    stats = f"{game['k']}/{game['d']}/{game['a']} · {game['acs']} ACS · {game['hs']}% HS"
    stats_left = result_left - 16 - measure.textlength(stats, font=small)
    draw.text((result_left - 16, y + 21), stats, font=small, fill=WHITE, anchor="ra")
    x = PAD + 36 + label_width
    title = f"{game['player']} · {game['agent']}"
    title_font = readable_font(title, 22, True)
    title = _fit(measure, title, title_font, stats_left - x - 20)
    draw.text((x, y + 18), title, font=title_font, fill=WHITE)
    x += measure.textlength(title, font=title_font) + 14
    played = game["started_at"].astimezone(MATCHFEED_DAY_ZONE)
    details = _fit(measure, f"{game['map']} · {played:%a %d %b}", small, stats_left - x - 16)
    draw.text((x, y + 21), details, font=small, fill=MUTED)
    return draw


def _premier_height(premier):
    return (44 + max(len(premier["matches"]) * 42, 110)) if premier else 0


def _draw_premier(image, draw, measure, y, premier):
    _section_title(draw, measure, y, "PREMIER")
    y += 44
    draw.text((PAD, y), f"{premier['wins']}W {premier['losses']}L", font=match_font(34, True), fill=WHITE)
    if premier["points"] is not None:
        draw.text((PAD, y + 46), f"{premier['points']:+d} points", font=match_font(22, True),
                  fill=GREEN if premier["points"] >= 0 else CORAL)
    maps = {match["map"] for match in premier["matches"]}
    if len(maps) == 1:
        draw.text((PAD, y + 78), f"All on {next(iter(maps))}", font=match_font(16), fill=MUTED)
    left, right = PAD + 270, WIDTH - PAD
    for match in premier["matches"]:
        letter, color = _result(match)
        draw_result_chip(image, (left, y + 4, left + 30, y + 34), color, letter, match_font(16, True), gradient=False)
        draw = ImageDraw.Draw(image)
        text = f"vs {match['opponent']}" if len(maps) == 1 else f"{match['map']} vs {match['opponent']}"
        points = match.get("points")
        points_width = 80 if points is not None else 0
        draw.text((left + 46, y + 19), _fit(measure, text, match_font(20), right - left - 200 - points_width),
                  font=match_font(20), fill=WHITE, anchor="lm")
        if points is not None:
            draw.text((right, y + 19), f"{points:+d}", font=match_font(19, True), fill=GREEN if points >= 0 else CORAL,
                      anchor="rm")
        draw.text((right - points_width, y + 19), match["score"], font=match_font(19), fill=MUTED, anchor="rm")
        y += 42
    return draw


def _footer(measure, week, players):
    parts = []
    idle = [player["name"] for player in players if not player["games"]]
    if idle:
        shown = idle[:4]
        parts.append("Didn't play: " + ", ".join(shown) + (f" +{len(idle) - len(shown)} more" if len(idle) > 4 else ""))
    if any(player["partial"] for player in players):
        parts.append("* may miss older games")
    return _fit(measure, "  ·  ".join(parts), match_font(16), WIDTH - PAD * 2)


def _triangle(draw, x, y, colour, up):
    points = ((x, y + 7), (x + 7, y - 6), (x + 14, y + 7)) if up else ((x, y - 6), (x + 7, y + 7), (x + 14, y - 6))
    draw.polygon(points, fill=colour)


def draw_weekly_recap(week, map_art=None, agent_icons=None, rank_icons=None):
    """``map_art`` maps casefolded map names to splash image paths used behind the top-game cards.

    ``agent_icons`` maps casefolded agent names to images for the award tiles; ``rank_icons`` maps tier ids
    (as strings) to rank badges for the RR list.
    """
    map_art = map_art or {}
    measure = ImageDraw.Draw(Image.new("RGB", (WIDTH, 1)))
    body = match_font(20)
    summary_lines = wrap_image_text(measure, week.get("summary") or "", body, WIDTH - 2 * PAD - 8, 6)
    players = week["players"]
    active = [player for player in players if player["games"]]
    mains = [player for player in active if not player["smurf"]]
    smurfs = [player for player in active if player["smurf"]]
    games = week["top_games"]
    smurf_games = week.get("smurf_top_games") or []
    premier = week.get("premier")
    awards = week.get("awards")
    changes = _rank_changes_by_account(week)

    sections = []  # (height, draw function) stacked top to bottom with GAP between
    award_height = awards_height(awards)
    if award_height:
        sections.append((award_height, lambda image, draw, y: draw_awards(image, y, awards, agent_icons)))

    def draw_rr(image, draw, y):
        _section_title(draw, measure, y, "RR THIS WEEK")
        return _draw_rr_rows(image, draw, measure, y + 44, mains, smurfs, changes, rank_icons)

    sections.append((_rr_height(active), draw_rr))
    games_height = 44 + (GAME_CARD_HEIGHT if games else RR_ROW) + (14 + 64 if smurf_games else 0)

    def draw_games(image, draw, y):
        _section_title(draw, measure, y, "TOP GAMES")
        if not games:
            draw.text((PAD, y + 44), "No games to rank this week.", font=match_font(22), fill=MUTED)
        draw = _draw_game_cards(image, draw, measure, y + 44, games, map_art)
        if smurf_games:
            draw = _draw_smurf_best(image, draw, measure, y + games_height - 64, smurf_games[0])
        return draw

    sections.append((games_height, draw_games))
    if premier:
        sections.append((_premier_height(premier), lambda image, draw, y: _draw_premier(image, draw, measure, y,
                                                                                        premier)))

    header_height = 140 + (20 + len(summary_lines) * 30 if summary_lines else 0)
    footer_text = _footer(measure, week, players)
    height = 20 + header_height + sum(GAP + section_height for section_height, _ in sections) + (64 if footer_text else 30)
    image = Image.new("RGB", (WIDTH, height), BACKGROUND)
    draw = ImageDraw.Draw(image)

    # Header: dates, squad totals, then the summary.
    start = week["start"].astimezone(MATCHFEED_DAY_ZONE)
    end = week["end"].astimezone(MATCHFEED_DAY_ZONE)
    draw.rounded_rectangle((20, 20, WIDTH - 20, 20 + header_height), radius=14, fill=PANEL, outline=PANEL_EDGE)
    draw.text((PAD, 40), f"WEEKLY RECAP · {start:%a %H:%M} – {end:%a %H:%M} UK".upper(), font=match_font(15, True),
              fill=CORAL)
    same_month = start.month == end.month
    dates = f"{start.day} – {end.day} {end:%b}" if same_month else f"{start.day} {start:%b} – {end.day} {end:%b}"
    draw.text((PAD, 62), dates, font=match_font(46, True), fill=WHITE)
    squad = week["squad"]
    ups = sum(change["direction"] == "up" for change in week["rank_changes"])
    downs = sum(change["direction"] != "up" for change in week["rank_changes"])
    tile_font, right = match_font(30, True), WIDTH - PAD
    tiles = (("GAMES", str(squad["games"])), ("RECORD", f"{squad['wins']}W {squad['losses']}L"), ("RANKS", None))
    for label, value in reversed(tiles):
        if value is None:
            value_width = measure.textlength(f"{ups}  {downs}", font=tile_font) + 46
        else:
            value_width = measure.textlength(value, font=tile_font)
        tile_width = max(140, round(value_width) + 32)
        box = (right - tile_width, 44, right, 128)
        draw.rounded_rectangle(box, radius=10, fill=TILE, outline=PANEL_EDGE)
        draw.text((box[0] + 16, box[1] + 12), label, font=match_font(14, True), fill=MUTED)
        if value is None:
            x = box[0] + 16
            _triangle(draw, x, box[1] + 56, GREEN, True)
            draw.text((x + 20, box[1] + 36), str(ups), font=tile_font, fill=GREEN)
            x += 20 + measure.textlength(str(ups), font=tile_font) + 16
            _triangle(draw, x, box[1] + 56, CORAL, False)
            draw.text((x + 20, box[1] + 36), str(downs), font=tile_font, fill=CORAL)
        else:
            draw.text((box[0] + 16, box[1] + 36), value, font=tile_font, fill=WHITE)
        right = box[0] - 12
    if summary_lines:
        draw.line((PAD, 152, WIDTH - PAD, 152), fill=(52, 50, 58))
        for index, line in enumerate(summary_lines):
            draw.text((PAD, 168 + index * 30), line, font=body, fill=WHITE)

    y = 20 + header_height
    for section_height, draw_section in sections:
        y += GAP
        draw = draw_section(image, draw, y)
        y += section_height

    if footer_text:
        draw.text((PAD, height - 40), footer_text, font=match_font(16), fill=MUTED)
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    buffer.seek(0)
    return buffer
