"""Look up the Riot account a command is about."""

from utils.riot_id import split_riot_id


class AccountService:
    """Resolves typed Riot IDs, mentioned members and the caller to a registered account."""

    def __init__(self, *, load_accounts):
        self.load_accounts = load_accounts

    def resolve_player(self, caller, member, name, tag, region):
        """(name, tag, region) from typed input, a selected member, or the caller's account; None if incomplete."""
        if name and not tag and "#" in name:
            parts = split_riot_id(name)
            if parts:
                name, tag = parts
        if name and tag:
            return name, tag, region
        if name or tag:
            return None
        account = self.load_accounts().get(str((member or caller).id))
        if not account:
            return None
        return account["name"], account["tag"], region or account.get("region", "")
