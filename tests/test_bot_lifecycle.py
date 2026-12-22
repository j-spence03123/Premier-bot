from app import build_app
from bot import BotClient


async def test_setup_starts_cogs_and_tasks_on_a_shared_session_and_close_stops_them(settings):
    client = BotClient(build_app(settings))
    await client.setup_hook()
    try:
        assert len(client.cogs) == 6
        assert [task.get_name() for task in client._background_tasks] == [
            "queue-reminders", "match-feed", "bet-pings", "weekly-recap", "site-sync"]
        assert client.app.http_session is client.http_session
        assert client.app.assets.session is client.http_session
    finally:
        await client.close()
    assert client.http_session.closed
    assert all(task.done() for task in client._background_tasks)
