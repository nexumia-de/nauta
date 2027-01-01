"""What is done offline is kept and sent later (docs/outbox.md): the file
and its rules without a network, then the sender against the demo server
with the route switched off and on."""
import json

import pytest
from phosh_toolkit import router
from phosh_toolkit.http import NETWORK, SERVER, HttpError
from phosh_toolkit.route import REMOTE

from conftest import run_until
from nauta import connection, keyring, outbox, outbox_sender, settings
from nauta.api import SubsonicError
from nauta.demo import PASSWORD
from nauta.favourites import Favourites
from nauta.outbox import Outbox, apply, newer
from nauta.outbox_sender import Sender

PLAYLIST_ID = "pl-commute"


def songs_of(demo, count):
    return demo.library["songs"][:count]


# --- the file, no network ---------------------------------------------------


def test_the_last_like_of_an_item_wins(tmp_path):
    box = Outbox(tmp_path / "outbox.json")
    box.star("song", "a", True)
    box.star("song", "b", True)
    box.star("song", "a", False)
    assert [(e["item"], e["liked"]) for e in box.entries] == [("b", True), ("a", False)]
    # One that is being sent stays, the newer one comes after it.
    sending = box.entries[0]
    box.begin([sending])
    box.star("song", "b", False)
    assert [(e["item"], e["liked"]) for e in box.entries] == [
        ("b", True), ("a", False), ("b", False)]


def test_plays_go_in_batches_in_order_and_stop_at_other_entries(tmp_path):
    box = Outbox(tmp_path / "outbox.json")
    for n in range(120):
        box.play(f"s{n}", at=1000 + n)
    box.star("song", "x", True)
    box.play("last", at=5)
    sizes = []
    while (step := box.step()) is not None:
        kind, entries = step
        sizes.append((kind, len(entries)))
        box.finish(entries)
    assert sizes == [("play", 50), ("play", 50), ("play", 20), ("star", 1), ("play", 1)]


def test_it_survives_a_restart_and_a_broken_file(tmp_path):
    path = tmp_path / "outbox.json"
    box = Outbox(path)
    box.play("s1", at=7)
    box.create_playlist("New", [{"id": "s1"}])
    again = Outbox(path)
    assert again.entries == box.entries
    again.play("s2", at=8)
    assert again.entries[-1]["n"] > again.entries[0]["n"]
    path.write_text("{not json")
    broken = Outbox(path)
    assert broken.entries == []
    assert path.with_suffix(".bad").exists()


def test_a_file_that_cant_be_written_keeps_the_entries_in_memory(tmp_path):
    (tmp_path / "full").write_text("")
    box = Outbox(tmp_path / "full" / "outbox.json")     # its folder can't be made
    box.play("s1", at=7)
    assert [e["song"] for e in box.entries] == ["s1"]


def test_playlist_edits_join_and_apply(tmp_path):
    box = Outbox(tmp_path / "outbox.json")
    playlist = {"id": "p", "name": "Mix", "changed": "2026-11-01T12:00:00Z"}
    songs = [{"id": "a"}, {"id": "b"}, {"id": "c"}]
    box.edit_playlist(playlist, {"op": "remove", "index": 0, "song": "a"})
    box.edit_playlist(playlist, {"op": "add", "songs": [{"id": "d"}]})
    box.edit_playlist(playlist, {"op": "order", "songs": ["d", "b", "c"]})
    box.edit_playlist(playlist, {"op": "rename", "name": "Mix 2"})
    assert len(box.entries) == 1 and box.holds_playlist("p")
    assert box.entries[0]["base"] == "2026-11-01T12:00:00Z"
    name, edited = box.edited(playlist, songs)
    assert name == "Mix 2" and [s["id"] for s in edited] == ["d", "b", "c"]
    # An entry that is being sent takes no more; the next one needs no check.
    box.begin(box.entries)
    box.edit_playlist(playlist, {"op": "add", "songs": [{"id": "e"}]})
    assert len(box.entries) == 2 and box.entries[1]["base"] is None
    # A song that is not where the edit expects it is found by its id.
    assert apply({"op": "remove", "index": 0, "song": "c"}, "", songs)[1] == songs[:2]
    # Undo of a removal puts the song back at its index, or at the end.
    assert apply({"op": "insert", "index": 1, "song": {"id": "x"}}, "",
                 songs)[1] == [songs[0], {"id": "x"}] + songs[1:]
    assert apply({"op": "insert", "index": 9, "song": {"id": "x"}}, "",
                 songs)[1] == songs + [{"id": "x"}]


def test_newer_compares_times_not_text():
    assert newer("2026-11-01T12:00:01.123456789Z", "2026-11-01T12:00:00Z")
    assert not newer("2026-11-01T12:00:00.5Z", "2026-11-01T12:00:00.5Z")
    assert not newer("2026-11-01T12:00:00Z", "2026-11-01T14:00:00+02:00")
    assert not newer("", "2026-11-01T12:00:00Z") and not newer("x", "")
    assert newer("later", "earlier")        # not a time: any difference counts
    # One with a zone, one without: they can't be compared, the text can.
    assert newer("2026-11-01T12:00:01Z", "2026-11-01T12:00:00")


# --- the sender against the demo server -------------------------------------


@pytest.fixture
def conn(demo, monkeypatch):
    monkeypatch.setattr(router.network, "current_ssids", lambda: None)
    store = settings.Store()
    account = store.load()
    account.remote_url, account.user_name = demo.url, "robin"
    store.save(account)
    keyring.store(keyring.PASSWORD, PASSWORD)
    c = connection.Connection(store, watch=False)
    done = []
    c.resolve(lambda error: done.append(error))
    run_until(lambda: done, 10)
    assert done == [None]
    return c


@pytest.fixture
def sender(conn, tmp_path):
    s = Sender(conn, Outbox(tmp_path / "outbox.json"))
    s.problems = []
    s.connect("problem", lambda _, message: s.problems.append(message))
    yield s
    s.close()


def go_offline(conn):
    conn._set_state(router.OFFLINE)


def go_online(conn):
    conn._set_state(REMOTE)


def test_plays_made_offline_are_sent_in_batches_with_their_time(conn, sender, demo):
    go_offline(conn)
    songs = songs_of(demo, 5)
    for n in range(120):
        sender.outbox.play(songs[n % 5]["id"], at=1_000_000 + n)
    sender.flush()
    assert demo.plays == []
    go_online(conn)
    run_until(lambda: len(demo.plays) == 120 and not sender.outbox.entries, 15)
    assert demo.plays == [(songs[n % 5]["id"], 1_000_000 + n) for n in range(120)]
    sends = [r for r in demo.requests if r[1].endswith("/scrobble")]
    assert len(sends) == 3
    assert sender.outbox.entries == []
    assert json.loads(sender.outbox.path.read_text())["entries"] == []
    # Only submissions: no "now playing" for old plays.
    assert all(submission for _, submission in demo.scrobbles)


def test_a_play_while_connected_goes_at_once(sender, demo):
    song = songs_of(demo, 1)[0]["id"]
    sender.play(song)
    run_until(lambda: demo.plays and not sender.outbox.entries, 10)
    assert demo.plays[0][0] == song and demo.plays[0][1] > 1_700_000_000_000
    assert sender.outbox.entries == []


def test_a_failed_send_keeps_the_play_and_tries_again(conn, sender, demo, monkeypatch):
    calls = []
    real = conn.api.scrobble_many

    def flaky(plays):
        calls.append(plays)
        if len(calls) == 1:
            raise HttpError(NETWORK, "gone")
        real(plays)
    monkeypatch.setattr(conn.api, "scrobble_many", flaky)
    monkeypatch.setattr(outbox_sender, "FIRST_RETRY", 1)
    sender._delay = 1
    song = songs_of(demo, 1)[0]["id"]
    sender.play(song)
    run_until(lambda: len(calls) == 1, 10)
    assert [e["song"] for e in sender.outbox.entries] == [song]
    run_until(lambda: demo.plays and not sender.outbox.entries, 15)
    assert len(calls) == 2 and sender.outbox.entries == []


def test_one_refused_play_does_not_hold_back_the_others(conn, sender, demo, monkeypatch):
    real = conn.api.scrobble_many

    def picky(plays):
        if any(i == "unknown" for i, _ in plays):
            raise SubsonicError(SERVER, "Song not found")
        real(plays)
    monkeypatch.setattr(conn.api, "scrobble_many", picky)
    go_offline(conn)
    good = songs_of(demo, 2)
    for song_id in (good[0]["id"], "unknown", good[1]["id"]):
        sender.outbox.play(song_id, at=1)
    go_online(conn)
    run_until(lambda: len(demo.plays) == 2, 15)
    run_until(lambda: not sender.outbox.entries, 5)
    assert [i for i, _ in demo.plays] == [good[0]["id"], good[1]["id"]]


def test_after_the_refused_play_the_others_go_in_batches_again(conn, sender, demo,
                                                               monkeypatch):
    real, calls = conn.api.scrobble_many, []

    def picky(plays):
        calls.append(len(plays))
        if any(i == "unknown" for i, _ in plays):
            raise SubsonicError(SERVER, "Song not found")
        real(plays)
    monkeypatch.setattr(conn.api, "scrobble_many", picky)
    go_offline(conn)
    song = songs_of(demo, 1)[0]["id"]
    sender.outbox.play("unknown", at=1)
    for n in range(60):
        sender.outbox.play(song, at=2 + n)
    go_online(conn)
    run_until(lambda: not sender.outbox.entries, 15)
    assert calls == [50, 1, 50, 10] and len(demo.plays) == 60


def test_an_answer_that_is_not_from_the_server_keeps_the_plays(conn, sender, demo,
                                                              monkeypatch):
    # A Wi-Fi login page or a proxy answering 200 with HTML.
    calls = []

    def portal(plays):
        calls.append(plays)
        raise HttpError(SERVER, "This is not a Subsonic server")
    monkeypatch.setattr(conn.api, "scrobble_many", portal)
    go_offline(conn)
    for song in songs_of(demo, 3):
        sender.outbox.play(song["id"], at=1)
    go_online(conn)
    run_until(lambda: sender._timer, 10)       # tried again later
    assert len(calls) == 1 and len(sender.outbox.entries) == 3


def test_likes_made_offline_keep_the_last_action(conn, sender, demo):
    favourites = Favourites(conn)
    favourites.attach(sender)
    saved = []
    favourites.connect("saved", lambda f, item_id: saved.append(item_id))
    a, b = (s["id"] for s in songs_of(demo, 2))
    demo.starred.clear()
    go_offline(conn)
    favourites.set_liked("song", {"id": a}, True)
    favourites.set_liked("song", {"id": b}, True)
    favourites.set_liked("song", {"id": a}, False)
    assert favourites.ids == {b} and demo.starred == set()
    assert [(e["item"], e["liked"]) for e in sender.outbox.entries] == [
        (b, True), (a, False)]
    go_online(conn)
    run_until(lambda: not sender.outbox.entries, 10)
    assert demo.starred == {b} and saved == [b, a]
    stars = [r for r in demo.requests if r[1].endswith(("/star", "/unstar"))]
    assert [r[1].rsplit("/", 1)[1] for r in stars] == ["star", "unstar"]


def restarted(conn, sender):
    """The likes as after a restart: the outbox read from its file."""
    again = Sender(conn, Outbox(sender.outbox.path))
    favourites = Favourites(conn)
    favourites.attach(again)
    return favourites, again


def test_waiting_likes_are_shown_after_a_restart(conn, sender):
    go_offline(conn)
    favourites = Favourites(conn)
    favourites.attach(sender)
    favourites.set_liked("song", {"id": "a"}, True)
    # Liked says the page data on the phone; the unlike is newer.
    old = {"id": "b", "starred": "2026-12-01T10:00:00Z"}
    favourites.set_liked("song", old, False)
    assert not favourites.liked(old)
    favourites, again = restarted(conn, sender)
    assert not favourites.loaded
    assert favourites.liked({"id": "a"}) and not favourites.liked(old)
    assert favourites.current({"b", "c"}) == {"a", "c"}
    # Liked again, the unlike no longer counts.
    favourites.set_liked("song", old, True)
    assert favourites.liked(old) and favourites.current({"c"}) == {"a", "b", "c"}
    again.close()


def test_the_servers_list_keeps_likes_still_waiting(conn, sender, demo):
    a, b = (s["id"] for s in songs_of(demo, 2))
    demo.starred.clear()
    demo.starred.add(b)
    go_offline(conn)
    sender.outbox.star("song", a, True)
    sender.outbox.star("song", b, False)
    favourites, again = restarted(conn, sender)
    answer = conn.api.starred
    held = []
    conn.call = lambda fn, done, *args: held.append(done)
    favourites.load()
    held[0](answer(), None)
    assert favourites.loaded and favourites.ids == {a}
    again.close()


def test_a_like_sent_while_the_list_is_read_stays(conn, sender, demo, monkeypatch):
    """At a start with the server there both requests run side by side: the
    list may be from before the like, its answer come after it."""
    song = songs_of(demo, 1)[0]["id"]
    demo.starred.clear()
    before = conn.api.starred()
    sender.outbox.star("song", song, True)
    favourites = Favourites(conn)
    favourites.attach(sender)
    held = held_calls(conn, monkeypatch)
    favourites.load()
    sender.flush()
    held[1](None, None)                       # the like is on the server
    assert sender.outbox.entries == []
    held[0](before, None)
    assert favourites.ids == {song}
    # The next list is newer than that like: unliked elsewhere since.
    favourites.load()
    held[2](before, None)
    assert favourites.ids == set()


@pytest.mark.parametrize("error", [None, HttpError(NETWORK, "Connection lost")])
def test_a_like_on_its_way_stays_when_the_list_comes(conn, sender, monkeypatch, error):
    """The list is there before the like's answer, which takes it or sends
    it to the outbox."""
    favourites = Favourites(conn)
    favourites.attach(sender)
    held = held_calls(conn, monkeypatch)
    favourites.load()
    favourites.set_liked("song", {"id": "a"}, True)
    before = {"song": [], "album": [], "artist": []}
    held[0](before, None)
    assert favourites.ids == {"a"}
    held[1](None, error)
    assert favourites.ids == {"a"}
    assert sender.outbox.waiting_stars() == ({"a": True} if error else {})


def test_a_refused_unlike_shows_the_like_again(conn, sender, monkeypatch):
    old = {"id": "b", "starred": "2026-12-01T10:00:00Z"}
    favourites = Favourites(conn)
    favourites.attach(sender)
    held = held_calls(conn, monkeypatch)
    favourites.set_liked("song", old, False)
    assert not favourites.liked(old)
    held[0](None, SubsonicError(SERVER, "No"))
    assert favourites.liked(old) and favourites.current({"b"}) == {"b"}


def test_the_next_accounts_likes_start_empty(conn, sender, tmp_path):
    go_offline(conn)
    favourites = Favourites(conn)
    favourites.attach(sender)
    favourites.set_liked("song", {"id": "a"}, True)
    favourites.loaded = True
    other = Sender(conn, Outbox(tmp_path / "other" / "outbox.json"))
    favourites.attach(other)
    assert favourites.ids == set() and not favourites.loaded
    other.close()


def test_a_like_the_server_refuses_is_undone(conn, sender, demo, monkeypatch):
    favourites = Favourites(conn)
    favourites.attach(sender)
    monkeypatch.setattr(conn.api, "star", lambda **kw: (_ for _ in ()).throw(
        SubsonicError(SERVER, "Song not found")))
    go_offline(conn)
    favourites.set_liked("song", {"id": "gone"}, True)
    assert "gone" in favourites.ids
    refused = []
    sender.connect("star-refused", lambda s, *args: refused.append(args))
    go_online(conn)
    run_until(lambda: refused, 10)
    assert "gone" not in favourites.ids and sender.outbox.entries == []


def test_a_like_while_the_server_is_gone_is_kept(conn, sender, demo):
    favourites = Favourites(conn)
    favourites.attach(sender)
    song = songs_of(demo, 1)[0]["id"]
    demo.stop()
    errors = []
    favourites.set_liked("song", {"id": song}, True, errors.append)
    run_until(lambda: errors, 20)
    assert errors == [None] and song in favourites.ids
    assert [e["item"] for e in sender.outbox.entries] == [song]


def held_calls(conn, monkeypatch):
    """conn.call keeps (work, answer) instead of running them."""
    held = []
    monkeypatch.setattr(conn, "call", lambda fn, done, *args: held.append(done))
    return held


def test_a_later_like_wins_over_a_direct_one_that_got_lost(conn, sender, monkeypatch):
    favourites = Favourites(conn)
    favourites.attach(sender)
    held = held_calls(conn, monkeypatch)
    favourites.set_liked("song", {"id": "a"}, True)       # on its way
    go_offline(conn)
    favourites.set_liked("song", {"id": "a"}, False)      # kept
    held[0](None, HttpError(NETWORK, "Connection lost"))
    assert [(e["item"], e["liked"]) for e in sender.outbox.entries] == [("a", False)]
    assert "a" not in favourites.ids


@pytest.mark.parametrize("error", [None, HttpError(NETWORK, "Connection lost")])
def test_a_like_while_one_is_on_its_way_waits_for_it(conn, sender, monkeypatch, error):
    favourites = Favourites(conn)
    favourites.attach(sender)
    held = held_calls(conn, monkeypatch)
    favourites.set_liked("song", {"id": "a"}, True)       # on its way
    favourites.set_liked("song", {"id": "a"}, False)      # kept, not sent beside it
    assert len(held) == 1
    assert [(e["item"], e["liked"]) for e in sender.outbox.entries] == [("a", False)]
    held[0](None, error)
    # Whatever the first answer, the unlike is what is sent next.
    assert [(e["item"], e["liked"]) for e in sender.outbox.entries] == [("a", False)]
    assert len(held) == 2 and "a" not in favourites.ids


def test_a_direct_edit_that_got_lost_stays_before_the_kept_ones(conn, sender, demo,
                                                              monkeypatch):
    before = playlist(demo)
    first = {"op": "remove", "index": 0, "song": before["entry"][0]["id"]}
    second = {"op": "remove", "index": 0, "song": before["entry"][1]["id"]}
    held = held_calls(conn, monkeypatch)
    sender.edit_playlist(before, first, lambda *_: None)   # on its way
    go_offline(conn)
    sender.edit_playlist(before, second, lambda *_: None)  # kept
    held[0](None, HttpError(NETWORK, "Connection lost"))
    (entry,) = sender.outbox.entries
    assert entry["ops"] == [first, second] and entry["base"] == before["changed"]


@pytest.mark.parametrize("lost", [False, True])
def test_an_edit_while_a_direct_one_is_on_its_way_waits_for_it(conn, sender, demo,
                                                             monkeypatch, lost):
    before = playlist(demo)
    first = {"op": "rename", "name": "A"}
    second = {"op": "rename", "name": "B"}
    held = held_calls(conn, monkeypatch)
    sender.edit_playlist(before, first, lambda *_: None)   # on its way
    sender.edit_playlist(before, second, lambda *_: None)  # kept, not sent beside it
    assert len(held) == 1
    (entry,) = sender.outbox.entries
    # It follows our own edit: the server's new `changed` is no conflict.
    assert entry["ops"] == [second] and entry["base"] is None
    held[0](None, HttpError(NETWORK, "Connection lost") if lost else None)
    (entry,) = sender.outbox.entries
    if lost:
        assert entry["ops"] == [first, second] and entry["base"] == before["changed"]
    else:
        assert entry["ops"] == [second] and entry["base"] is None
    assert entry["name"] == "B" and len(held) == 2      # now it is sent


def test_an_edit_behind_one_on_its_way_is_not_reported_as_kept_for_later(
        conn, sender, demo, monkeypatch):
    before = playlist(demo)
    held = held_calls(conn, monkeypatch)
    answers = []
    sender.edit_playlist(before, {"op": "rename", "name": "A"},
                         lambda *a: answers.append(a))     # on its way
    sender.edit_playlist(before, {"op": "rename", "name": "B"},
                         lambda *a: answers.append(a))     # online: behind it
    assert answers == [(None, outbox_sender.BEHIND)]
    assert answers[0][1] is not True
    go_offline(conn)
    sender.edit_playlist(before, {"op": "rename", "name": "C"},
                         lambda *a: answers.append(a))     # really kept
    assert answers[1] == (None, True)


def playlist(demo):
    return demo._playlist(demo._find_playlist(PLAYLIST_ID), True)


def test_playlist_edits_made_offline_are_sent_in_order(conn, sender, demo):
    before = playlist(demo)
    start = [e["id"] for e in before["entry"]]
    extra = next(s for s in demo.library["songs"] if s["id"] not in start)
    go_offline(conn)
    done = []
    for op in ({"op": "remove", "index": 0, "song": start[0]},
               {"op": "add", "songs": [extra]},
               {"op": "order", "songs": [extra["id"]] + start[1:]},
               {"op": "rename", "name": "Offline Mix"}):
        sender.edit_playlist(before, op, lambda error, queued: done.append((error, queued)))
    assert done == [(None, True)] * 4 and len(sender.outbox.entries) == 1
    assert demo._find_playlist(PLAYLIST_ID)["entries"] == start
    go_online(conn)
    run_until(lambda: not sender.outbox.entries, 10)
    server = demo._find_playlist(PLAYLIST_ID)
    assert server["entries"] == [extra["id"]] + start[1:] and server["name"] == "Offline Mix"
    assert sender.problems == []


def test_moved_rows_neither_add_nor_remove_songs():
    """The order of the page, on the songs that are there now (#186)."""
    def moved(now, order):
        return "".join(s["id"] for s in apply(
            {"op": "reorder", "songs": list(order)}, "", [{"id": i} for i in now])[1])
    assert moved("abcd", "dabc") == "dabc"
    assert moved("bcd", "adbc") == "dbc"            # a was taken out
    assert moved("abcdx", "dabc") == "dabcx"        # x was added
    assert moved("xabcd", "dabc") == "xdabc"        # x was put back
    assert moved("xabyc", "cabd") == "xcayb"
    assert moved("aba", "aab") == "aab"             # one song twice
    assert moved("ba", "aab") == "ab"               # once by now
    assert moved("", "ab") == ""


def test_a_moved_row_keeps_what_others_did_to_the_playlist(conn, sender, demo,
                                                           monkeypatch):
    before = playlist(demo)
    start = [e["id"] for e in before["entry"]]
    extra = next(s["id"] for s in demo.library["songs"] if s["id"] not in start)
    server = demo._find_playlist(PLAYLIST_ID)
    server["entries"] = start[1:] + [extra]
    done = []

    def answer(*result):
        done.append(result)
    order = [start[-1]] + start[:-1]
    sender.edit_playlist(before, {"op": "reorder", "songs": order}, answer)
    run_until(lambda: done, 10)
    assert server["entries"] == [start[-1]] + start[1:-1] + [extra]
    # In that order already: nothing is saved.
    monkeypatch.setattr(conn.api, "set_playlist_songs", None)
    sender.edit_playlist(before, {"op": "reorder", "songs": order}, answer)
    run_until(lambda: len(done) == 2, 10)
    assert done == [(None, False)] * 2


@pytest.mark.parametrize("first", ["add", "order"])
def test_a_row_moved_offline_after_a_song_was_added(conn, sender, demo, first):
    """The list read for the conflict check is from before the kept edits:
    the move is made on the one with the song that was added."""
    before = playlist(demo)
    start = [e["id"] for e in before["entry"]]
    extra = next(s for s in demo.library["songs"] if s["id"] not in start)
    go_offline(conn)
    order = [start[-1], extra["id"]] + start[:-1]
    for op in ({"op": "add", "songs": [extra]} if first == "add" else
               {"op": "order", "songs": start + [extra["id"]]},
               {"op": "reorder", "songs": order}):
        sender.edit_playlist(before, op, lambda *_: None)
    go_online(conn)
    run_until(lambda: not sender.outbox.entries, 10)
    assert demo._find_playlist(PLAYLIST_ID)["entries"] == order
    assert sender.problems == []


def test_several_songs_are_removed_where_they_are_now(conn, sender, demo):
    """The server removes by index: each selected song goes from its place
    in the server's list, a song that is there twice only as often as it
    was selected, and one that is gone takes no other with it."""
    songs = [{"id": i} for i in "abcab"]
    def removed(*places):
        return "".join(s["id"] for s in apply({"op": "remove-songs", "songs": [
            {"index": i, "song": song} for i, song in places]}, "", songs)[1])
    assert removed((0, "a"), (2, "c")) == "bab"
    assert removed((3, "a")) == "abcb"                  # the second one
    assert removed((1, "a"), (3, "a")) == "bcb"         # the first has moved
    assert removed((0, "x"), (9, "b")) == "acab"
    assert "".join(s["id"] for s in apply({"op": "insert-songs", "songs": [
        {"index": 0, "song": {"id": "x"}}, {"index": 2, "song": {"id": "y"}},
        {"index": 99, "song": {"id": "z"}}]}, "", songs)[1]) == "xaybcabz"

    # Kept while offline, while the server's list loses its first song.
    before = playlist(demo)
    start = [e["id"] for e in before["entry"]]
    go_offline(conn)
    places = [{"index": i, "song": start[i]} for i in (0, 1, 3)]
    sender.edit_playlist({**before, "changed": None},
                         {"op": "remove-songs", "songs": places}, lambda *a: None)
    conn.api.update_playlist(PLAYLIST_ID, remove=[0])
    go_online(conn)
    run_until(lambda: not sender.outbox.entries, 10)
    left = [start[2]] + start[4:]
    assert demo._find_playlist(PLAYLIST_ID)["entries"] == left
    # Removed and put back in one waiting entry.
    go_offline(conn)
    now = playlist(demo)
    sender.edit_playlist(now, {"op": "remove-songs", "songs": [
        {"index": i, "song": left[i]} for i in (0, 1)]}, lambda *a: None)
    sender.edit_playlist(now, {"op": "insert-songs", "songs": [
        {"index": i, "song": now["entry"][i]} for i in (0, 1)]}, lambda *a: None)
    go_online(conn)
    run_until(lambda: not sender.outbox.entries, 10)
    assert demo._find_playlist(PLAYLIST_ID)["entries"] == left
    assert sender.problems == []


def test_an_undone_removal_keeps_what_changed_meanwhile(conn, sender, demo):
    before = playlist(demo)
    start = [e["id"] for e in before["entry"]]
    song = before["entry"][1]
    answers = []
    sender.edit_playlist(before, {"op": "remove", "index": 1, "song": song["id"]},
                         lambda *a: answers.append(a))
    run_until(lambda: answers, 10)
    # Kept while offline; the server's playlist changes meanwhile.
    go_offline(conn)
    sender.edit_playlist({**before, "changed": None},
                         {"op": "insert", "index": 1, "song": song},
                         lambda *a: answers.append(a))
    assert answers[-1] == (None, True)
    conn.api.update_playlist(PLAYLIST_ID, remove=[0])
    go_online(conn)
    run_until(lambda: not sender.outbox.entries, 10)
    assert demo._find_playlist(PLAYLIST_ID)["entries"] == \
        [start[2], song["id"]] + start[3:]
    assert sender.problems == []
    # Sent at once when the server answers.
    sender.edit_playlist(before, {"op": "insert", "index": 0, "song": {"id": start[0]}},
                         lambda *a: answers.append(a))
    run_until(lambda: len(answers) == 3, 10)
    assert answers[-1] == (None, False)
    assert demo._find_playlist(PLAYLIST_ID)["entries"][:2] == [start[0], start[2]]


def test_a_removal_undone_offline_is_sent_with_it(conn, sender, demo):
    # Remove, Undo and another removal, all kept: one entry, sent in order.
    before = playlist(demo)
    start = [e["id"] for e in before["entry"]]
    song = before["entry"][1]
    go_offline(conn)
    done = []
    for edited, op in ((before, {"op": "remove", "index": 1, "song": song["id"]}),
                       ({**before, "changed": None},
                        {"op": "insert", "index": 1, "song": song}),
                       (before, {"op": "remove", "index": 0, "song": start[0]})):
        sender.edit_playlist(edited, op, lambda *a: done.append(a))
    assert done == [(None, True)] * 3 and len(sender.outbox.entries) == 1
    assert sender.outbox.entries[0]["base"] == before["changed"]
    assert [s["id"] for s in sender.outbox.edited(before, before["entry"])[1]] == start[1:]
    go_online(conn)
    run_until(lambda: not sender.outbox.entries, 10)
    assert demo._find_playlist(PLAYLIST_ID)["entries"] == start[1:]
    assert sender.problems == []


def test_a_playlist_changed_on_the_server_wins(conn, sender, demo):
    before = playlist(demo)
    start = [e["id"] for e in before["entry"]]
    go_offline(conn)
    sender.edit_playlist(before, {"op": "remove", "index": 0, "song": start[0]},
                         lambda *_: None)
    conn.api.update_playlist(PLAYLIST_ID, name="Changed Elsewhere")
    changed = []
    sender.connect("playlists-changed", lambda s: changed.append(1))
    go_online(conn)
    run_until(lambda: sender.problems, 10)
    assert sender.problems == ["Playlist changed on the server; your offline edits to "
                               f"“{before['name']}” were not applied"]
    server = demo._find_playlist(PLAYLIST_ID)
    assert server["entries"] == start and server["name"] == "Changed Elsewhere"
    assert sender.outbox.entries == [] and changed


def test_a_kept_removal_takes_out_its_own_song(conn, sender, demo):
    before = playlist(demo)
    start = [e["id"] for e in before["entry"]]
    go_offline(conn)
    # Indexes that no longer fit: the song counts, not the place.
    sender.edit_playlist(before, {"op": "remove", "index": 0, "song": start[2]},
                         lambda *_: None)
    sender.edit_playlist(before, {"op": "remove", "index": 1, "song": "gone"},
                         lambda *_: None)
    go_online(conn)
    run_until(lambda: not sender.outbox.entries, 10)
    assert demo._find_playlist(PLAYLIST_ID)["entries"] == start[:2] + start[3:]


def test_kept_removals_read_the_playlist_once(conn, sender, demo, monkeypatch):
    before = playlist(demo)
    start = [e["id"] for e in before["entry"]]
    go_offline(conn)
    for index, song in ((0, start[0]), (0, start[1]), (5, start[2])):
        sender.edit_playlist(before, {"op": "remove", "index": index, "song": song},
                             lambda *_: None)
    real, reads = conn.api.playlist, []
    monkeypatch.setattr(conn.api, "playlist",
                        lambda *a: reads.append(a) or real(*a))
    go_online(conn)
    run_until(lambda: not sender.outbox.entries, 10)
    assert demo._find_playlist(PLAYLIST_ID)["entries"] == start[3:]
    assert len(reads) == 1      # the conflict check's answer serves the removals


def test_a_conflict_also_drops_the_edits_made_on_top(conn, sender, demo):
    before = playlist(demo)
    start = [e["id"] for e in before["entry"]]
    go_offline(conn)
    sender.edit_playlist(before, {"op": "remove", "index": 0, "song": start[0]},
                         lambda *_: None)
    # A second entry, as when the first was being sent: no check of its own.
    (first,) = sender.outbox.entries
    sender.outbox.begin([first])
    sender.edit_playlist(before, {"op": "remove", "index": 0, "song": start[1]},
                         lambda *_: None)
    sender.outbox.release([first])
    assert len(sender.outbox.entries) == 2 and sender.outbox.entries[1]["base"] is None
    conn.api.update_playlist(PLAYLIST_ID, name="Changed Elsewhere")
    go_online(conn)
    run_until(lambda: sender.problems and not sender.outbox.entries, 10)
    assert demo._find_playlist(PLAYLIST_ID)["entries"] == start


def test_an_edit_goes_at_once_when_nothing_waits(conn, sender, demo):
    before = playlist(demo)
    answers = []
    sender.edit_playlist(before, {"op": "rename", "name": "Direct"},
                         lambda error, queued: answers.append((error, queued)))
    run_until(lambda: answers, 10)
    assert answers == [(None, False)] and sender.outbox.entries == []
    assert demo._find_playlist(PLAYLIST_ID)["name"] == "Direct"
    # A refusal is the answer, not something to keep.
    missing = []
    sender.edit_playlist({"id": "nope", "name": "x"}, {"op": "rename", "name": "y"},
                         lambda error, queued: missing.append((str(error), queued)))
    run_until(lambda: missing, 10)
    assert missing == [("playlist not found", False)] and sender.outbox.entries == []


def test_a_playlist_made_offline_is_made_when_the_route_is_back(conn, sender, demo):
    songs = songs_of(demo, 2)
    go_offline(conn)
    answers = []
    sender.create_playlist("Plane", songs, lambda *a: answers.append(a))
    assert answers == [(None, None, True)]
    assert all(p["name"] != "Plane" for p in demo.playlists)
    go_online(conn)
    run_until(lambda: not sender.outbox.entries, 10)
    made = next(p for p in demo.playlists if p["name"] == "Plane")
    assert made["entries"] == [s["id"] for s in songs]


def test_what_waits_is_sent_after_a_restart(conn, tmp_path, demo):
    path = tmp_path / "later.json"
    go_offline(conn)
    first = Sender(conn, Outbox(path))
    first.play(songs_of(demo, 1)[0]["id"])
    first.close()
    assert demo.plays == []
    go_online(conn)
    second = Sender(conn, Outbox(path))
    run_until(lambda: demo.plays and not second.outbox.entries, 10)
    second.close()
    assert outbox.Outbox(path).entries == []
