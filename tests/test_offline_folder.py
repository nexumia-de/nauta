"""Downloads in a folder the user chose (docs/offline.md): readable
names, the default unchanged, a folder that goes away, removal that
touches only the app's own files, Move Downloads in both directions."""
import errno
import json
import os
import threading
import time
from unittest import mock

import pytest
from phosh_toolkit import download_fetch, download_publish, download_storage, router
from phosh_toolkit.download_fetch import SPACE
from phosh_toolkit.download_queue import FAILED

from conftest import run_until
from nauta import connection, offline, offline_names, offline_sync, settings
from nauta.demo import AUDIO_BYTES, PASSWORD
from nauta.offline_entries import entry_targets
from nauta.offline_store import ALBUM, SMART, SMART_ID, Store

ALBUM_ID = "al-195308cfb6d233b94d9b"      # Low Tide, six songs


def song(**fields):
    return {"id": "s1", "title": "Title", "album": "Album", "artist": "Artist",
            "albumId": "a1", "track": 3, "discNumber": 1, "suffix": "flac",
            "size": 10, **fields}


# --- names --------------------------------------------------------------

def test_a_name_has_artist_album_track_and_title():
    facts = offline_names.meta(song(displayAlbumArtist="Various", artist="Guest"))
    assert offline_names.relative_path(facts, "flac") == \
        "Various/Album/03 Title.flac"


def test_the_disc_is_in_the_name_only_for_albums_with_several():
    one = offline_names.meta(song(discNumber=2), discs=1)
    assert offline_names.relative_path(one, "mp3") == "Artist/Album/2-03 Title.mp3"
    plain = offline_names.meta(song())
    assert offline_names.relative_path(plain, "mp3") == "Artist/Album/03 Title.mp3"


def test_server_text_cannot_leave_its_place():
    facts = offline_names.meta(song(title="../a/b: c?", artist="..", album="x/y"))
    path = offline_names.relative_path(facts, "opus")
    assert path == "Unknown/x_y/03 .._a_b_ c_.opus"
    assert ".." not in path.split("/")


def test_a_song_without_tags_still_has_a_name():
    assert offline_names.relative_path({}, "ogg") == \
        "Unknown Artist/Unknown Album/Unknown.ogg"


def test_a_taken_name_is_numbered_whatever_its_case():
    taken = {"artist/album/03 title.flac"}
    assert offline_names.free_name(
        "Artist/Album/03 Title.flac", lambda p: p.casefold() in taken) == \
        "Artist/Album/03 Title (2).flac"


# --- the index ------------------------------------------------------------

def test_the_index_names_files_in_the_users_folder(tmp_path):
    card = tmp_path / "card"
    card.mkdir()
    store = Store(tmp_path / "app", card)
    store.set_collection(ALBUM, "a1", "Album", [song(id="s1"), song(id="s2", track=4)])
    for song_id in ("s1", "s2"):
        store.place(song_id)
    assert store.songs["s1"]["path"] == "Artist/Album/03 Title.flac"
    # Another song with the same name does not take it.
    assert store.songs["s2"]["path"] == "Artist/Album/04 Title.flac"
    store.set_collection(ALBUM, "a2", "Again", [song(id="s3")])
    store.place("s3")
    assert store.songs["s3"]["path"] == "Artist/Album/03 Title (2).flac"
    assert store.job_target("s1") == "Artist/Album/03 Title.flac"
    assert store.target("s1") == str(card / "Artist/Album/03 Title.flac")


def test_the_index_knows_the_server_song_of_a_file_in_a_folder(tmp_path):
    card = tmp_path / "card"
    card.mkdir()
    store = Store(tmp_path / "app", card)
    songs = [song(id="s1", genre="Dub"), song(id="s2", track=4)]
    store.set_collection(ALBUM, "a1", "Album", songs, snapshot={"song": songs})
    store.set_collection(ALBUM, "a2", "No Page Data", [song(id="s3", track=5)])
    for song_id in ("s1", "s2", "s3"):
        store.place(song_id)
    for song_id in ("s1", "s3"):
        store.finish(song_id)
    # A file at the name of a song that is not finished is the user's.
    assert store.own_files() == {
        str(card / "Artist/Album/03 Title.flac"): "s1",
        str(card / "Artist/Album/05 Title.flac"): "s3"}
    found = store.described(["s1", "s3", "gone"])
    assert set(found) == {"s1", "s3"} and found["s1"] == songs[0]
    assert (found["s3"]["id"], found["s3"]["title"], found["s3"]["track"]) \
        == ("s3", "Title", 5)


def test_a_file_of_the_user_is_never_taken_over(tmp_path):
    card = tmp_path / "card"
    (card / "Artist/Album").mkdir(parents=True)
    (card / "Artist/Album/03 Title.flac").write_bytes(b"mine")
    store = Store(tmp_path / "app", card)
    store.set_collection(ALBUM, "a1", "Album", [song()])
    store.place("s1")
    assert store.songs["s1"]["path"] == "Artist/Album/03 Title (2).flac"


def test_an_unfinished_song_never_deletes_a_file_at_its_name(tmp_path):
    # A queued song has its readable name at once; the user may put a
    # file there (a rip named the same way) before it is downloaded.
    card = tmp_path / "card"
    card.mkdir()
    store = Store(tmp_path / "app", card)
    store.set_collection(ALBUM, "a1", "Album", [song()])
    store.place("s1")
    mine = card / store.songs["s1"]["path"]
    mine.parent.mkdir(parents=True)
    mine.write_bytes(b"mine")
    removal = store.remove_collection(ALBUM, "a1")
    assert entry_targets("s1", removal.dropped["s1"]) == []
    # A change of quality does not hand it over for deletion either.
    store.set_collection(ALBUM, "a1", "Album", [song()])
    store.place("s1")
    store.retarget_unfinished("opus")
    store.place("s1")
    store.requalify("mp3")
    assert store.take_stale() == []
    assert mine.read_bytes() == b"mine"
    # Once the app has written it, the file is the app's to delete.
    store.set_collection(ALBUM, "a2", "Other", [song(id="s2", track=5)])
    store.place("s2")
    store.finish("s2", 10)
    path = str(card / store.songs["s2"]["path"])
    done = store.remove_collection(ALBUM, "a2")
    assert entry_targets("s2", done.dropped["s2"]) == [path]


def test_an_index_of_an_older_version_keeps_its_hashed_files(tmp_path):
    store = Store(tmp_path)
    store.set_collection(ALBUM, "a1", "Album", [song()])
    store.finish("s1")
    entry = store.songs["s1"]
    for key in ("meta", "dir", "path"):
        entry.pop(key, None)
    store.save()
    again = Store(tmp_path)
    assert again.target("s1").startswith("songs/")
    again.folder = str(tmp_path / "card")
    again.place("s1")        # finished songs are never placed again
    assert again.target("s1").startswith("songs/")


# --- with the engine --------------------------------------------------------

@pytest.fixture
def conn(demo, monkeypatch, tmp_path):
    monkeypatch.setattr(router.network, "current_ssids", lambda: None)
    monkeypatch.setattr(offline.download_network, "metered", lambda monitor=None: False)
    store = settings.Store()
    account = store.load()
    account.remote_url, account.user_name = demo.url, "robin"
    store.save(account)
    c = connection.Connection(store, watch=False)
    c.api.user, c.api.password = "robin", PASSWORD
    done = []
    c.resolve(lambda error: done.append(error))
    run_until(lambda: done, 10)
    assert done == [None]
    return c


@pytest.fixture
def card(tmp_path):
    folder = tmp_path / "card"
    folder.mkdir()
    return folder


@pytest.fixture
def manager(conn, card):
    conn.account.download_folder = str(card)
    m = offline.Offline(conn)
    yield m
    m.close()


def fetch(conn):
    return offline_sync.album(conn.api.album(ALBUM_ID))


def finished(manager):
    return lambda: manager.status(ALBUM, ALBUM_ID)[0] == offline.FINISHED


def files(folder):
    return sorted(str(p.relative_to(folder)) for p in folder.rglob("*") if p.is_file())


def test_an_album_goes_to_the_folder_under_readable_names(manager, conn, card, demo):
    manager.download(ALBUM, ALBUM_ID, fetch(conn))
    run_until(finished(manager), 30)
    songs = conn.api.album(ALBUM_ID)["song"]
    found = files(card)
    assert len(found) == 6 and all(n.startswith("Harbour Lights/Low Tide/") for n in found)
    assert "Harbour Lights/Low Tide/01 Morning Swell.flac" in found
    for one in songs:
        path = manager.path(one["id"])
        assert path.parent == card / "Harbour Lights" / "Low Tide"
        assert path.read_bytes() == demo.audio(one["id"])
        assert manager.uri(one["id"]).startswith("file://")
    # The queue, the index, covers and lyrics stay in the app.
    assert (manager.root / "offline.json").is_file()
    assert (manager.root / "queue.json").is_file()
    assert not [p for p in card.rglob("*") if p.name.startswith(".")]
    index = json.loads((manager.root / "offline.json").read_text())
    assert index["songs"][songs[0]["id"]]["path"] == \
        "Harbour Lights/Low Tide/01 Morning Swell.flac"


def test_a_refused_target_does_not_keep_the_other_songs(
        manager, conn, card, tmp_path, caplog):
    # The user's own link: the engine writes nothing outside the folder.
    (tmp_path / "elsewhere").mkdir()
    (card / "Linked").symlink_to(tmp_path / "elsewhere")
    fresh = fetch(conn)
    refused = fresh.songs[2]["id"]
    fresh.songs[2] = {**fresh.songs[2], "artist": "Linked", "albumArtist": "Linked",
                      "displayAlbumArtist": "Linked"}
    manager.download(ALBUM, ALBUM_ID, fresh)
    others = [song["id"] for song in fresh.songs if song["id"] != refused]
    assert f"download {refused}: " in caplog.text
    run_until(lambda: all(manager.downloaded(i) for i in others), 30)
    assert manager.downloader.get(refused) is None
    assert not list((tmp_path / "elsewhere").iterdir())


def test_counting_the_folder_does_not_block_a_song_that_finishes(
        conn, card, monkeypatch):
    # Folder._used asks the engine for its jobs while a worker measures
    # the room. With toolkit v0.15.0 that worker and one that finished a
    # song waited for each other's lock for ever, and the window with them.
    count = offline.Offline._used

    def slow(self):
        time.sleep(0.2)     # a large folder: the other song ends meanwhile
        return count(self)
    monkeypatch.setattr(offline.Offline, "_used", slow)
    conn.account.download_folder = str(card)
    manager = offline.Offline(conn)
    manager.download(ALBUM, ALBUM_ID, fetch(conn))
    # Look at the files only, without the main loop and before close():
    # both would wait for the engine's lock as well.
    until = time.monotonic() + 15
    while len(list(card.rglob("*.flac"))) < 6:
        assert time.monotonic() < until, "the downloads are stuck"
        time.sleep(0.05)
    run_until(finished(manager), 30)
    manager.close()


def in_folder(manager):
    """What Folder._used counts in the user's folder, without the app's
    own directory: queue.json there changes while the engine works."""
    with mock.patch.object(download_storage, "used", return_value=0):
        return manager._used()


def wait_for(condition, message):
    """Wait without the main loop: what the workers hand it stays."""
    until = time.monotonic() + 15
    while not condition():
        assert time.monotonic() < until, message
        time.sleep(0.02)


def test_a_finished_song_counts_before_the_main_loop_hears_of_it(
        manager, conn, card, monkeypatch):
    # #218: published, but its job still runs (the engine syncs the
    # directory and reserves the room, see the next test); then out of
    # the queue, but DONE not handled; then in the index.
    fresh = fetch(conn)
    fresh.songs = fresh.songs[:1]
    song_id = fresh.songs[0]["id"]
    named, go = threading.Event(), threading.Event()
    real = download_fetch.sync_directory

    def sync_directory(directory, *args, **kwargs):
        named.set()
        assert go.wait(15)
        return real(directory, *args, **kwargs)
    monkeypatch.setattr(download_fetch, "sync_directory", sync_directory)
    manager.download(ALBUM, ALBUM_ID, fresh)
    try:
        assert named.wait(15), "no song was published"
        file = card / manager.store.songs[song_id]["path"]
        assert file.stat().st_size == AUDIO_BYTES
        assert manager.downloader.get(song_id) is not None
        assert in_folder(manager) == 0
    finally:
        go.set()
    wait_for(lambda: manager.downloader.get(song_id) is None, "still queued")
    assert not manager.store.songs[song_id]["done"]
    assert in_folder(manager) == AUDIO_BYTES
    run_until(finished(manager), 30)
    assert manager.store.songs[song_id]["done"]
    assert in_folder(manager) == AUDIO_BYTES


@pytest.mark.parametrize("running", (True, False))
@pytest.mark.parametrize("spare", (0, -1))
def test_a_song_starting_as_another_is_published_gets_the_exact_room(
        manager, conn, monkeypatch, running, spare):
    # Room for two songs, or one byte less, through the real engine: the
    # published song takes its room once, while its job still runs and
    # when it has left the queue. If a new phosh-toolkit breaks the case
    # `running` with -1, its engine no longer reserves room for a
    # published file: Folder._published() must then count that file too.
    fresh = fetch(conn)
    first, second = fresh.songs[:2]
    named, go = threading.Event(), threading.Event()
    real = download_fetch.sync_directory

    def sync_directory(directory, *args, **kwargs):
        if not named.is_set():
            named.set()
            assert go.wait(15)
        return real(directory, *args, **kwargs)
    monkeypatch.setattr(download_fetch, "sync_directory", sync_directory)
    # Only the songs count: queue.json changes its size all the time.
    monkeypatch.setattr(download_storage, "used", lambda root: 0)
    manager.downloader.limit = 2 * AUDIO_BYTES + spare
    fresh.songs = [first]
    manager.download(ALBUM, ALBUM_ID, fresh)
    try:
        assert named.wait(15), "no song was published"
        if not running:
            go.set()
            wait_for(lambda: manager.downloader.get(first["id"]) is None,
                     "still queued")
        # Another collection: this one would queue the first song again.
        fresh.songs = [second]
        manager.download(ALBUM, "other", fresh)

        def ended():
            job = manager.downloader.get(second["id"])
            return job is None or job.state == FAILED
        wait_for(ended, "the second song did not end")
        job = manager.downloader.get(second["id"])
        assert (job and (job.error, job.missing)) == \
            (None if spare == 0 else (SPACE, 1))
    finally:
        go.set()


def test_a_song_published_during_the_count_is_counted(
        manager, conn, monkeypatch):
    # Its part is gone when the count looks for it, but the list of jobs
    # is from before.
    fresh = fetch(conn)
    fresh.songs = fresh.songs[:1]
    song_id = fresh.songs[0]["id"]
    begun, go = threading.Event(), threading.Event()
    request, jobs = manager.downloader.open_request, manager.downloader.jobs

    def open_request(job, *args, **kwargs):
        begun.set()
        assert go.wait(15)
        return request(job, *args, **kwargs)

    def jobs_then_publish():
        found = jobs()
        assert [job.id for job in found] == [song_id]
        go.set()
        wait_for(lambda: manager.downloader.get(song_id) is None, "still queued")
        return found
    manager.downloader.open_request = open_request
    manager.download(ALBUM, ALBUM_ID, fresh)
    try:
        assert begun.wait(15), "no song was asked for"
        monkeypatch.setattr(manager.downloader, "jobs", jobs_then_publish)
        assert in_folder(manager) == AUDIO_BYTES
    finally:
        go.set()
        monkeypatch.undo()


def test_a_song_an_earlier_run_published_counts_while_it_waits(
        manager, conn, card):
    # The app was closed between the file's name and the end of the job:
    # no engine reserves its room before the job runs again.
    manager.downloader.set_allowed(False)
    fresh = fetch(conn)
    fresh.songs = fresh.songs[:1]
    song_id = fresh.songs[0]["id"]
    manager.download(ALBUM, ALBUM_ID, fresh)
    file = card / manager.store.songs[song_id]["path"]
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(b"x" * AUDIO_BYTES)
    assert in_folder(manager) == 0
    manager.downloader.queue.get(song_id).published = True
    assert in_folder(manager) == AUDIO_BYTES


def test_a_file_of_the_user_at_a_queued_songs_name_is_not_counted(
        manager, conn, card):
    begun, go = threading.Event(), threading.Event()
    real = manager.downloader.open_request

    def open_request(job, *args, **kwargs):
        begun.set()
        assert go.wait(15)
        return real(job, *args, **kwargs)
    manager.downloader.open_request = open_request
    manager.download(ALBUM, ALBUM_ID, fetch(conn))
    try:
        assert begun.wait(15), "no song was asked for"
        for entry in manager.store.songs.values():      # running and waiting
            mine = card / entry["path"]
            mine.parent.mkdir(parents=True, exist_ok=True)
            mine.write_bytes(b"mine")
        assert in_folder(manager) == 0
    finally:
        go.set()
    # The engine refuses the names; the songs get others and count.
    run_until(finished(manager), 30)
    assert in_folder(manager) == 6 * AUDIO_BYTES


def test_removing_deletes_only_the_apps_files_and_its_empty_folders(
        manager, conn, card):
    mine = card / "Notes.txt"
    mine.write_text("mine")
    manager.download(ALBUM, ALBUM_ID, fetch(conn))
    run_until(finished(manager), 30)
    removal = manager.remove(ALBUM, ALBUM_ID)
    manager.finish_removal(removal)
    assert files(card) == ["Notes.txt"]
    assert not (card / "Harbour Lights").exists()
    assert card.is_dir()


def test_a_folder_with_other_files_stays_when_the_album_goes(manager, conn, card):
    manager.download(ALBUM, ALBUM_ID, fetch(conn))
    run_until(finished(manager), 30)
    other = card / "Harbour Lights" / "Low Tide" / "booklet.pdf"
    other.write_text("mine")
    manager.finish_removal(manager.remove(ALBUM, ALBUM_ID))
    assert files(card) == ["Harbour Lights/Low Tide/booklet.pdf"]


def test_a_missing_folder_blocks_and_songs_wait_until_it_is_back(
        manager, conn, card, tmp_path):
    manager.download(ALBUM, ALBUM_ID, fetch(conn))
    run_until(finished(manager), 30)
    first = conn.api.album(ALBUM_ID)["song"][0]["id"]
    away = tmp_path / "away"
    card.rename(away)
    manager.check_folders()
    assert manager.folder_problem() == "The download folder is not there"
    assert not manager.downloaded(first) and manager.path(first) is None
    assert manager.status(ALBUM, ALBUM_ID)[0] == offline.FAILING
    away.rename(card)
    manager.retry_folder()
    assert manager.folder_problem() is None
    assert manager.downloaded(first) and manager.path(first) is not None
    assert manager.status(ALBUM, ALBUM_ID)[0] == offline.FINISHED


def test_a_download_waits_for_a_missing_folder_and_goes_on(
        conn, card, tmp_path):
    conn.account.download_folder = str(card)
    away = tmp_path / "away"
    card.rename(away)
    manager = offline.Offline(conn)
    try:
        assert manager.folder_problem() == "The download folder is not there"
        manager.download(ALBUM, ALBUM_ID, fetch(conn))
        run_until(lambda: manager.downloader.blocked is not None, 15)
        assert not card.exists()      # never made on a card that is out
        away.rename(card)
        manager.retry_folder()
        run_until(finished(manager), 30)
        assert len(files(card)) == 6
    finally:
        manager.close()


def test_smart_downloads_use_the_folder_too(manager, conn, card):
    songs = conn.api.album(ALBUM_ID)["song"][:2]
    manager.download(SMART, SMART_ID, offline_sync.Fresh("Smart Downloads", songs, "",
                                                         {"song": songs}))
    run_until(lambda: manager.status(SMART, SMART_ID)[0] == offline.FINISHED, 30)
    assert len(files(card)) == 2


def test_the_default_stays_in_the_app(conn, tmp_path):
    manager = offline.Offline(conn)
    try:
        manager.download(ALBUM, ALBUM_ID, fetch(conn))
        run_until(finished(manager), 30)
        first = conn.api.album(ALBUM_ID)["song"][0]["id"]
        assert str(manager.path(first)).startswith(str(manager.root / "songs"))
    finally:
        manager.close()


# --- changing the folder ------------------------------------------------------

def test_a_new_folder_takes_only_new_downloads(conn, card, tmp_path):
    manager = offline.Offline(conn)
    try:
        manager.download(ALBUM, ALBUM_ID, fetch(conn))
        run_until(finished(manager), 30)
        conn.account.download_folder = str(card)
        assert manager.apply_folder()
        assert not manager.apply_folder()
        first = conn.api.album(ALBUM_ID)["song"][0]["id"]
        assert str(manager.path(first)).startswith(str(manager.root / "songs"))
        assert len(manager.movable()) == 6
        manager.download("playlist", "pl-commute", offline_sync.playlist(
            conn.api.playlist("pl-commute")))
        run_until(lambda: manager.status("playlist", "pl-commute")[0]
                  == offline.FINISHED, 30)
        assert files(card)
        assert all(p.is_file() for p in manager.root.glob("songs/*"))
    finally:
        manager.close()


def moved(manager):
    result = []
    manager.move_downloads(lambda done, total: None, result.append)
    run_until(lambda: result, 30)
    return result[0]


def test_move_downloads_copies_first_and_deletes_the_old_files_after(
        conn, card):
    manager = offline.Offline(conn)
    try:
        manager.download(ALBUM, ALBUM_ID, fetch(conn))
        run_until(finished(manager), 30)
        songs = conn.api.album(ALBUM_ID)["song"]
        conn.account.download_folder = str(card)
        manager.apply_folder()
        result = moved(manager)
        assert (result.moved, result.failed, result.stopped) == (6, 0, False)
        assert len(files(card)) == 6
        assert not list(manager.root.glob("songs/*"))
        for one in songs:
            assert manager.path(one["id"]).parent == card / "Harbour Lights" / "Low Tide"
            assert manager.path(one["id"]).stat().st_size == AUDIO_BYTES
        assert not manager.movable()
        # And back into the app.
        conn.account.download_folder = ""
        manager.apply_folder()
        assert moved(manager).moved == 6
        assert files(card) == [] and not (card / "Harbour Lights").exists()
        assert len(list(manager.root.glob("songs/*"))) == 6
        assert manager.status(ALBUM, ALBUM_ID)[0] == offline.FINISHED
    finally:
        manager.close()


def test_a_stopped_move_leaves_every_song_playable(conn, card):
    manager = offline.Offline(conn)
    try:
        manager.download(ALBUM, ALBUM_ID, fetch(conn))
        run_until(finished(manager), 30)
        conn.account.download_folder = str(card)
        manager.apply_folder()
        result = []
        stop = manager.move_downloads(lambda done, total: stop(), result.append)
        run_until(lambda: result, 30)
        assert result[0].stopped
        songs = conn.api.album(ALBUM_ID)["song"]
        assert all(manager.path(s["id"]).is_file() for s in songs)
    finally:
        manager.close()


def test_a_name_in_the_new_folder_is_not_overwritten(conn, card):
    manager = offline.Offline(conn)
    try:
        manager.download(ALBUM, ALBUM_ID, fetch(conn))
        run_until(finished(manager), 30)
        (card / "Harbour Lights" / "Low Tide").mkdir(parents=True)
        mine = card / "Harbour Lights" / "Low Tide" / "01 Morning Swell.flac"
        mine.write_bytes(b"mine")
        conn.account.download_folder = str(card)
        manager.apply_folder()
        assert moved(manager).moved == 6
        assert mine.read_bytes() == b"mine"
        assert (mine.parent / "01 Morning Swell (2).flac").is_file()
    finally:
        manager.close()


def on_second_chunk(monkeypatch, act):
    """`act()` once, in the worker, when copy_new() asks for the second
    time whether to go on: the first song's part file is on the disk.
    Returns that part's path once it was there."""
    real, asks, parts = download_publish.copy_new, [], []

    def copy_new(source, target, cancelled=None, root=None):
        def ask():
            asks.append(None)
            if len(asks) == 2:
                part = download_publish.part_path(target)
                parts.extend([part] if part.is_file() else [])
                act()
            return cancelled()
        real(source, target, ask, root)
    monkeypatch.setattr(download_publish, "copy_new", copy_new)
    return parts


def test_stop_ends_the_move_inside_a_song(conn, card, monkeypatch):
    manager = offline.Offline(conn)
    try:
        manager.download(ALBUM, ALBUM_ID, fetch(conn))
        run_until(finished(manager), 30)
        conn.account.download_folder = str(card)
        manager.apply_folder()
        result, stops = [], []
        parts = on_second_chunk(monkeypatch, lambda: stops[0]())
        begin = threading.Event()
        on_main = manager._on_main
        monkeypatch.setattr(     # the worker waits until stop() is known
            manager, "_on_main", lambda call: begin.wait(10) and on_main(call))
        stops.append(manager.move_downloads(
            lambda done, total: None, result.append))
        begin.set()
        run_until(lambda: result, 30)
        # Stopped, not failed; the part and the new folders are gone.
        assert len(parts) == 1
        assert (result[0].moved, result[0].failed, result[0].stopped) \
            == (0, 0, True)
        assert list(card.iterdir()) == []
        assert len(manager.movable()) == 6
        assert manager.status(ALBUM, ALBUM_ID)[0] == offline.FINISHED
    finally:
        manager.close()


def test_closing_ends_the_move_inside_a_song(conn, card, monkeypatch):
    manager = offline.Offline(conn)
    reached, closed = threading.Event(), threading.Event()
    try:
        manager.download(ALBUM, ALBUM_ID, fetch(conn))
        run_until(finished(manager), 30)
        conn.account.download_folder = str(card)
        manager.apply_folder()
        parts = on_second_chunk(
            monkeypatch, lambda: (reached.set(), closed.wait(10)))
        manager.move_downloads(lambda done, total: None, lambda result: None)
        run_until(reached.is_set, 30)
    finally:
        manager.close()
        closed.set()
    run_until(lambda: not [t for t in threading.enumerate()
                           if t.name == "download-move"], 10)
    assert len(parts) == 1
    assert list(card.iterdir()) == []
    assert len(list(manager.root.glob("songs/*"))) == 6


def test_a_folder_that_goes_away_during_the_move_is_not_made_again(
        conn, card, monkeypatch):
    """The card is taken out between the choice of the name and the
    copy: no folder in its place on the phone's own storage."""
    manager = offline.Offline(conn)
    try:
        manager.download(ALBUM, ALBUM_ID, fetch(conn))
        run_until(finished(manager), 30)
        conn.account.download_folder = str(card)
        manager.apply_folder()
        real = download_publish.copy_new

        def copy_new(*args, **kwargs):
            if card.is_dir():
                card.rmdir()
            real(*args, **kwargs)
        monkeypatch.setattr(download_publish, "copy_new", copy_new)
        result = moved(manager)
        assert (result.moved, result.failed, result.stopped) == (0, 1, False)
        assert not card.exists()
        assert len(list(manager.root.glob("songs/*"))) == 6
    finally:
        manager.close()


def test_the_old_file_goes_only_when_the_new_name_is_on_the_disk(
        conn, card, monkeypatch):
    """The directory is synced after the copy got its name; if that
    fails, the song stays where it was. (A fake os.fsync: no real card,
    no real power cut.)"""
    manager = offline.Offline(conn)
    try:
        manager.download(ALBUM, ALBUM_ID, fetch(conn))
        run_until(finished(manager), 30)
        conn.account.download_folder = str(card)
        manager.apply_folder()
        real = os.fsync

        def fsync(fd):
            path = os.readlink(f"/proc/self/fd/{fd}")
            if os.path.isdir(path) and path.startswith(str(card)):
                raise OSError(errno.EIO, "Input/output error")
            real(fd)
        monkeypatch.setattr(os, "fsync", fsync)
        result = moved(manager)
        assert (result.moved, result.failed) == (0, 6)
        assert files(card) == []
        assert len(list(manager.root.glob("songs/*"))) == 6
    finally:
        manager.close()


def test_a_second_move_waits_for_the_song_of_the_stopped_one(
        conn, card, monkeypatch):
    """Stop closes the dialog while the last sync of a song still runs
    on a slow card, and the user moves again: two workers on one song
    would use one part and one name, and copy_new() of the second
    removes what the first has just moved. (The slow card is a fake
    os.fsync.)"""
    manager = offline.Offline(conn)
    syncing, second, first_done = (threading.Event() for _ in range(3))
    try:
        manager.download(ALBUM, ALBUM_ID, fetch(conn))
        run_until(finished(manager), 30)
        songs = conn.api.album(ALBUM_ID)["song"]
        conn.account.download_folder = str(card)
        manager.apply_folder()
        real_copy, real_sync, copies = download_publish.copy_new, os.fsync, []

        def copy_new(source, target, cancelled=None, root=None):
            copies.append(target)
            asks = []

            def ask():
                asks.append(None)
                if len(copies) == 2 and len(asks) == 2:
                    second.set()
                    first_done.wait(5)
                return cancelled()
            real_copy(source, target, ask, root)

        def fsync(fd):
            if not syncing.is_set():
                syncing.set()
                second.wait(1)      # not reached: the second one waits
            real_sync(fd)
        monkeypatch.setattr(download_publish, "copy_new", copy_new)
        monkeypatch.setattr(os, "fsync", fsync)
        one, two = [], []
        stop = manager.move_downloads(
            lambda done, total: None,
            lambda result: (one.append(result), first_done.set()))
        run_until(syncing.is_set, 30)
        stop()
        manager.move_downloads(lambda done, total: None, two.append)
        run_until(lambda: one and two, 30)
        assert (one[0].moved, one[0].stopped) == (1, True)
        assert (two[0].moved, two[0].failed) == (5, 0)
        assert all(manager.path(s["id"]).stat().st_size == AUDIO_BYTES
                   for s in songs)
        assert len(files(card)) == 6
    finally:
        manager.close()


def appear_during_copy(monkeypatch, wanted):
    """The user's file comes while the first song is being copied: its
    data is written, its name not given yet."""
    real = os.fsync

    def fsync(fd):
        if wanted.parent.is_dir() and not wanted.exists():
            wanted.write_bytes(b"mine")
        real(fd)
    monkeypatch.setattr(os, "fsync", fsync)


@pytest.mark.parametrize("no_links", [False, True])
def test_a_file_that_appears_during_the_move_is_kept(
        conn, card, monkeypatch, no_links):
    if no_links:
        def refuse(*args, **kwargs):
            raise PermissionError(1, "Operation not permitted")
        monkeypatch.setattr(os, "link", refuse)
    manager = offline.Offline(conn)
    try:
        manager.download(ALBUM, ALBUM_ID, fetch(conn))
        run_until(finished(manager), 30)
        songs = conn.api.album(ALBUM_ID)["song"]
        mine = card / "Harbour Lights" / "Low Tide" / "01 Morning Swell.flac"
        appear_during_copy(monkeypatch, mine)
        conn.account.download_folder = str(card)
        manager.apply_folder()
        result = moved(manager)
        assert (result.moved, result.failed) == (6, 0)
        assert mine.read_bytes() == b"mine"
        moved_song = mine.parent / "01 Morning Swell (2).flac"
        assert moved_song.stat().st_size == AUDIO_BYTES
        assert not [f for f in card.rglob("*") if f.name.endswith(".part")]
        assert not list(manager.root.glob("songs/*"))
        assert all(manager.path(s["id"]).is_file() for s in songs)
    finally:
        manager.close()


def test_a_taken_name_in_the_app_keeps_the_song_where_it_is(conn, card):
    manager = offline.Offline(conn)
    try:
        manager.download(ALBUM, ALBUM_ID, fetch(conn))
        run_until(finished(manager), 30)
        conn.account.download_folder = str(card)
        manager.apply_folder()
        assert moved(manager).moved == 6
        conn.account.download_folder = ""
        manager.apply_folder()
        song_id = manager.movable()[0]
        _source, target, _folder, _rel = manager.store.plan_move(
            song_id, manager.store.names())
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"in the way")
        old = manager.path(song_id)
        result = moved(manager)
        assert (result.moved, result.failed) == (5, 0)
        assert target.read_bytes() == b"in the way"
        assert manager.path(song_id) == old and old.is_file()
    finally:
        manager.close()


def test_a_file_that_appears_at_a_songs_name_is_not_replaced(manager, conn, card):
    """The name was free when it was chosen and when the download began;
    the user's file came before the song was done (toolkit `exists`):
    the song takes the next name, nothing is replaced, no part is left,
    no failure."""
    begun, go = {}, threading.Event()
    real = manager.downloader.open_request

    def open_request(job, *args, **kwargs):
        # No song arrives before the user's file is there (#182).
        begun.setdefault(job.id, job.target)
        assert go.wait(10), "the user's file was not written"
        return real(job, *args, **kwargs)
    manager.downloader.open_request = open_request
    manager.download(ALBUM, ALBUM_ID, fetch(conn))
    songs = manager.store.songs
    song_id = next(iter(songs))
    run_until(lambda: song_id in begun, 10)
    wanted = card / songs[song_id]["path"]
    assert begun[song_id] == songs[song_id]["path"] and not wanted.exists()
    wanted.parent.mkdir(parents=True, exist_ok=True)
    wanted.write_bytes(b"mine")
    go.set()
    run_until(finished(manager), 30)
    assert wanted.read_bytes() == b"mine"
    placed = card / songs[song_id]["path"]
    assert placed != wanted and placed.name == wanted.stem + " (2).flac"
    assert placed.stat().st_size == AUDIO_BYTES
    assert manager.path(song_id) == placed
    assert not [f for f in card.rglob("*") if f.name.endswith(".part")]
    assert manager.downloader.jobs() == []


def test_the_free_space_is_measured_on_the_folders_disk(manager, card):
    assert manager.downloader.root == card
    assert manager.downloader.external
    numbers = manager.storage()
    assert numbers["free"] > 0 and os.path.isdir(card)
