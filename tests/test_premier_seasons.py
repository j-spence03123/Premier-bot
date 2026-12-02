from utils.premier_seasons import extract_premier_seasons


def test_a_list_comes_back_newest_first_without_duplicates():
    data = [{"id": "s1", "name": "Ignition"}, {"season_id": "s2", "short": "V25A2"}, {"id": "s1", "name": "again"}]
    assert extract_premier_seasons(data) == [{"id": "s2", "name": "V25A2"}, {"id": "s1", "name": "Ignition"}]


def test_seasons_can_be_wrapped_keyed_or_nested():
    assert extract_premier_seasons({"seasons": [{"season": {"id": "s3", "short": "E9"}}]}) == [{"id": "s3", "name": "E9"}]
    assert extract_premier_seasons({"data": {"s4": {"label": "Act 4"}}}) == [{"id": "s4", "name": "Act 4"}]
    assert extract_premier_seasons({"id": "s5"}) == [{"id": "s5", "name": "s5"}]


def test_unreadable_responses_give_no_seasons():
    assert extract_premier_seasons(None) == []
    assert extract_premier_seasons("error") == []
    assert extract_premier_seasons([1, {"name": "no id"}]) == []
