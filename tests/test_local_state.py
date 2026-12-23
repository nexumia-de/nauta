"""Likes, playlist entries and plays of songs only on this phone and
their hand-over to the server (docs/local-music.md#hand-over):
nauta.local_state and the search in nauta.local_online. No GTK."""
import json

from nauta import local_online
from nauta.local_state import END, ENTRY, LocalState, insertions

from test_local_merge import COAST, Api, library, local_music

L1 = {"id": "local:1", "title": "Here", "artist": "Ann", "path": "/m/1.flac"}
L2 = {"id": "local:2", "title": "There", "artist": "Ann"}
S1, S2, S3 = ({"id": f"s{n}", "title": f"S{n}"} for n in (1, 2, 3))


def state(tmp_path):
    return LocalState(tmp_path / "local-only.json")


def test_likes_and_plays_are_kept_on_disk(tmp_path):
    s = state(tmp_path)
    s.set_liked(L1, True)
    s.set_liked(L2, True)
    s.set_liked(L2, False)
    s.play(L1, at=5)
    again = state(tmp_path)
    assert again.liked("local:1") and not again.liked("local:2")
    assert "path" not in again.likes["local:1"]
    assert again.plays == [{"song": {k: v for k, v in L1.items() if k != "path"},
                            "time": 5}]
    assert again.pending == {"local:1"}


def test_a_broken_file_is_an_empty_state(tmp_path):
    (tmp_path / "local-only.json").write_text("[1")
    assert state(tmp_path).pending == frozenset()


def test_the_state_of_the_use_without_a_server_is_taken_over_once(tmp_path):
    old = LocalState(tmp_path / "without-server" / "local-only.json")
    old.set_liked(L1, True)
    old.set_liked(L2, True)
    old.play(L1, at=5)
    old.play(L2, at=9)
    kept = old.path.read_text()
    s = state(tmp_path)
    s.set_liked(L2, True)
    s.play(L1, at=7)
    s.adopt(old.path)
    assert not old.path.exists()
    for found in (s, state(tmp_path)):      # also on disk
        assert set(found.likes) == found.pending == {"local:1", "local:2"}
        assert [(p["song"]["id"], p["time"]) for p in found.plays] == \
            [("local:1", 5), ("local:1", 7), ("local:2", 9)]
    # The app ended before the old file was removed: nothing counts twice.
    old.path.write_text(kept)
    s.adopt(old.path)
    assert len(s.plays) == 3 and len(s.likes) == 2
    s.adopt(old.path)       # gone: nothing to do
    assert len(s.plays) == 3


def test_the_playlists_of_the_use_without_a_server_are_taken_over_once(tmp_path):
    old = LocalState(tmp_path / "without-server" / "local-only.json")
    first = old.create("Mix", [L1, L2])["id"]
    empty = old.create("Later")["id"]
    kept = old.path.read_text()
    s = state(tmp_path)
    mine = s.create("Mine", [L1])["id"]
    s.adopt(old.path)
    assert not old.path.exists()
    s.rename(first, "Renamed")
    old.path.write_text(kept)
    s.adopt(old.path)
    for found in (s, state(tmp_path)):
        assert set(found.playlists) == {first, empty, mine}
        assert found.playlists[first]["name"] == "Renamed"
        assert [found.count(i) for i in (first, empty, mine)] == [2, 0, 1]


def test_a_file_of_before_the_phones_playlists_opens(tmp_path):
    (tmp_path / "local-only.json").write_text(json.dumps(
        {"likes": {"local:1": L1}, "plays": [{"song": L1, "time": 5}],
         "entries": {"pl": [{"key": "k", "after": None, "song": L2}]}}))
    s = state(tmp_path)
    assert s.liked("local:1") and len(s.plays) == 1 and s.count("pl") == 1
    assert s.playlists == {} and s.phone_playlists() == []


def test_a_playlist_of_the_phone(tmp_path):
    s = state(tmp_path)
    mix = s.create("Mix", [L1])["id"]
    s.append(mix, [L2])
    s.create("a first")
    assert s.pending == {"local:1", "local:2"}
    s = state(tmp_path)         # also on disk
    assert [(p["name"], p["songCount"]) for p in s.phone_playlists()] == \
        [("a first", 0), ("Mix", 2)]
    shown = s.merged(mix, [])
    assert [m["id"] for m in shown] == ["local:1", "local:2"]
    assert s.set_order(mix, shown[::-1]) == []
    assert [m["id"] for m in s.merged(mix, [])] == ["local:2", "local:1"]
    deleted = s.delete(mix)
    assert mix not in s.playlists and not s.pending
    s.undelete(deleted)
    assert [m["id"] for m in s.merged(mix, [])] == ["local:2", "local:1"]


def test_a_playlist_of_the_phone_is_made_on_the_server(tmp_path):
    s = state(tmp_path)
    mix = s.create("Mix", [L1, L2, S3, L1])["id"]
    assert s.waiting() == [mix]         # a song of the server
    assert s.hand_over({"local:2": S2})["playlists"] == [mix]
    sent = s.start_making(mix, {"local:2": S2})
    assert [x["id"] for x in sent.values()] == ["s2", "s3"]
    # Only once at a time; what is found meanwhile is kept.
    assert s.start_making(mix, {"local:1": S1}) is None
    assert s.making_ended(mix) == {"local:1": S1}
    # Changed while the server makes it.
    s.append(mix, [S1])
    s.rename(mix, "Mixed")
    assert s.made(mix, "pl-1", sent) == ("Mixed", ["s2", "s3", "s1"])
    for found in (s, state(tmp_path)):
        assert not found.playlists and list(found.entries) == ["pl-1"]
        assert [m["id"] for m in found.merged("pl-1", [S2, S3, S1])] == \
            ["local:1", "s2", "s3", "local:1", "s1"]
    assert s.current({"id": mix, "name": "Mix"})["id"] == "pl-1"


def test_a_playlist_the_server_did_not_make_stays(tmp_path):
    s = state(tmp_path)
    mix = s.create("Mix", [L1, S1])["id"]
    assert s.start_making(mix, {})
    assert s.making_ended(mix) == {}
    sent = s.start_making(mix, {})
    assert sent and s.count(mix) == 2
    # Deleted while the server makes it.
    s.delete(mix)
    assert s.made(mix, "pl-1", sent) is None
    assert not s.entries


def test_the_old_state_stays_when_it_could_not_be_taken_over(tmp_path):
    old = LocalState(tmp_path / "without-server" / "local-only.json")
    old.set_liked(L1, True)
    (tmp_path / "file").write_text("")
    s = LocalState(tmp_path / "file" / "local-only.json")   # can't be written
    s.adopt(old.path)
    # Not used here either: plays handed over now would come back, and be
    # sent again, at the next start.
    assert not s.pending and not s.likes
    assert LocalState(old.path).liked("local:1")


def test_the_old_state_is_not_used_while_it_can_not_be_removed(tmp_path, monkeypatch):
    old = LocalState(tmp_path / "without-server" / "local-only.json")
    old.play(L1, at=5)
    s = state(tmp_path)
    s.play(L2, at=9)

    def refuse(path, missing_ok=False):
        raise PermissionError(path)
    monkeypatch.setattr(type(old.path), "unlink", refuse)
    s.adopt(old.path)
    for found in (s, state(tmp_path)):
        assert found.pending == {"local:2"} and len(found.plays) == 1
    assert old.path.exists()


def test_local_entries_follow_the_server_song_before_them(tmp_path):
    s = state(tmp_path)
    added = s.add("pl", [L1, S2, L2], tail="s1")
    assert added == [L1, L2]
    merged = s.merged("pl", [S1, S2, S3])
    assert [m["id"] for m in merged] == ["s1", "local:1", "s2", "local:2", "s3"]
    assert merged[1][ENTRY] == s.entries["pl"][0]["key"] and ENTRY not in merged[0]
    assert s.count("pl") == 2
    # The server song an entry follows is gone: the entry comes last.
    assert [m["id"] for m in s.merged("pl", [S2, S3])] == \
        ["s2", "local:2", "s3", "local:1"]
    # Not known when added: at the end; at the start of an empty one.
    s.add("other", [L1], tail=END)
    s.add("empty", [L1], tail=None)
    assert [m["id"] for m in s.merged("other", [S1])] == ["s1", "local:1"]
    assert [m["id"] for m in s.merged("empty", [S1])] == ["local:1", "s1"]


def test_removing_with_undo_and_a_new_order(tmp_path):
    s = state(tmp_path)
    s.add("pl", [S1, L1, L2], tail=None)
    first, second = (m[ENTRY] for m in s.merged("pl", [S1])[1:])
    n, entry = s.remove("pl", first)
    assert [m["id"] for m in s.merged("pl", [S1])] == ["s1", "local:2"]
    # The page still shows both: its key of local:2 finds local:2, and
    # an entry that is gone is left alone.
    assert s.merged("pl", [S1])[1][ENTRY] == second
    assert s.remove("pl", first) is None
    s.insert("pl", n, entry)
    merged = s.merged("pl", [S1, S2])
    assert [m["id"] for m in merged] == ["s1", "local:1", "local:2", "s2"]
    # local:2 moved to the top, s2 before local:1.
    order = [merged[2], merged[0], merged[3], merged[1]]
    assert s.set_order("pl", order) == [S1, S2]
    assert [m["id"] for m in s.merged("pl", [S1, S2])] == \
        ["local:2", "s1", "s2", "local:1"]


def test_a_new_order_keeps_entries_the_page_did_not_show(tmp_path):
    s = state(tmp_path)
    s.add("pl", [S1, L1], tail=None)
    shown = s.merged("pl", [S1, S2])
    s.add("pl", [S2, L2], tail=None)         # from another page meanwhile
    s.set_order("pl", [shown[2], shown[0], shown[1]])
    assert [m["id"] for m in s.merged("pl", [S2, S1])] == \
        ["s2", "local:2", "s1", "local:1"]


def test_a_damaged_file_drops_what_it_cannot_use(tmp_path):
    (tmp_path / "local-only.json").write_text(json.dumps({
        "likes": {"local:1": {"id": "local:1"}, "local:2": {}},
        "plays": [{"song": {}, "time": 1}, {"song": {"id": "local:1"}, "time": 2}],
        "entries": {"pl": [{"song": {"id": "local:1"}},
                           {"after": None, "song": {"id": "local:2"}}]}}))
    s = state(tmp_path)
    assert list(s.likes) == ["local:1"] and len(s.plays) == 1
    assert [m["id"] for m in s.merged("pl", [S1])] == ["local:2", "s1"]
    assert s.pending == {"local:1", "local:2"}


def test_hand_over_takes_what_waits_for_the_found_songs(tmp_path):
    s = state(tmp_path)
    s.set_liked(L1, True)
    s.set_liked(L2, True)
    s.play(L1, at=7)
    s.add("pl", [L1, L2], tail="s1")
    entry = s.entries["pl"][0]
    server = {"id": "tr-9", "title": "Here"}
    found = {"local:1": server}
    like = s.likes["local:1"]
    assert s.hand_over(found) == {"likes": [(server, like)],
                                  "plays": [(server, 7)], "playlists": ["pl"]}
    # The entries stay, also on disk, until the playlist was read.
    assert s.plays == [] and state(tmp_path).count("pl") == 2
    assert s.take("pl", found) == [("s1", server, entry)]
    assert s.take("pl", found) == []
    assert s.pending == {"local:2"}
    assert [m["id"] for m in state(tmp_path).merged("pl", [S1, server])] == \
        ["s1", "tr-9", "local:2"]


def test_entries_that_stay_keep_their_place_after_a_handed_over_song(tmp_path):
    for tail, before in (("s1", ["s1"]), (None, []), (END, ["s1"])):
        s = state(tmp_path)
        s.entries = {}
        s.add("pl", [L1, L2], tail=tail)
        song = {"id": "tr-9"}
        (_after, _song, entry), = s.take("pl", {"local:1": song})
        after = [] if before else ["s1"]
        server = [S1, song] if before else [song, S1]
        assert [m["id"] for m in s.merged("pl", server)] == \
            [*before, "tr-9", "local:2", *after]
        # The server did not take it: as before.
        s.restore("pl", entry, song)
        assert [m["id"] for m in s.merged("pl", [S1])] == \
            [*before, "local:1", "local:2", *after]


def test_insertions_put_handed_songs_after_their_server_song():
    a, b, c = {"id": "a"}, {"id": "b"}, {"id": "c"}
    assert insertions([S1, S2], [("s1", a), ("s1", b), (None, c)]) == \
        [(0, c), (2, a), (3, b)]
    assert insertions([S1], [("gone", a)]) == [(1, a)]


def test_the_server_album_is_searched_once_for_waiting_songs():
    local = local_music()
    songs, _albums, _artists, _ = library()
    here = next(i for i, s in songs.items() if s["title"] == "One!")
    alone = next(i for i, s in songs.items() if s["title"] == "Zero")
    found, calls = [], []
    api = Api()
    album = api.album
    api.album = lambda album_id: calls.append(album_id) or album(album_id)
    online = local_online.Online(local, pending=lambda: {here, alone},
                                 found=found.append)
    online.answer(api, "artists")
    online.answer(api, "artists")
    assert calls == ["al-c"]     # Zulu is not on the server
    assert found == [{here: COAST[0]}]


def test_a_phone_playlist_waits_with_the_songs_the_server_has(tmp_path):
    s = state(tmp_path)
    mix = s.create("Mix", [L1, L2])["id"]
    s.add("server-list", [L2], None)
    assert not s.on_server({"local:3": S3}) and s.waiting() == []
    assert s.on_server({"local:2": {**S2, "path": "Ann/There.flac"}})
    for found in (s, state(tmp_path)):
        assert [e["song"]["id"] for e in found.entries[mix]] == ["local:1", "s2"]
        assert "path" not in found.entries[mix][1]["song"]
        # An entry of a server's playlist is inserted by the hand-over.
        assert found.entries["server-list"][0]["song"] == L2
        assert found.waiting() == [mix] and found.pending == {"local:1", "local:2"}
