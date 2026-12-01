from types import SimpleNamespace

from services.accounts import AccountService


def test_resolve_player_reads_typed_ids_then_the_member_then_the_caller():
    accounts = AccountService(load_accounts=lambda: {"1": {"name": "Caller", "tag": "EU", "region": "eu"},
                                                     "2": {"name": "Member", "tag": "NA"}})
    caller, member = SimpleNamespace(id=1), SimpleNamespace(id=2)

    assert accounts.resolve_player(caller, None, "Typed#TAG", "", "na") == ("Typed", "TAG", "na")
    assert accounts.resolve_player(caller, None, "Typed", "", "") is None
    assert accounts.resolve_player(caller, member, "", "", "") == ("Member", "NA", "")
    assert accounts.resolve_player(caller, None, "", "", "") == ("Caller", "EU", "eu")
    assert accounts.resolve_player(SimpleNamespace(id=3), None, "", "", "") is None
