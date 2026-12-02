from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from PIL import Image

from commands import player_handlers
from graphics.rank_profile import at_peak, draw_rank_profile


def test_rank_profile_renders_with_and_without_optional_fields():
    mmr = {'seasonal': [{'season': {'short': 'e9a3'}, 'wins': 38, 'games': 64}]}
    for current, peak, data in [({'tier': {'id': 16, 'name': 'Platinum 2'}, 'rr': 0, 'last_change': -19},
                                 {'tier': {'id': 18, 'name': 'Diamond 1'}, 'rr': 55}, mmr), ({}, {}, None)]:
        buffer = draw_rank_profile('Player#TAG', current, peak, mmr=data)
        with Image.open(buffer) as image:
            assert image.size == (1200, 334)


def test_act_labels_read_as_words():
    from graphics.rank_profile import act_label, rank_colour, short_act
    assert act_label('e9a3') == 'Episode 9 Act 3' and short_act('e9a3') == 'E9 A3'
    assert act_label('beta') == 'BETA'
    assert rank_colour(18) == (196, 120, 240) and rank_colour(None) != rank_colour(18)


def test_at_peak_detection():
    assert at_peak({'tier': {'id': 18, 'name': 'Diamond 1'}}, {'tier': {'id': 18, 'name': 'Diamond 1'}})
    assert not at_peak({'tier': {'id': 17}}, {'tier': {'id': 18}})
    assert not at_peak({'tier': {'id': 0, 'name': 'Unrated'}}, {'tier': {'id': 0, 'name': 'Unrated'}})
    assert at_peak({'tier': {'name': 'Gold 2'}}, {'tier': {'name': 'Gold 2'}})
    assert not at_peak({}, {})


def _labels(monkeypatch):
    from graphics import rank_profile
    labels = []
    original = rank_profile.ImageDraw.ImageDraw.text

    def capture(self, xy, text, *args, **kwargs):
        labels.append(text)
        return original(self, xy, text, *args, **kwargs)

    monkeypatch.setattr(rank_profile.ImageDraw.ImageDraw, "text", capture)
    return labels


def test_peak_line_says_at_peak_or_how_far_below(monkeypatch):
    labels = _labels(monkeypatch)
    current = {'tier': {'id': 18, 'name': 'Diamond 1'}, 'rr': 10}
    draw_rank_profile('Player#TAG', current, {'tier': {'id': 18, 'name': 'Diamond 1'}, 'rr': 0})
    assert '  ·  at peak' in labels
    labels.clear()
    draw_rank_profile('Player#TAG', current, {'tier': {'id': 20, 'name': 'Diamond 3'}, 'rr': 0})
    assert '  ·  2 ranks below' in labels
    assert '0 RR' not in labels  # HenrikDev's peak RR is unreliable, so it is never shown


def test_rank_profile_shows_the_act_record(monkeypatch):
    labels = _labels(monkeypatch)
    mmr = {'seasonal': [{'season': {'short': 'e9a3'}, 'wins': 38, 'games': 64}]}
    draw_rank_profile('Player#TAG', {'tier': {'id': 18, 'name': 'Diamond 1'}, 'rr': 47}, {}, mmr=mmr)
    assert 'THIS ACT · 64 GAMES' in labels and '38W' in labels and '26L' in labels
    assert any('Episode 9 Act 3' in label for label in labels)


@pytest.mark.asyncio
async def test_rank_command_sends_image_with_rr_and_last_change(monkeypatch):
    interaction = SimpleNamespace(user=object(), response=SimpleNamespace(defer=AsyncMock()),
                                  followup=SimpleNamespace(send=AsyncMock()))
    current = {'tier': {'id': 16, 'name': 'Platinum 2'}, 'rr': 0, 'last_change': 22}
    peak = {'tier': {'id': 18, 'name': 'Diamond 1'}}
    api = AsyncMock(return_value={'current': current, 'peak': peak})
    icon_img = AsyncMock(return_value=None)
    renderer = Mock(return_value=BytesIO(b'png'))
    monkeypatch.setattr(player_handlers, 'draw_rank_profile', renderer)
    ctx = SimpleNamespace(
        settings=SimpleNamespace(affinity='eu'), api=SimpleNamespace(cached=api), state=SimpleNamespace(load_accounts=Mock()),
        assets=SimpleNamespace(icon_maps=AsyncMock(return_value={'tiers': {'16': 'current', '18': 'peak'}}), icon_img=icon_img),
        accounts=SimpleNamespace(resolve_player=lambda *args: ('Friend', 'EU', 'eu')))
    await player_handlers.rank_cmd(ctx, interaction)
    assert renderer.call_args.args[:3] == ('Friend#EU', current, peak)
    assert renderer.call_args.args[5] == {'current': current, 'peak': peak}
    assert icon_img.await_count == 2
    file = interaction.followup.send.await_args.kwargs['file']
    assert file.filename == 'rank.png'
    file.close()
