"""The index of downloaded collections and songs (docs/offline.md):
reference counts, undo, replaced files, a broken index, stray files."""
from nauta.offline_store import (ALBUM, LIKED, LIKED_ID, PLAYLIST, Store, listed,
                                 target_for)


def song(song_id, size=100, suffix="flac", cover="c1"):
    return {"id": song_id, "size": size, "suffix": suffix, "coverArt": cover}


def test_a_song_in_two_collections_is_kept_until_the_last_lets_go(tmp_path):
    store = Store(tmp_path)
    wanted, dropped = store.set_collection(ALBUM, "al1", "Album", [song("a"), song("b")])
    assert wanted == ["a", "b"] and dropped == {}
    wanted, _ = store.set_collection(PLAYLIST, "pl1", "List", [song("b"), song("c")])
    assert wanted == ["b", "c"]     # b is not finished yet
    for i in "abc":
        store.finish(i)
    assert store.counts(ALBUM, "al1") == (2, 2)

    removal = store.remove_collection(ALBUM, "al1")
    assert list(removal.dropped) == ["a"]          # b stays: the playlist has it
    assert store.is_done("b") and not store.is_done("a")
    assert removal.targets() == [target_for("a", "flac")]

    removal = store.remove_collection(PLAYLIST, "pl1")
    assert sorted(removal.dropped) == ["b", "c"]
    assert store.songs == {} and store.collections == {}


def test_undo_brings_the_collection_and_its_snapshot_back(tmp_path):
    store = Store(tmp_path)
    store.set_collection(ALBUM, "al1", "Album", [song("a")], snapshot={"name": "Album"})
    store.finish("a")
    (tmp_path / "songs").mkdir()
    (tmp_path / target_for("a", "flac")).write_bytes(b"x" * 100)
    removal = store.remove_collection(ALBUM, "al1")
    assert store.snapshot("album:al1") is None and not store.is_done("a")
    store.restore(removal)
    assert store.is_done("a") and store.counts(ALBUM, "al1") == (1, 1)
    assert store.snapshot("album:al1") == {"name": "Album"}


def test_the_server_replacing_a_file_downloads_it_again(tmp_path):
    store = Store(tmp_path)
    store.set_collection(ALBUM, "al1", "Album", [song("a", size=100)])
    store.finish("a")
    wanted, _ = store.set_collection(ALBUM, "al1", "Album", [song("a", size=100)])
    assert wanted == []
    wanted, _ = store.set_collection(ALBUM, "al1", "Album", [song("a", size=120)])
    assert wanted == ["a"] and not store.is_done("a")


def test_an_own_edit_changes_the_page_data_and_keeps_the_songs(tmp_path):
    """#208: which songs to keep follows with the next sync."""
    store = Store(tmp_path)
    songs = [{**song(i), "duration": 60} for i in "aba"]
    store.set_collection(PLAYLIST, "pl1", "List", songs, "t1", snapshot={
        "id": "pl1", "name": "List", "entry": songs, "songCount": 3, "duration": 180})
    store.finish("a")
    assert store.edit_playlist("pl1", [
        {"op": "remove-songs", "songs": [{"index": 0, "song": "a"}]},
        {"op": "add", "songs": [song("c")]}, {"op": "rename", "name": "Tram"}])
    store = Store(tmp_path)     # after a restart
    record, data = store.get(PLAYLIST, "pl1"), store.snapshot("playlist:pl1")
    assert [s["id"] for s in data["entry"]] == ["b", "a", "c"]
    assert (data["name"], data["songCount"], data["duration"]) == ("Tram", 3, 120)
    assert (record["name"], record["changed"]) == ("Tram", "")
    assert record["songs"] == ["a", "b"] and store.is_done("a")
    assert listed(record, data)["songCount"] == 3
    # Not downloaded: nothing to change.
    assert not store.edit_playlist("pl2", [{"op": "rename", "name": "Bus"}])


def test_songs_leaving_a_playlist_are_dropped(tmp_path):
    store = Store(tmp_path)
    store.set_collection(PLAYLIST, "pl1", "List", [song("a"), song("b")], "t1")
    _, dropped = store.set_collection(PLAYLIST, "pl1", "List", [song("b"), song("c")], "t2")
    assert list(dropped) == ["a"]
    assert store.get(PLAYLIST, "pl1")["songs"] == ["b", "c"]
    assert store.get(PLAYLIST, "pl1")["changed"] == "t2"


def test_the_index_survives_a_restart_and_a_broken_one_is_kept_aside(tmp_path):
    store = Store(tmp_path)
    store.set_collection(LIKED, LIKED_ID, "Liked Songs", [song("a")])
    store.finish("a")
    again = Store(tmp_path)
    assert again.is_done("a") and again.get(LIKED, LIKED_ID)["name"] == "Liked Songs"

    (tmp_path / "offline.json").write_text("{not json")
    broken = Store(tmp_path)
    assert broken.collections == {} and (tmp_path / "offline.bad").exists()
    assert again.readable and not broken.readable


def test_files_are_named_from_a_hash_of_the_id(tmp_path):
    store = Store(tmp_path)
    store.set_collection(ALBUM, "al1", "Album", [song("../../etc/passwd", suffix="mp3")])
    target = store.target("../../etc/passwd")
    assert target.startswith("songs/") and ".." not in target and target.endswith(".mp3")


def test_stray_files_are_found(tmp_path):
    store = Store(tmp_path)
    store.set_collection(ALBUM, "al1", "Album", [song("a")])
    folder = tmp_path / "songs"
    folder.mkdir()
    (folder / "orphan.flac").write_bytes(b"x")
    (folder / (store.target("a").split("/")[1] + ".part")).write_bytes(b"x")
    assert [p.name for p in store.stray_files()] == ["orphan.flac"]


def test_undo_brings_back_a_song_another_removal_took(tmp_path):
    """Album and playlist share b; the album goes (b stays), then the
    playlist (b goes with it); undoing the album needs b again."""
    store = Store(tmp_path)
    store.set_collection(ALBUM, "al1", "Album", [song("a"), song("b")])
    store.set_collection(PLAYLIST, "pl1", "List", [song("b")])
    for i in "ab":
        store.finish(i)
        (tmp_path / "songs").mkdir(exist_ok=True)
        (tmp_path / target_for(i, "flac")).write_bytes(b"x" * 100)
    album = store.remove_collection(ALBUM, "al1")
    store.remove_collection(PLAYLIST, "pl1")
    (tmp_path / target_for("b", "flac")).unlink()   # the playlist's toast went
    store.restore(album)
    assert store.counts(ALBUM, "al1") == (1, 2)
    assert store.is_done("a") and store.unfinished() == ["b"]


def test_undo_after_downloading_again_keeps_the_new_download(tmp_path):
    store = Store(tmp_path)
    store.set_collection(PLAYLIST, "pl1", "List", [song("a")])
    removal = store.remove_collection(PLAYLIST, "pl1")
    store.set_collection(PLAYLIST, "pl1", "List", [song("a"), song("b")])
    store.restore(removal)      # the toast of the first removal was still there
    assert store.get(PLAYLIST, "pl1")["songs"] == ["a", "b"]
    assert sorted(store.songs) == ["a", "b"]


def test_undo_brings_a_playlist_back_with_the_edits_made_meanwhile(tmp_path):
    """#209: the page data has them, `changed` is from before them."""
    store = Store(tmp_path)
    songs = [song("a"), song("b")]
    store.set_collection(PLAYLIST, "pl1", "List", songs, "t1", snapshot={
        "id": "pl1", "name": "List", "entry": songs, "songCount": 2})
    store.set_collection(PLAYLIST, "pl2", "Other", songs, "t1", snapshot={
        "id": "pl2", "name": "Other", "entry": songs, "songCount": 2})
    first, other = (store.remove_collection(PLAYLIST, i) for i in ("pl1", "pl2"))
    # Not on the phone now, so nothing shown changes.
    assert not store.edit_playlist("pl1", [
        {"op": "remove", "index": 0, "song": "a"}, {"op": "rename", "name": "Tram"}])
    assert not store.edit_playlist("pl1", [{"op": "add", "songs": [song("c")]}])
    store.restore(first)
    store.restore(other)
    store = Store(tmp_path)     # after a restart
    record, data = store.get(PLAYLIST, "pl1"), store.snapshot("playlist:pl1")
    assert [s["id"] for s in data["entry"]] == ["b", "c"]
    assert (data["name"], record["name"], record["changed"]) == ("Tram", "Tram", "")
    assert record["songs"] == ["a", "b"]        # until the next sync
    # Another playlist's removal is left alone.
    record, data = store.get(PLAYLIST, "pl2"), store.snapshot("playlist:pl2")
    assert (record["name"], record["changed"]) == ("Other", "t1")
    assert [s["id"] for s in data["entry"]] == ["a", "b"]


def test_an_edit_after_undo_is_applied_once(tmp_path):
    store = Store(tmp_path)
    store.set_collection(PLAYLIST, "pl1", "List", [song("a")], "t1", snapshot={
        "id": "pl1", "name": "List", "entry": [song("a")], "songCount": 1})
    removal = store.remove_collection(PLAYLIST, "pl1")
    store.restore(removal)
    assert store.edit_playlist("pl1", [{"op": "add", "songs": [song("c")]}])
    assert [s["id"] for s in store.snapshot("playlist:pl1")["entry"]] == ["a", "c"]
