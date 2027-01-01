"""The library as the phone holds it, and Offline Mode on the connection
(docs/offline.md): no GTK widgets, no server."""
import json

import pytest
from phosh_toolkit.http import HttpError
from phosh_toolkit.router import OFFLINE

from conftest import run_until
from nauta import connection, keyring, offline_extras, settings
from nauta.demo import PASSWORD
from nauta.offline_store import ALBUM, LIKED, LIKED_ID, PLAYLIST, Store
from nauta.stored import Stored


def song(n, album="al1", artist="ar1", **more):
    return {"id": f"s{n}", "title": f"Song {n}", "album": f"Album {album}",
            "albumId": album, "artist": f"Artist {artist}", "artistId": artist,
            "track": n, "discNumber": 1, "duration": 100, "size": 10,
            "suffix": "mp3", "coverArt": f"cv-{album}", **more}


@pytest.fixture
def phone(tmp_path):
    """An album, a playlist (with a song of another album and a song that
    is not downloaded yet) and Liked Songs."""
    store = Store(tmp_path)
    album = {"id": "al1", "name": "Album al1", "artist": "Artist ar1",
             "artistId": "ar1", "coverArt": "cv-al1",
             "song": [song(1), song(2)]}
    store.set_collection(ALBUM, "al1", "Album al1", album["song"], snapshot=album)
    playlist = {"id": "pl1", "name": "Road", "songCount": 3, "duration": 300,
                "entry": [song(2), song(3, "al2", "ar2"), song(4, "al2", "ar2")]}
    store.set_collection(PLAYLIST, "pl1", "Road", playlist["entry"],
                         snapshot=playlist)
    liked = {"song": [song(3, "al2", "ar2"), song(1)],
             "album": [], "artist": []}
    store.set_collection(LIKED, LIKED_ID, "Liked Songs", liked["song"],
                         snapshot=liked)
    for song_id in ("s1", "s2", "s3"):      # s4 is still on its way
        store.finish(song_id)
    extras = offline_extras.Extras(None, store)
    return Stored(store, extras)


def test_albums_and_artists_are_what_the_downloads_make_up(phone):
    assert [a["name"] for a in phone.albums()] == ["Album al1", "Album al2"]
    assert [(a["name"], a["albumCount"]) for a in phone.artists()] == [
        ("Artist ar1", 1), ("Artist ar2", 1)]
    # An album only a playlist brought: the songs of it on the phone.
    album = phone.album("al2")
    assert [s["id"] for s in album["song"]] == ["s3"]
    assert phone.artist("ar2")["album"][0]["id"] == "al2"
    # The downloaded album as it was, also with songs not on the phone.
    assert [s["id"] for s in phone.album("al1")["song"]] == ["s1", "s2"]
    with pytest.raises(HttpError):
        phone.album("al9")


def test_playlists_and_liked_songs(phone):
    assert [(p["id"], p["songCount"]) for p in phone.playlists()] == [("pl1", 3)]
    # The page as it was: the song that is not downloaded yet is there.
    assert [s["id"] for s in phone.playlist("pl1")["entry"]] == ["s2", "s3", "s4"]
    # Liked Songs: only what is on the phone, in the collection's order.
    assert [s["id"] for s in phone.starred()["song"]] == ["s3", "s1"]
    phone.liked = lambda downloaded: {"s2", "al2"}
    found = phone.starred()
    assert [s["id"] for s in found["song"]] == ["s2"]
    assert [a["id"] for a in found["album"]] == ["al2"]


def test_liked_songs_without_the_servers_list_has_the_later_likes(phone):
    """What the collection held when it was downloaded, with what was liked
    and unliked since (#166)."""
    phone.liked = lambda downloaded: downloaded - {"s3"} | {"s2", "ar2"}
    found = phone.starred()
    assert [s["id"] for s in found["song"]] == ["s1", "s2"]
    assert [a["id"] for a in found["artist"]] == ["ar2"]


def test_search_looks_at_title_artist_and_album(phone):
    found = phone.search("album al2")
    assert [s["id"] for s in found["song"]] == ["s3"]        # s4 is not here
    assert [a["id"] for a in found["album"]] == ["al2"]
    assert phone.search("ar1 song 2")["song"][0]["id"] == "s2"
    assert phone.search("nothing like it") == {"artist": [], "album": [], "song": []}


def test_changes_are_read_again_after_invalidate(phone):
    assert len(phone.index().songs) == 3
    phone.store.finish("s4")
    assert len(phone.index().songs) == 3        # the index is kept
    phone.invalidate()
    assert len(phone.index().songs) == 4


def test_lyrics_and_covers_saved_with_the_songs(phone):
    extras = phone.extras
    # Not saved: an error the page can show, not "no lyrics".
    with pytest.raises(HttpError):
        phone.lyrics("s1")
    extras.lyrics_path("s1").parent.mkdir(parents=True)
    extras.lyrics_path("s1").write_text(json.dumps([{"line": []}]))
    extras.lyrics_path("s2").write_text("")     # the server had none
    assert phone.lyrics("s1") == [{"line": []}] and phone.lyrics("s2") == []
    with pytest.raises(HttpError):
        phone.cover("cv-al1", 100)
    extras.cover_path("cv-al1").parent.mkdir(parents=True)
    extras.cover_path("cv-al1").write_bytes(b"png")
    assert phone.cover("cv-al1", 100) == b"png"


def test_offline_mode_sends_nothing_and_is_kept(demo, monkeypatch):
    from phosh_toolkit import router
    monkeypatch.setattr(router.network, "current_ssids", lambda: None)
    store = settings.Store()
    account = store.load()
    account.remote_url, account.user_name = demo.url, "robin"
    account.offline_mode = True
    store.save(account)
    keyring.store(keyring.PASSWORD, PASSWORD)
    conn = connection.Connection(store, watch=False)
    assert conn.state == OFFLINE and conn.quiet
    answers = []
    conn.call(lambda: demo.requests.append("called"), lambda r, e: answers.append(e))
    conn.resolve(answers.append)
    run_until(lambda: len(answers) == 2)
    assert all(e.kind == "network" for e in answers)
    with pytest.raises(HttpError):
        conn.forward("/rest/stream")
    assert demo.requests == []

    # Turning it off looks for the route again.
    conn.set_quiet(False)
    run_until(lambda: conn.state != OFFLINE and conn.state != "connecting", 15)
    assert demo.requests


def test_offline_mode_begun_during_a_route_search_keeps_the_route_away(demo, monkeypatch):
    from phosh_toolkit import router
    monkeypatch.setattr(router.network, "current_ssids", lambda: None)
    store = settings.Store()
    account = store.load()
    account.remote_url, account.user_name = demo.url, "robin"
    store.save(account)
    keyring.store(keyring.PASSWORD, PASSWORD)
    conn = connection.Connection(store, watch=False)
    run_until(lambda: not conn.starting)
    states, answers, called = [], [], []
    conn.connect("state-changed", lambda c: states.append(c.state))
    # A call waits for the route search; Offline Mode begins meanwhile.
    conn.call(lambda: called.append(1), lambda r, e: answers.append(e))
    conn.set_quiet(True)
    run_until(lambda: answers)
    assert answers[0] is not None and answers[0].kind == "network"
    assert not called
    assert conn.base_url == "" and conn.api.base_url == ""
    assert conn.state == OFFLINE and states[-1] == OFFLINE
    # Later calls are refused too, never answered with nothing.
    conn.call(lambda: called.append(2), lambda r, e: answers.append(e))
    conn.resolve(answers.append)
    run_until(lambda: len(answers) == 3)
    assert all(e is not None for e in answers) and not called


def test_offline_mode_begun_while_offline_is_announced(demo, monkeypatch):
    store = settings.Store()
    account = store.load()
    account.remote_url, account.user_name = demo.url, "robin"
    store.save(account)
    keyring.store(keyring.PASSWORD, PASSWORD)
    conn = connection.Connection(store, watch=False)
    conn._set_state(OFFLINE)       # no address answered
    told = []
    conn.connect("state-changed", lambda c: told.append(c.quiet))
    conn.set_quiet(True)
    assert told == [True]


def test_an_index_built_while_the_downloads_change_is_not_kept(phone, monkeypatch):
    from nauta import stored
    real = stored.Index

    def changing(store, local=None):
        index = real(store, local)
        phone.store.finish("s4")
        phone.invalidate()      # the main loop, while the worker built it
        return index
    monkeypatch.setattr(stored, "Index", changing)
    assert len(phone.index().songs) == 3
    monkeypatch.setattr(stored, "Index", real)
    assert len(phone.index().songs) == 4


def test_go_to_artist_works_for_a_guest_on_another_album(tmp_path):
    store = Store(tmp_path)
    songs = [song(1, "al5", "ar5"), song(2, "al5", "ar9")]
    album = {"id": "al5", "name": "Album al5", "artist": "Artist ar5",
             "artistId": "ar5", "song": songs}
    store.set_collection(ALBUM, "al5", "Album al5", songs, snapshot=album)
    for song_id in ("s1", "s2"):
        store.finish(song_id)
    phone = Stored(store, offline_extras.Extras(None, store))
    # Listed are the album artists, as on the server.
    assert [a["id"] for a in phone.artists()] == ["ar5"]
    guest = phone.artist("ar9")
    assert guest["name"] == "Artist ar9"
    assert [a["id"] for a in guest["album"]] == ["al5"]


def test_covers_from_the_phone_are_cached_apart(monkeypatch):
    """The phone's one size of a cover never stands in for the server's
    sizes once online."""
    from types import SimpleNamespace

    from nauta.images import Covers
    conn = SimpleNamespace(state=OFFLINE)
    covers = Covers(conn)
    offline_path = covers.path("cv-al1", 300)
    conn.state = "local"
    assert covers.path("cv-al1", 300) != offline_path
