"""Render the bot's grouped command reference as a compact image."""

import re

from PIL import Image, ImageDraw

from .assets import (
    AMBER,
    BACKGROUND,
    BLUE,
    BODY_TEXT,
    CORAL,
    DIM,
    MUTED,
    PANEL,
    PANEL_EDGE,
    TEXT,
    encode_png,
    match_font,
)

REQUIRED = (217, 228, 250)
ADMIN_NOTE = re.compile(r"\s*\(administrators only\)\s*$", re.IGNORECASE)


def _wrap(draw, text, font, width):
    lines, line = [], ""
    for word in str(text).split():
        while draw.textlength(word, font=font) > width and len(word) > 1:
            if line:
                lines.append(line)
                line = ""
            cut = len(word) - 1
            while cut > 1 and draw.textlength(word[:cut], font=font) > width:
                cut -= 1
            lines.append(word[:cut])
            word = word[cut:]
        candidate = f"{line} {word}".strip()
        if line and draw.textlength(candidate, font=font) > width:
            lines.append(line)
            line = word
        else:
            line = candidate
    if line:
        lines.append(line)
    return lines


def _signature_lines(draw, signature, width, name_font, param_font):
    """Lay out "/name <required> [optional]" as lines of (text, font, colour) pieces."""
    words = str(signature).split()
    pieces = []
    name_end = next((index for index, word in enumerate(words) if word[:1] in "<["), len(words))
    pieces.append((" ".join(words[:name_end]), name_font, BLUE))
    for word in words[name_end:]:
        pieces.append((word, param_font, REQUIRED if word.startswith("<") else DIM))
    lines, line, used = [], [], 0.0
    for text, font, colour in pieces:
        piece_w = draw.textlength(text, font=font)
        gap = draw.textlength(" ", font=font) if line else 0
        if line and used + gap + piece_w > width:
            lines.append(line)
            line, used, gap = [], 0.0, 0
        line.append((text, font, colour, used + gap))
        used += gap + piece_w
    if line:
        lines.append(line)
    return lines


def _balance(prepared, gap):
    """Split sections into two columns with the most even heights, keeping their order within each column."""
    best = None
    count = len(prepared)
    for mask in range(1 << count) if count <= 12 else [sum(1 << i for i in range(count) if i % 2)]:
        columns = [[section for index, section in enumerate(prepared) if not mask >> index & 1],
                   [section for index, section in enumerate(prepared) if mask >> index & 1]]
        heights = [sum(section[2] + gap for section in column) for column in columns]
        # Prefer the first section on the left, then the most even split.
        score = (max(heights), 0 if not columns[0] or columns[0][0] is prepared[0] else 1)
        if best is None or score < best[0]:
            best = (score, columns, heights)
    return best[1], best[2]


def render_help_card(sections):
    width, pad, gap = 1200, 24, 16
    column_width = (width - 2 * pad - gap) // 2
    inner = column_width - 40
    name_font, param_font, desc_font = match_font(17, True), match_font(16), match_font(15)
    measure = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    prepared = []
    for title, commands in sections:
        if not commands:
            continue
        admin_flags = [bool(ADMIN_NOTE.search(description or "")) for _, description in commands]
        all_admin = all(admin_flags)
        items = []
        for (signature, description), admin in zip(commands, admin_flags):
            sig_lines = _signature_lines(measure, signature, inner - (60 if admin and not all_admin else 0), name_font,
                                         param_font)
            descriptions = _wrap(measure, ADMIN_NOTE.sub("", description or ""), desc_font, inner)
            items.append((sig_lines, descriptions, admin and not all_admin))
        height = 58 + sum(len(sig) * 23 + len(desc) * 20 + 20 for sig, desc, _ in items) + 4
        prepared.append((title, items, height, all_admin))
    columns, heights = _balance(prepared, gap)
    top = 96
    height = top + max(heights) + 18
    image = Image.new("RGB", (width, height), BACKGROUND)
    draw = ImageDraw.Draw(image)
    draw.text((pad, 52), "COMMANDS", font=match_font(36, True), fill=TEXT, anchor="lm")
    legend_font = match_font(16)
    draw.text((width - pad, 56), "[optional]", font=legend_font, fill=DIM, anchor="rm")
    draw.text((width - pad - draw.textlength("[optional]", font=legend_font) - 18, 56), "<required>", font=legend_font,
              fill=REQUIRED, anchor="rm")
    for column_index, column in enumerate(columns):
        x = pad + column_index * (column_width + gap)
        y = top
        for title, items, section_height, all_admin in column:
            draw.rounded_rectangle((x, y, x + column_width, y + section_height), radius=10, fill=PANEL,
                                   outline=PANEL_EDGE)
            title_font = match_font(21, True)
            draw.text((x + 20, y + 28), title, font=title_font, fill=CORAL, anchor="lm")
            draw.text((x + 20 + draw.textlength(title, font=title_font) + 10, y + 29), str(len(items)),
                      font=match_font(14), fill=MUTED, anchor="lm")
            if all_admin:
                _admin_chip(draw, x + column_width - 20, y + 16, "ADMINISTRATORS ONLY", align="right")
            item_y = y + 54
            for sig_lines, descriptions, admin in items:
                draw.line((x + 20, item_y, x + column_width - 20, item_y), fill=(42, 40, 48))
                item_y += 10
                for line_index, line in enumerate(sig_lines):
                    for text, font, colour, offset in line:
                        draw.text((x + 20 + offset, item_y + 11), text, font=font, fill=colour, anchor="lm")
                    if admin and line_index == 0:
                        end = x + 20 + line[-1][3] + draw.textlength(line[-1][0], font=line[-1][1]) + 10
                        _admin_chip(draw, end, item_y + 1, "ADMIN")
                    item_y += 23
                for line in descriptions:
                    draw.text((x + 20, item_y + 9), line, font=desc_font, fill=BODY_TEXT, anchor="lm")
                    item_y += 20
                item_y += 10
            y += section_height + gap
    return encode_png(image)


def _admin_chip(draw, x, y, text, align="left"):
    chip_font = match_font(11, True)
    width = int(chip_font.getlength(text)) + 16
    left = x - width if align == "right" else x
    draw.rounded_rectangle((left, y, left + width, y + 22), radius=5, fill=(48, 38, 24), outline=(122, 92, 48))
    draw.text((left + width / 2, y + 11), text, font=chip_font, fill=AMBER, anchor="mm")
