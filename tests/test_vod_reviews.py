"""VOD reviews on the website: YouTube links, the store, the API's permissions and validation, and the demo."""

import asyncio
import json
import shutil
import sqlite3
from datetime import date, datetime, timedelta, timezone

import pytest
from aiohttp.test_utils import TestClient, TestServer
from test_premier_site import MANAGER, ORIGIN, OUTSIDER, PLAYER, settings_for, visitor, with_odd_values

from website.demo import publish_demo
from website.premier_state import Conflict
from website.server import create_app
from website.vod_state import MIGRATIONS, VOD_DB_NAME, VodStore, youtube_id

VIDEO = "dQw4w9WgXcQ"


@pytest.fixture(scope="module")
def built_demo(tmp_path_factory):
    folder = tmp_path_factory.mktemp("vods") / "data"
    asyncio.run(publish_demo(folder, now=datetime.now(timezone.utc)))
    return folder


@pytest.fixture
def data_dir(built_demo, tmp_path):
    """A private copy of the demo data, so tests that save things don't affect each other."""
    folder = tmp_path / "data"
    shutil.copytree(built_demo, folder)
    return folder


@pytest.fixture
def static_dir(tmp_path):
    folder = tmp_path / "dist"
    folder.mkdir()
    (folder / "index.html").write_text("<!doctype html><title>app</title>")
    return folder


@pytest.mark.parametrize("link", [
    VIDEO, f"https://www.youtube.com/watch?v={VIDEO}", f"https://youtube.com/watch?feature=share&v={VIDEO}&t=42",
    f"https://m.youtube.com/watch?v={VIDEO}", f"https://youtu.be/{VIDEO}?t=10", f"youtu.be/{VIDEO}",
    f"https://www.youtube.com/shorts/{VIDEO}", f"https://www.youtube.com/live/{VIDEO}?si=x",
    f"https://www.youtube-nocookie.com/embed/{VIDEO}", f"  https://www.youtube.com/watch?v={VIDEO}  ",
])
def test_youtube_links_give_the_video_id(link):
    assert youtube_id(link) == VIDEO


@pytest.mark.parametrize("link", [
    "", "hello", "https://example.com/watch?v=dQw4w9WgXcQ", "https://www.youtube.com/watch?v=short",
    "https://www.youtube.com/channel/UCabcdefghijk", "https://youtu.be/", "javascript:alert(1)",
    "https://evil.example/youtu.be/dQw4w9WgXcQ", "https://www.youtube.com.evil.example/watch?v=dQw4w9WgXcQ",
    "https://[::1", "https://youtu.be/dQw4w9WgXc<",
])
def test_anything_else_is_not_a_youtube_video(link):
    assert youtube_id(link) is None


def fields(**changes):
    values = {"video_id": VIDEO, "title": "Jett", "description": "", "agent": "Jett", "map": "Ascent",
              "player_id": "1001", "played_on": "2026-12-01"}
    return {**values, **changes}


def test_vods_keep_revisions_and_take_their_comments_with_them(tmp_path):
    store = VodStore(tmp_path / VOD_DB_NAME)
    first = store.create_vod(fields(), "1001", "Ash")
    second = store.create_vod(fields(played_on="2026-12-05", agent="Raze"), "1002", "Bramble")
    assert [vod["id"] for vod in store.vods()] == [second, first]
    assert [vod["id"] for vod in store.vods(player_id="1001")] == [second, first]
    assert store.vods(player_id="1009") == []
    assert store.update_vod(first, fields(title="Better title"), 1) == 2
    with pytest.raises(Conflict):
        store.update_vod(first, fields(title="Stale"), 1)
    with pytest.raises(LookupError):
        store.update_vod(999, fields(), 1)
    assert store.vod(first)["title"] == "Better title"
    note = store.add_comment(first, "1002", "Bramble", "Nice", 30)
    assert store.vods(player_id="1001")[1]["comments"] == 1
    store.delete_vod(first)
    assert store.vod(first) is None and store.comment(note) is None
    with pytest.raises(LookupError):
        store.add_comment(first, "1002", "Bramble", "Too late", None)


def test_threads_stay_one_level_deep_and_deleted_comments_keep_their_replies(tmp_path):
    store = VodStore(tmp_path / VOD_DB_NAME)
    vod = store.create_vod(fields(), "1001", "Ash")
    other = store.create_vod(fields(), "1001", "Ash")
    top = store.add_comment(vod, "1002", "Bramble", "Top", 10)
    reply = store.add_comment(vod, "1001", "Ash", "Reply", None, top)
    deeper = store.add_comment(vod, "1003", "Cinder", "Reply to the reply", None, reply)
    assert store.comment(deeper)["parent_id"] == top
    with pytest.raises(LookupError):
        store.add_comment(other, "1003", "Cinder", "Wrong VOD", None, top)
    store.delete_comment(top)
    assert store.comment(top)["deleted"] == 1 and store.comment(top)["body"] == ""
    store.delete_comment(reply)
    assert store.comment(top) is not None
    store.delete_comment(deeper)  # the last reply takes the blank placeholder with it
    assert store.comments(vod) == []
    lone = store.add_comment(vod, "1002", "Bramble", "Lone", None)
    store.edit_comment(lone, "Edited", 5)
    assert store.comment(lone)["body"] == "Edited" and store.comment(lone)["edited_at"]


def test_a_vod_holds_a_bounded_number_of_comments(tmp_path, monkeypatch):
    monkeypatch.setattr("website.vod_state.MAX_COMMENTS_PER_VOD", 2)
    store = VodStore(tmp_path / VOD_DB_NAME)
    vod = store.create_vod(fields(), "1001", "Ash")
    store.add_comment(vod, "1002", "Bramble", "One", None)
    store.add_comment(vod, "1002", "Bramble", "Two", None)
    with pytest.raises(Conflict):
        store.add_comment(vod, "1002", "Bramble", "Three", None)


def test_one_member_can_only_post_so_much_at_once(tmp_path, monkeypatch):
    monkeypatch.setattr("website.vod_state.MAX_VODS_PER_DAY", 2)
    monkeypatch.setattr("website.vod_state.MAX_COMMENTS_PER_HOUR", 2)
    store = VodStore(tmp_path / VOD_DB_NAME)
    first, second = store.create_vod(fields(), "1", "Ash"), store.create_vod(fields(), "1", "Ash")
    with pytest.raises(Conflict, match="VODs in the last day"):
        store.create_vod(fields(), "1", "Ash")
    store.create_vod(fields(), "2", "Kit")  # everyone has their own allowance
    store.add_comment(first, "1", "Ash", "a", None)
    store.add_comment(second, "1", "Ash", "b", None)
    with pytest.raises(Conflict, match="notes in the last hour"):
        store.add_comment(first, "1", "Ash", "c", None)
    store.add_comment(first, "2", "Kit", "d", None)
    with sqlite3.connect(store.path) as db:
        db.execute("UPDATE vods SET created_at = '2026-01-01T00:00:00Z'")
        db.execute("UPDATE comments SET created_at = '2026-01-01T00:00:00Z'")
    store.create_vod(fields(), "1", "Ash")
    store.add_comment(first, "1", "Ash", "e", None)


def test_the_store_migrates_once(tmp_path):
    store = VodStore(tmp_path / VOD_DB_NAME)
    store.vods()
    store.vods()
    with sqlite3.connect(store.path) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == len(MIGRATIONS)


# ---------- The API ----------
def a_vod(**changes):
    body = {"url": f"https://youtu.be/{VIDEO}", "title": "  Sova   lineups ", "agent": "sova", "map": "ascent",
            "played_on": date.today().isoformat(), "description": "Line one\r\nLine two"}
    return {**body, **changes}


async def test_vods_need_sign_in_and_never_show_discord_ids(data_dir, static_dir):
    settings = settings_for(data_dir, static_dir)
    anonymous = TestClient(TestServer(create_app(settings)))
    await anonymous.start_server()
    try:
        for path in ("/api/vods", "/api/vods/1"):
            assert (await anonymous.get(path)).status == 401, path
        assert (await anonymous.post("/api/vods", json=a_vod())).status == 401
    finally:
        await anonymous.close()

    ash, _ = await visitor(settings, MANAGER)
    try:
        index = await ash.get("/api/vods")
        assert index["viewer"]["member"] and index["viewer"]["manager"] is True and index["viewer"]["csrf"] == ash.csrf
        assert len(index["vods"]) >= 7 and index["agents"] and "Ascent" in index["maps"] and index["players"]
        first = index["vods"][0]
        page = await ash.get(f"/api/vods/{first['id']}")
        mine = await ash.get(f"/api/vods?player={index['viewer']['member']}")
        assert mine["vods"] and all(vod["player"]["member"] == index["viewer"]["member"] for vod in mine["vods"])
        for body in (index, page, mine):
            text = json.dumps(body)
            for discord_id in ("1001", "1002", "1003", "1006"):
                assert f'"{discord_id}"' not in text, discord_id
        assert (await ash.client.get("/api/vods?player=nobody")).status == 404
        assert (await ash.client.get("/api/vods/999999")).status == 404
        assert (await ash.client.get("/api/vods/not-a-number")).status == 404
        assert (await ash.client.get("/api/vods/1/whatever")).status == 404
        response = await ash.client.get("/vods")
        policy = response.headers["Content-Security-Policy"]
        assert "frame-src https://www.youtube-nocookie.com" in policy and "https://i.ytimg.com" in policy
    finally:
        await ash.client.close()


async def test_the_demo_shows_a_players_vods_by_agent_with_threads(data_dir, static_dir):
    ash, _ = await visitor(settings_for(data_dir, static_dir), MANAGER)
    try:
        index = await ash.get("/api/vods")
        member = index["viewer"]["member"]
        jett = [vod for vod in (await ash.get(f"/api/vods?player={member}"))["vods"] if vod["agent"]["name"] == "Jett"]
        assert len(jett) == 4 and [vod["played_on"] for vod in jett] == sorted((vod["played_on"] for vod in jett),
                                                                             reverse=True)
        oldest = jett[-1]
        page = await ash.get(f"/api/vods/{oldest['id']}")
        assert [vod["id"] for vod in page["timeline"]] == [vod["id"] for vod in jett]
        assert page["vod"]["comments"] == 3 and page["vod"]["can_edit"] is True
        assert page["vod"]["agent"]["icon"] and page["vod"]["map"]["name"] == "Ascent"
        first = page["comments"][0]
        assert first["at"] == 94 and first["author"]["display_name"] == "Bramble" and len(first["replies"]) == 1
        assert first["can_edit"] is False and first["can_delete"] is True  # a manager may remove it
    finally:
        await ash.client.close()


async def test_members_post_vods_and_only_the_poster_player_or_a_manager_changes_them(data_dir, static_dir):
    settings = settings_for(data_dir, static_dir)
    bramble, _ = await visitor(settings, PLAYER)
    drift, _ = await visitor(settings, OUTSIDER)
    ash, _ = await visitor(settings, MANAGER)
    try:
        created = await bramble.post("/api/vods", a_vod())
        page = await bramble.get(f"/api/vods/{created['id']}")
        vod = page["vod"]
        me = (await bramble.get("/api/vods"))["viewer"]["member"]
        assert vod["video_id"] == VIDEO and vod["title"] == "Sova lineups" and vod["agent"]["name"] == "Sova"
        assert vod["map"]["name"] == "Ascent" and vod["player"]["member"] == me and vod["posted_by"]["member"] == me
        assert page["vod"]["description"] == "Line one\nLine two" and vod["can_edit"] is True

        assert (await drift.get(f"/api/vods/{created['id']}"))["vod"]["can_edit"] is False
        edit = {**a_vod(title="Mine now"), "revision": vod["revision"]}
        assert (await drift.post(f"/api/vods/{created['id']}", edit, 403))["error"] == "forbidden"
        assert (await drift.post(f"/api/vods/{created['id']}", {"delete": True}, 403))["error"] == "forbidden"
        saved = await bramble.post(f"/api/vods/{created['id']}", edit)
        assert saved["revision"] == vod["revision"] + 1
        assert (await ash.post(f"/api/vods/{created['id']}", edit, 409))["error"] == "conflict"

        # Someone else can post a VOD of Bramble, and Bramble can then change it as its player.
        other = await ash.post("/api/vods", a_vod(player=me, agent="Fade", map=""))
        other_page = await bramble.get(f"/api/vods/{other['id']}")
        assert other_page["vod"]["map"] is None and other_page["vod"]["posted_by"]["display_name"] == "Ash"
        assert other_page["vod"]["can_edit"] is True
        await bramble.post(f"/api/vods/{other['id']}", {"delete": True})
        assert (await bramble.client.get(f"/api/vods/{other['id']}")).status == 404
        await ash.post(f"/api/vods/{created['id']}", {"delete": True})
        assert (await ash.post(f"/api/vods/{created['id']}", {"delete": True}, 404))
    finally:
        for person in (bramble, drift, ash):
            await person.client.close()


@pytest.mark.parametrize("change, message", [
    ({"url": "https://example.com/video"}, "YouTube"),
    ({"url": 7}, "YouTube"),
    ({"agent": "Gandalf"}, "agent"),
    ({"map": "Narnia"}, "maps"),
    ({"player": "nobody"}, "whose VOD"),
    ({"played_on": "2019-01-01"}, "date"),
    ({"played_on": (date.today() + timedelta(days=3)).isoformat()}, "date"),
    ({"played_on": "yesterday"}, "date"),
    ({"title": "   "}, "title"),
    ({"title": "x" * 101}, "at most 100"),
    ({"description": "x" * 2001}, "at most 2000"),
])
async def test_vods_are_validated(data_dir, static_dir, change, message):
    bramble, _ = await visitor(settings_for(data_dir, static_dir), PLAYER)
    try:
        refused = await bramble.post("/api/vods", a_vod(**change), 400)
        assert refused["error"] == "invalid" and message.casefold() in refused["message"].casefold()
    finally:
        await bramble.client.close()


async def test_comments_are_timestamped_threaded_and_owned_by_their_author(data_dir, static_dir):
    settings = settings_for(data_dir, static_dir)
    bramble, _ = await visitor(settings, PLAYER)
    drift, _ = await visitor(settings, OUTSIDER)
    ash, _ = await visitor(settings, MANAGER)
    try:
        vod = (await bramble.post("/api/vods", a_vod()))["id"]
        base = f"/api/vods/{vod}/comments"
        note = (await drift.post(base, {"body": "  Dart missed here ", "at": 83}))["id"]
        reply = (await bramble.post(base, {"body": "Fixed it next round", "parent": note}))["id"]
        thread = (await ash.get(f"/api/vods/{vod}"))["comments"]
        assert thread[0]["body"] == "Dart missed here" and thread[0]["at"] == 83
        assert thread[0]["replies"][0]["id"] == reply and thread[0]["replies"][0]["at"] is None

        for bad in ({"body": ""}, {"body": "x" * 2001}, {"body": "x", "at": -1}, {"body": "x", "at": 1.5},
                    {"body": "x", "at": "1:23"}, {"body": "x", "parent": "1"}, {"body": "x", "parent": 999999}):
            response = await drift.client.post(base, json=bad, headers={"Origin": ORIGIN, "X-CSRF-Token": drift.csrf})
            assert response.status in (400, 404), bad
        assert (await drift.post("/api/vods/999999/comments", {"body": "x"}, 404))

        assert (await bramble.post(f"{base}/{note}", {"body": "Not my comment"}, 403))["error"] == "forbidden"
        assert (await bramble.post(f"{base}/{note}", {"delete": True}, 403))["error"] == "forbidden"
        await drift.post(f"{base}/{note}", {"body": "Dart missed at 1:23", "at": 83})
        edited = (await drift.get(f"/api/vods/{vod}"))["comments"][0]
        assert edited["body"] == "Dart missed at 1:23" and edited["edited_at"] and edited["can_edit"] is True

        await ash.post(f"{base}/{note}", {"delete": True})  # a manager removes it; the reply keeps it in place
        kept = (await ash.get(f"/api/vods/{vod}"))
        assert kept["comments"][0]["deleted"] is True and kept["comments"][0]["body"] == ""
        assert kept["comments"][0]["can_delete"] is False and kept["vod"]["comments"] == 1
        assert (await drift.post(f"{base}/{note}", {"body": "Back"}, 404))
        assert (await bramble.post(f"/api/vods/{vod}/comments/{reply + 1000}", {"delete": True}, 404))
        await bramble.post(f"{base}/{reply}", {"delete": True})
        assert (await ash.get(f"/api/vods/{vod}"))["comments"] == []
    finally:
        for person in (bramble, drift, ash):
            await person.client.close()


async def test_vod_changes_need_the_csrf_token_and_the_sites_origin(data_dir, static_dir):
    bramble, _ = await visitor(settings_for(data_dir, static_dir), PLAYER)
    try:
        assert (await bramble.post("/api/vods", a_vod(), 403, **{"X-CSRF-Token": "guess"}))["error"] == "bad_csrf"
        assert (await bramble.post("/api/vods", a_vod(), 403, Origin="https://evil.example"))["error"] == "bad_origin"
        response = await bramble.client.post("/api/vods", data="[1]", headers={"Origin": ORIGIN, "X-CSRF-Token": bramble.csrf})
        assert response.status == 400
    finally:
        await bramble.client.close()


@pytest.mark.parametrize(("data", "content_type"), [
    ('{"title": "\\ud800"}', "application/json"),             # half an emoji
    ("[" * 20000, "application/json"),                        # nested too deeply
    ('{"at": ' + "9" * 5000 + "}", "application/json"),       # a number too long to read
    ("{}", "application/json; charset=nonsense"),
])
async def test_unreadable_saves_are_refused_not_server_errors(data_dir, static_dir, data, content_type):
    bramble, _ = await visitor(settings_for(data_dir, static_dir), PLAYER)
    try:
        for token, status in ((bramble.csrf, 400), ("é", 403)):
            response = await bramble.client.post("/api/vods", data=data, headers={
                "Origin": ORIGIN, "X-CSRF-Token": token, "Content-Type": content_type})
            assert response.status == status
        assert (await bramble.client.get("/api/vods/²")).status == 404
    finally:
        await bramble.client.close()


async def test_malformed_vod_saves_are_refused_not_server_errors(data_dir, static_dir):
    bramble, _ = await visitor(settings_for(data_dir, static_dir), PLAYER)
    try:
        vod = (await bramble.post("/api/vods", a_vod()))["id"]
        revision = (await bramble.get(f"/api/vods/{vod}"))["vod"]["revision"]
        comment = (await bramble.post(f"/api/vods/{vod}/comments", {"body": "x", "at": 1}))["id"]
        saves = [
            ("/api/vods", a_vod(player=(await bramble.get("/api/vods"))["viewer"]["member"])),
            (f"/api/vods/{vod}", {**a_vod(), "revision": revision}),
            (f"/api/vods/{vod}/comments", {"body": "x", "at": 1, "parent": comment}),
            (f"/api/vods/{vod}/comments/{comment}", {"body": "y", "at": 2}),
        ]
        crashed = []
        for path, valid in saves:
            for where, body in with_odd_values(valid):
                response = await bramble.client.post(path, json=body,
                                                     headers={"Origin": ORIGIN, "X-CSRF-Token": bramble.csrf})
                if response.status >= 500:
                    crashed.append((path, where, body))
        assert not crashed
    finally:
        await bramble.client.close()
