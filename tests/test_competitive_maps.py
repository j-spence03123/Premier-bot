from types import SimpleNamespace

from services.playbook_cards import PlaybookCards


async def test_map_menu_excludes_rotated_maps_but_saved_entries_remain_accessible():
    cards = PlaybookCards(playbook_service=SimpleNamespace(list=lambda: [{"map": "Ascent"}]), assets=SimpleNamespace(),
                          competitive_maps=("Haven", "Bind", "haven"))

    maps = await cards.menu_maps()

    assert maps == ["Bind", "Haven"]
    assert cards.find_map(maps, "ASCENT") == "Ascent"
    assert cards.find_map(maps, "The Range") is None


async def test_diagram_prefers_the_uploaded_image_and_skips_strategies_without_markers(tmp_path):
    image = tmp_path / "upload.webp"
    image.write_bytes(b"img")
    cards = PlaybookCards(playbook_service=SimpleNamespace(image_path=lambda asset: tmp_path / asset),
                          assets=SimpleNamespace(), competitive_maps=())

    uploaded = await cards.diagram_file({"diagram": {"image_asset": "upload.webp"}})
    assert uploaded.filename == "playbook-map.webp"
    uploaded.close()
    assert await cards.diagram_file({"map": "Haven", "diagram": {"markers": []}}) is None
