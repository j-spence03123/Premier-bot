"""Planned Premier lineup: the map up top, then one card per slot with the agent, their role and the player."""

from PIL import Image, ImageDraw

from .assets import (
    AMBER,
    BACKGROUND,
    BLUE,
    DIM,
    MUTED,
    PANEL,
    PANEL_EDGE,
    TEXT,
    draw_dashed_box,
    draw_map_hero,
    encode_png,
    fit_text,
    match_font,
    paste_contained,
)

WIDTH, PAD, HERO, CARD_H, GAP = 1200, 24, 170, 300, 12
OPEN_SLOT = "open slot"


def _chip(draw, centre, y, text, colour, fill, edge):
    chip_font = match_font(14, True)
    width = int(chip_font.getlength(text)) + 20
    draw.rounded_rectangle((centre - width / 2, y, centre + width / 2, y + 28), radius=6, fill=fill, outline=edge)
    draw.text((centre, y + 14), text, font=chip_font, fill=colour, anchor="mm")


def draw_lineup_card(map_name, week_label, slots, agent_icons, *, map_path=None, roles=None):
    """``slots`` are {"player", "agent", "riot"}; a slot whose player is "Open slot" has nobody in it.

    ``agent_icons`` and ``roles`` are keyed by casefolded agent name.
    """
    roles = roles or {}
    slots = list(slots)[:5] + [{}] * max(0, 5 - len(slots))
    card_h = CARD_H if any(slot.get("agent") and slot.get("riot") for slot in slots) else CARD_H - 30
    height = HERO + 8 + card_h + 24
    image = Image.new("RGB", (WIDTH, height), BACKGROUND)
    draw_map_hero(image, map_path, (0, 0, WIDTH, HERO))
    draw = ImageDraw.Draw(image)
    draw.text((32, 92), fit_text(draw, ("PREMIER LINEUP · " + (week_label or "")).upper().rstrip(" ·"),
                                 match_font(14, True), 820), font=match_font(14, True), fill=(214, 212, 218), anchor="ls")
    draw.text((32, 152), str(map_name).upper(), font=match_font(58, True), fill=TEXT, anchor="ls")
    picked = sum(1 for slot in slots if slot.get("agent"))
    count_font, of_font = match_font(40, True), match_font(26, True)
    draw.text((WIDTH - 32, 120), "/5", font=of_font, fill=MUTED, anchor="rs")
    draw.text((WIDTH - 32 - draw.textlength("/5", font=of_font), 120), str(picked), font=count_font, fill=TEXT,
              anchor="rs")
    draw.text((WIDTH - 32, 148), "PICKS LOCKED", font=match_font(13, True), fill=MUTED, anchor="rs")

    card_w = (WIDTH - 2 * PAD - 4 * GAP) // 5
    top = HERO + 8
    hint = f"/agent {str(map_name).casefold()}"
    for index, slot in enumerate(slots):
        left = PAD + index * (card_w + GAP)
        box = (left, top, left + card_w, top + card_h)
        centre = left + card_w // 2
        agent = slot.get("agent")
        player = slot.get("player") or ""
        empty = not player or player.casefold() == OPEN_SLOT
        portrait = (centre - 60, top + 22, centre + 60, top + 142)
        if agent:
            draw.rounded_rectangle(box, radius=12, fill=PANEL, outline=PANEL_EDGE)
            icon = agent_icons.get(str(agent).casefold())
            if icon is not None:
                paste_contained(image, icon, portrait)
                draw = ImageDraw.Draw(image)
            else:
                draw.rounded_rectangle(portrait, radius=10, fill=(39, 38, 45))
                draw.text((centre, top + 82), str(agent)[:2].upper(), font=match_font(34, True), fill=TEXT, anchor="mm")
            draw.text((centre, top + 168), fit_text(draw, str(agent).upper(), match_font(20, True), card_w - 20),
                      font=match_font(20, True), fill=TEXT, anchor="mm")
            role = roles.get(str(agent).casefold())
            if role:
                _chip(draw, centre, top + 186, role.upper(), BODY_ROLE, (42, 41, 48), (70, 67, 77))
            draw.text((centre, top + 244), fit_text(draw, player, match_font(19, True), card_w - 20),
                      font=match_font(19, True), fill=BLUE, anchor="mm")
            if slot.get("riot"):
                draw.text((centre, top + 268), fit_text(draw, slot["riot"], match_font(14), card_w - 20),
                          font=match_font(14), fill=MUTED, anchor="mm")
            continue
        colour = DIM if empty else AMBER
        draw_dashed_box(draw, box, (84, 81, 92) if empty else AMBER, radius=12)
        draw_dashed_box(draw, portrait, colour, radius=10)
        draw.text((centre, top + 82), "+" if empty else "?", font=match_font(48, True), fill=colour, anchor="mm")
        draw.text((centre, top + 168), "OPEN SLOT" if empty else "NO PICK YET", font=match_font(20, True),
                  fill=MUTED if empty else AMBER, anchor="mm")
        _chip(draw, centre, top + 186, hint, AMBER if not empty else MUTED, (34, 31, 26) if not empty else BACKGROUND,
              (110, 86, 50) if not empty else (70, 67, 77))
        draw.text((centre, top + 244), "Unclaimed" if empty else fit_text(draw, player, match_font(19, True), card_w - 20),
                  font=match_font(19, True), fill=DIM if empty else BLUE, anchor="mm")
    return image


BODY_ROLE = (220, 219, 225)


def render_lineup_card(map_name, week_label, slots, agent_icons, **extras):
    return encode_png(draw_lineup_card(map_name, week_label, slots, agent_icons, **extras))
