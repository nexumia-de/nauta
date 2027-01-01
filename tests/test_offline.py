"""Downloads for offline listening through the real engine, the real
connection and the demo server (docs/offline.md): collections are
downloaded and shared, follow changes, can be taken back, fall back to
`stream` where the server forbids downloads, and play from their file."""
import json
import threading

import pytest
from gi.repository import Gio, GLib
from phosh_toolkit import router
from phosh_toolkit.download_fetch import SPACE
from phosh_toolkit.download_queue import DONE, FAILED, PAUSED, QUEUED, Job, Queue
from phosh_toolkit.http import AUTH, HttpError

from conftest import run_until
from nauta import connection, keyring, offline, offline_sync, settings
from nauta.demo import AUDIO_BYTES, PASSWORD
from nauta.offline_fetch import Source
from nauta.offline_store import ALBUM, LIKED, LIKED_ID, PLAYLIST

ALBUM_ID = "al-195308cfb6d233b94d9b"      # Low Tide, six songs
PLAYLIST_ID = "pl-commute"


@pytest.fixture
def conn(demo, monkeypatch):
    monkeypatch.setattr(router.network, "current_ssids", lambda: None)
    monkeypatch.setattr(offline.download_network, "metered", lambda monitor=None: False)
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
def manager(conn):
    m = offline.Offline(conn)
    yield m
    m.close()


def fetch(conn, kind, item_id):
    """The collection as a page would hand it over, read in the test."""
    if kind == ALBUM:
        return offline_sync.album(conn.api.album(item_id))
    if kind == PLAYLIST:
        return offline_sync.playlist(conn.api.playlist(item_id))
    return offline_sync.liked(conn.api.starred())


def finished(manager, kind, item_id):
    return lambda: manager.status(kind, item_id)[0] == offline.FINISHED


def test_an_album_is_downloaded_whole(manager, conn, demo):
    manager.download(ALBUM, ALBUM_ID, fetch(conn, ALBUM, ALBUM_ID))
    assert manager.status(ALBUM, ALBUM_ID)[0] in (offline.WORKING, offline.FINISHED)
    run_until(finished(manager, ALBUM, ALBUM_ID), 30)

    songs = conn.api.album(ALBUM_ID)["song"]
    assert manager.status(ALBUM, ALBUM_ID) == (offline.FINISHED, len(songs), len(songs))
    for song in songs:
        path = manager.path(song["id"])
        assert path.stat().st_size == AUDIO_BYTES == song["size"]
        assert path.read_bytes() == demo.audio(song["id"])
        assert manager.uri(song["id"]).startswith("file://")
    # The page's data is kept for browsing, and no file has a part left.
    assert manager.store.snapshot(f"album:{ALBUM_ID}")["song"][0]["id"] == songs[0]["id"]
    assert not list(manager.root.rglob("*.part*"))


def test_downloads_finish_while_frames_are_slow(manager, conn, slow_frames):
    # The engine's workers hand each change over at default priority; as
    # idle sources they never ran while a window kept redrawing (#98).
    changes = []
    manager.connect("changed", lambda m: changes.append(True))
    manager.download(ALBUM, ALBUM_ID, fetch(conn, ALBUM, ALBUM_ID))
    run_until(finished(manager, ALBUM, ALBUM_ID), 30)
    assert changes


def test_the_streaming_notice_arrives_while_frames_are_slow(manager, slow_frames):
    problems = []
    manager.connect("problem", lambda m, text: problems.append(text))
    manager._on_streaming()
    run_until(lambda: problems, 3)


def test_credentials_stay_in_the_request_body(manager, conn, demo):
    manager.download(ALBUM, ALBUM_ID, fetch(conn, ALBUM, ALBUM_ID))
    run_until(finished(manager, ALBUM, ALBUM_ID), 30)
    downloads = [r for r in demo.requests if "/rest/download" in r[1]]
    assert len(downloads) == 6
    for method, path, form in downloads:
        assert method == "POST" and "demo" not in path and "u=" not in path
        assert form["format"] == "raw" and form["u"] == "robin" and "t" in form
    assert not [r for r in demo.requests if "/rest/stream" in r[1]]
    for name in ("offline.json", "queue.json"):
        assert PASSWORD not in (manager.root / name).read_text()


def test_a_song_in_two_collections_is_downloaded_once(manager, conn, demo):
    manager.download(ALBUM, ALBUM_ID, fetch(conn, ALBUM, ALBUM_ID))
    run_until(finished(manager, ALBUM, ALBUM_ID), 30)
    shared = conn.api.album(ALBUM_ID)["song"][0]
    before = len([r for r in demo.requests if "/rest/download" in r[1]])
    demo.playlists[0]["entries"][0] = shared["id"]
    manager.download(PLAYLIST, PLAYLIST_ID, fetch(conn, PLAYLIST, PLAYLIST_ID))
    run_until(finished(manager, PLAYLIST, PLAYLIST_ID), 30)
    after = len([r for r in demo.requests if "/rest/download" in r[1]])
    assert after - before == manager.status(PLAYLIST, PLAYLIST_ID)[2] - 1

    removal = manager.remove(ALBUM, ALBUM_ID)
    manager.finish_removal(removal)
    assert manager.downloaded(shared["id"]) and manager.path(shared["id"]).exists()


def test_removing_acts_at_once_and_can_be_undone(manager, conn):
    manager.download(ALBUM, ALBUM_ID, fetch(conn, ALBUM, ALBUM_ID))
    run_until(finished(manager, ALBUM, ALBUM_ID), 30)
    song_id = conn.api.album(ALBUM_ID)["song"][0]["id"]
    path = manager.path(song_id)

    removal = manager.remove(ALBUM, ALBUM_ID)
    assert manager.status(ALBUM, ALBUM_ID)[0] == offline.NONE
    assert not manager.downloaded(song_id) and path.exists()    # files wait for the toast
    manager.undo(removal)
    assert manager.status(ALBUM, ALBUM_ID)[0] == offline.FINISHED

    removal = manager.remove(ALBUM, ALBUM_ID)
    manager.finish_removal(removal)
    assert not path.exists()


@pytest.mark.parametrize("every", [False, True])
@pytest.mark.parametrize("kind, item_id", [(PLAYLIST, PLAYLIST_ID), (LIKED, LIKED_ID)])
def test_undo_reads_what_changed_since_the_removal(
        manager, conn, demo, kind, item_id, every):
    """#209: no sync reads a collection while its toast offers Undo."""
    manager.download(kind, item_id, fetch(conn, kind, item_id))
    songs = manager.store.get(kind, item_id)["songs"]
    new = next(s for s in demo.songs if s not in songs)
    removals = manager.remove_all() if every else [manager.remove(kind, item_id)]
    if kind == PLAYLIST:
        conn.api.update_playlist(PLAYLIST_ID, add=[new])
    else:
        demo.starred.add(new)
    manager.sync()
    if every:
        manager.undo_all(removals)
    else:
        manager.undo(removals[0])
    run_until(lambda: new in manager.store.get(kind, item_id)["songs"], 10)
    run_until(lambda: manager.downloaded(new), 30)


def test_a_changed_playlist_adds_and_removes_songs(manager, conn, demo):
    manager.download(PLAYLIST, PLAYLIST_ID, fetch(conn, PLAYLIST, PLAYLIST_ID))
    run_until(finished(manager, PLAYLIST, PLAYLIST_ID), 30)
    entries = demo.playlists[0]["entries"]
    gone, new = entries[0], next(s for s in demo.songs if s not in entries)
    path = manager.path(gone)

    conn.api.update_playlist(PLAYLIST_ID, add=[new], remove=[0])
    manager.sync()
    run_until(lambda: manager.downloaded(new) and not manager.downloaded(gone), 30)
    assert not path.exists()
    assert manager.status(PLAYLIST, PLAYLIST_ID)[1:] == (len(entries), len(entries))


def test_an_unchanged_playlist_is_not_read_again(manager, conn, demo):
    manager.download(PLAYLIST, PLAYLIST_ID, fetch(conn, PLAYLIST, PLAYLIST_ID))
    run_until(finished(manager, PLAYLIST, PLAYLIST_ID), 30)
    record = manager.store.get(PLAYLIST, PLAYLIST_ID)
    assert offline_sync.fetch(conn.api, record, True) is None
    assert offline_sync.fetch(conn.api, record, False) is not None


def test_liked_songs_follow_new_likes(conn, demo):
    from nauta.favourites import Favourites
    favourites = Favourites(conn)
    manager = offline.Offline(conn, favourites)
    try:
        manager.download(LIKED, LIKED_ID, fetch(conn, LIKED, LIKED_ID))
        run_until(finished(manager, LIKED, LIKED_ID), 30)
        liked = {s["id"] for s in conn.api.starred()["song"]}
        assert all(manager.downloaded(i) for i in liked)

        new = next(s for s in demo.songs if s not in liked)
        favourites.set_liked("song", {"id": new}, True)
        run_until(lambda: manager.downloaded(new), 30)
        favourites.set_liked("song", {"id": new}, False)
        run_until(lambda: not manager.downloaded(new), 30)
    finally:
        manager.close()


def test_the_stream_call_is_the_fallback_when_downloads_are_off(manager, conn, demo):
    demo.downloads_enabled = False
    problems = []
    manager.connect("problem", lambda m, message: problems.append(message))
    manager.download(ALBUM, ALBUM_ID, fetch(conn, ALBUM, ALBUM_ID))
    run_until(finished(manager, ALBUM, ALBUM_ID), 30)
    assert len([r for r in demo.requests if "/rest/stream" in r[1]]) == 6
    # Both workers may ask `download` before the first refusal switches
    # to stream (Source._switch); after that every song streams.
    asked = len([r for r in demo.requests if "/rest/download" in r[1]])
    assert 1 <= asked <= offline.WORKERS
    assert len(problems) == 1 and "streaming" in problems[0]
    assert all(r[2]["format"] == "raw" for r in demo.requests if "/rest/stream" in r[1])


def test_nothing_downloads_on_a_metered_network(conn, demo, monkeypatch):
    monkeypatch.setattr(offline.download_network, "metered", lambda monitor=None: True)
    manager = offline.Offline(conn)
    try:
        manager.download(ALBUM, ALBUM_ID, fetch(conn, ALBUM, ALBUM_ID))
        state = manager.status(ALBUM, ALBUM_ID)
        assert state[0] == offline.WAITING and state[1] == 0
        assert manager.waiting_for == "Waiting for Wi-Fi"
        monkeypatch.setattr(offline.download_network, "metered", lambda monitor=None: False)
        manager.update_network()
        run_until(finished(manager, ALBUM, ALBUM_ID), 30)
    finally:
        manager.close()


def test_a_download_goes_on_after_a_restart(conn, demo, monkeypatch):
    monkeypatch.setattr(offline.download_network, "metered", lambda monitor=None: True)
    manager = offline.Offline(conn)
    manager.download(ALBUM, ALBUM_ID, fetch(conn, ALBUM, ALBUM_ID))
    manager.close()
    monkeypatch.setattr(offline.download_network, "metered", lambda monitor=None: False)
    again = offline.Offline(conn)
    try:
        assert again.status(ALBUM, ALBUM_ID)[0] != offline.NONE
        run_until(finished(again, ALBUM, ALBUM_ID), 30)
    finally:
        again.close()


def test_cover_and_lyrics_are_saved_with_the_songs(manager, conn):
    manager.download(ALBUM, ALBUM_ID, fetch(conn, ALBUM, ALBUM_ID))
    run_until(finished(manager, ALBUM, ALBUM_ID), 30)
    songs = conn.api.album(ALBUM_ID)["song"]
    run_until(lambda: all(manager.extras.lyrics_path(s["id"]).exists() for s in songs)
              and manager.extras.cover_path(songs[0]["coverArt"]).exists(), 30)
    assert manager.extras.cover_path(songs[0]["coverArt"]).read_bytes()[:4] == b"\x89PNG"
    lyrics = json.loads(manager.extras.lyrics_path("tr-a4151fee60ea58667850").read_text())
    assert lyrics and lyrics[0]["line"]


def test_a_refused_request_is_reported_as_an_error(conn, demo):
    # A song that is not on the server: the engine fails the job, the
    # collection stays unfinished, nothing is left half written.
    manager = offline.Offline(conn)
    try:
        fresh = offline_sync.Fresh("Ghost", [{"id": "tr-ghost", "size": 5,
                                              "suffix": "mp3"}])
        manager.download(ALBUM, "ghost", fresh)
        run_until(lambda: manager.status(ALBUM, "ghost")[0] == offline.FAILING, 30)
        assert not list(manager.root.rglob("*.part"))
    finally:
        manager.close()


def test_a_broken_index_does_not_delete_the_songs(conn, tmp_path):
    """Unreadable (damaged, or written by a newer version): the files
    stay, so downloading the collection again finds them."""
    first = offline.Offline(conn, root=tmp_path)
    first.download(ALBUM, ALBUM_ID, fetch(conn, ALBUM, ALBUM_ID))
    run_until(finished(first, ALBUM, ALBUM_ID), 30)
    first.close()
    files = sorted((tmp_path / "songs").iterdir())
    (tmp_path / "offline.json").write_text('{"version": 99}')
    again = offline.Offline(conn, root=tmp_path)
    again.close()
    # Not on the start after that either: nothing has brought the
    # collections back yet.
    third = offline.Offline(conn, root=tmp_path)
    try:
        assert sorted((tmp_path / "songs").iterdir()) == files
    finally:
        third.close()


def test_the_network_monitor_is_asked_only_for_wifi(conn, monkeypatch):
    """In the Flatpak the first look at the monitor goes through the
    network portal; the demo (any network) must not wait for it."""
    asked = []
    monkeypatch.setattr(offline.download_network, "metered",
                        lambda monitor=None: asked.append(monitor) or False)
    conn.account.download_on = "any"
    m = offline.Offline(conn)
    try:
        assert m.downloader.allowed and not asked and m._monitor is None
        conn.account.download_on = "wifi"
        m.update_network()
        assert asked and m._monitor is not None
    finally:
        m.close()


def test_an_error_answer_of_the_stream_fallback_is_not_saved(conn, demo):
    """Downloads off and the song gone: `stream` answers a Subsonic
    error, which must not become the song's file."""
    demo.downloads_enabled = False
    manager = offline.Offline(conn)
    try:
        fresh = offline_sync.Fresh("Ghost", [{"id": "tr-ghost", "suffix": "mp3"}])
        manager.download(ALBUM, "ghost", fresh)
        run_until(lambda: manager.status(ALBUM, "ghost")[0] == offline.FAILING, 30)
        assert not manager.downloaded("tr-ghost")
        assert not list((manager.root / "songs").glob("*"))
    finally:
        manager.close()


def test_a_blocked_queue_shows_as_failing(manager, conn, monkeypatch):
    manager.download(ALBUM, ALBUM_ID, fetch(conn, ALBUM, ALBUM_ID))
    monkeypatch.setattr(type(manager.downloader), "blocked",
                        property(lambda d: object()))
    assert manager.status(ALBUM, ALBUM_ID)[0] == offline.FAILING


def test_a_like_syncs_only_liked_songs(conn, demo):
    from nauta.favourites import Favourites
    favourites = Favourites(conn)
    manager = offline.Offline(conn, favourites)
    try:
        manager.download(ALBUM, ALBUM_ID, fetch(conn, ALBUM, ALBUM_ID))
        manager.download(LIKED, LIKED_ID, fetch(conn, LIKED, LIKED_ID))
        run_until(lambda: not manager.updates.running, 10)
        demo.requests.clear()
        liked = manager.store.get(LIKED, LIKED_ID)["songs"]
        new = next(s for s in demo.songs if s not in liked)
        favourites.set_liked("song", {"id": new}, True)
        run_until(lambda: new in manager.store.get(LIKED, LIKED_ID)["songs"], 30)
        assert [r for r in demo.requests if "/rest/getStarred2" in r[1]]
        assert not [r for r in demo.requests if "/rest/getAlbum" in r[1]]
    finally:
        manager.close()


def test_a_closed_manager_syncs_no_more(manager, conn, demo):
    manager.download(ALBUM, ALBUM_ID, fetch(conn, ALBUM, ALBUM_ID))
    manager.close()
    demo.requests.clear()
    manager.sync()
    assert not manager.updates.running and not demo.requests


def test_without_a_route_the_button_waits_for_the_server(manager, conn, monkeypatch):
    monkeypatch.setattr(conn, "state", "offline")
    manager.update_network()
    assert manager.waiting_for == "Waiting for the server"


def test_the_refusal_is_told_once_when_both_workers_meet_it(conn):
    """Both workers get error 50 at the same time."""
    refused = json.dumps({"subsonic-response": {
        "status": "failed", "error": {"code": 50, "message": "downloads are disabled"}}})
    both = threading.Barrier(2, timeout=5)

    def open_request(method, url, headers, body, content_type, cancellable=None):
        if "/rest/download" in url:
            both.wait()
            data, kind = refused.encode(), "application/json"
        else:
            data, kind = b"music", "audio/flac"
        return 200, {"Content-Type": kind}, Gio.MemoryInputStream.new_from_bytes(
            GLib.Bytes.new(data))

    conn.api.http.open = open_request
    told = []
    source = Source(conn, lambda: told.append(True))
    workers = [threading.Thread(target=source.open, args=(Job(i, "songs/" + i), {}))
               for i in ("a", "b")]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(10)
    assert told == [True] and source.streaming


def test_a_sync_asked_for_during_another_keeps_its_kinds(manager, conn, demo):
    manager.download(ALBUM, ALBUM_ID, fetch(conn, ALBUM, ALBUM_ID))
    manager.download(LIKED, LIKED_ID, fetch(conn, LIKED, LIKED_ID))
    run_until(lambda: not manager.updates.running, 10)
    demo.requests.clear()
    manager.sync((ALBUM,))
    manager.sync((LIKED,))      # waits for the album
    run_until(lambda: not manager.updates.running
              and [r for r in demo.requests if "/rest/getStarred2" in r[1]], 30)
    assert len([r for r in demo.requests if "/rest/getAlbum" in r[1]]) == 1


def test_queuing_a_collection_wakes_the_rows_once(manager, conn):
    manager.downloader.set_allowed(False)
    changes = []
    manager.connect("changed", lambda m: changes.append(True))
    manager.download(ALBUM, ALBUM_ID, fetch(conn, ALBUM, ALBUM_ID))
    context = GLib.MainContext.default()
    while context.pending():
        context.iteration(False)
    # download() itself, then one for the six songs the engine queued.
    assert len(changes) == 2


def test_a_large_playlist_is_queued_with_one_write(manager, conn, monkeypatch):
    manager.downloader.set_allowed(False)
    song = fetch(conn, ALBUM, ALBUM_ID).songs[0]
    songs = [{**song, "id": f"tr-{n}", "title": f"Song {n}"} for n in range(300)]
    writes = []
    real = Queue.save
    monkeypatch.setattr(Queue, "save",
                        lambda queue: writes.append(len(queue)) or real(queue))
    manager.download(PLAYLIST, "pl-large", offline_sync.Fresh("Large", songs))
    assert writes == [300]
    assert [job.id for job in manager.downloader.jobs()] == [s["id"] for s in songs]
    # A song the server replaced: its old job goes before the new one comes.
    songs[7] = {**songs[7], "size": 12345}
    manager.download(PLAYLIST, "pl-large", offline_sync.Fresh("Large", songs))
    assert writes == [300, 299, 300]
    assert manager.downloader.get("tr-7").size == 12345


@pytest.fixture
def large(manager, conn, monkeypatch):
    """A playlist of 300 songs that waits in the queue: its songs and the
    list of the queue's length at each write of its file from now on."""
    manager.downloader.set_allowed(False)
    song = fetch(conn, ALBUM, ALBUM_ID).songs[0]
    songs = [{**song, "id": f"tr-{n}", "title": f"Song {n}"} for n in range(300)]
    manager.download(PLAYLIST, "pl-large", offline_sync.Fresh("Large", songs))
    writes = []
    real = Queue.save
    monkeypatch.setattr(Queue, "save",
                        lambda queue: writes.append(len(queue)) or real(queue))
    return songs, writes


def test_a_large_queued_playlist_is_removed_with_one_write(manager, large):
    songs, writes = large
    removal = manager.remove(PLAYLIST, "pl-large")
    assert writes == [0] and manager.downloader.jobs() == []
    manager.undo(removal)
    assert writes == [0, 300]
    assert [job.id for job in manager.downloader.jobs()] == [s["id"] for s in songs]
    manager.finish_removal(manager.remove(PLAYLIST, "pl-large"))
    assert writes == [0, 300, 0]    # nothing is left to cancel at the end


def test_songs_replaced_on_the_server_leave_the_queue_with_one_write(manager, large):
    songs, writes = large
    # All files are others now: every old job goes before the new ones come.
    songs = [{**s, "size": 12345} for s in songs]
    manager.download(PLAYLIST, "pl-large", offline_sync.Fresh("Large", songs))
    assert writes == [0, 300]
    assert {job.size for job in manager.downloader.jobs()} == {12345}


def test_songs_taken_off_a_playlist_leave_the_queue_with_one_write(manager, large):
    songs, writes = large
    manager.download(PLAYLIST, "pl-large", offline_sync.Fresh("Large", songs[:10]))
    assert writes == [10]
    assert [job.id for job in manager.downloader.jobs()] == [s["id"] for s in songs[:10]]


def test_jobs_nobody_wants_leave_the_queue_with_one_write(manager, large):
    _songs, writes = large
    manager.store.remove_collection(PLAYLIST, "pl-large")
    manager._resume_queue()
    assert writes == [0] and manager.downloader.jobs() == []


def test_a_large_queued_playlist_is_paused_and_resumed_with_one_write(manager, large):
    _songs, writes = large
    manager.pause_collection(PLAYLIST, "pl-large")
    assert writes == [300]
    assert {job.state for job in manager.downloader.jobs()} == {PAUSED}
    manager.resume_collection(PLAYLIST, "pl-large")
    assert writes == [300, 300]
    assert {job.state for job in manager.downloader.jobs()} == {QUEUED}


def fail(manager, song_ids, kind):
    for song_id in song_ids:
        job = manager.downloader.queue.get(song_id)
        job.state, job.error = FAILED, kind


def test_songs_that_waited_for_space_are_queued_again_with_one_write(manager, large):
    songs, writes = large
    ids = [s["id"] for s in songs]
    fail(manager, ids[:200], SPACE)
    fail(manager, ids[200:250], "http")
    manager.retry_space()
    assert writes == [300]
    # A song that failed for another reason is not tried again.
    assert [job.id for job in manager.downloader.jobs()
            if job.state == FAILED] == ids[200:250]


def test_a_retry_after_a_block_is_one_write_and_leaves_what_the_user_paused(
        manager, large):
    songs, writes = large
    ids = [s["id"] for s in songs]
    manager.downloader.pause_many(ids[:10])
    fail(manager, ids[10:], "http")
    manager.downloader._blocked = HttpError(AUTH, "signed out")
    writes.clear()
    manager.retry_unpaused()
    assert writes == [300] and manager.downloader.blocked is None
    assert [job.id for job in manager.downloader.jobs()
            if job.state == PAUSED] == ids[:10]
    assert {job.state for job in manager.downloader.jobs()} == {PAUSED, QUEUED}
    # With every song paused only the block goes.
    manager.downloader.pause_many(ids)
    manager.downloader._blocked = HttpError(AUTH, "signed out")
    writes.clear()
    manager.retry_unpaused()
    assert writes == [] and manager.downloader.blocked is None
    assert {job.state for job in manager.downloader.jobs()} == {PAUSED}


@pytest.mark.parametrize("change", [{"suffix": "ogg"}, {"size": 12345}])
def test_a_file_finished_after_the_song_was_replaced_does_not_count(
        manager, conn, change):
    """The old job's "done" was on its way when a sync saw the new file."""
    manager.downloader.set_allowed(False)
    fresh = fetch(conn, ALBUM, ALBUM_ID)
    manager.download(ALBUM, ALBUM_ID, fresh)
    song_id = fresh.songs[0]["id"]
    entry = manager.store.songs[song_id]
    old = Job(song_id, manager.store.target(song_id),
              size=entry["size"] or None, state=DONE)
    fresh.songs[0] = {**fresh.songs[0], **change}
    manager.download(ALBUM, ALBUM_ID, fresh)
    manager._on_job(old)
    assert not manager.downloaded(song_id)
    assert manager.downloader.get(song_id) is not None


def test_the_cancellable_reaches_the_http_request(conn):
    """Stop, pause, cancel and network off end a request that still
    waits for its headers."""
    seen = []

    def open_request(method, url, headers, body, content_type, cancellable=None):
        seen.append(cancellable)
        return 200, {"Content-Type": "audio/flac"}, Gio.MemoryInputStream.new_from_bytes(
            GLib.Bytes.new(b"music"))

    conn.api.http.open = open_request
    cancellable = Gio.Cancellable()
    Source(conn).open(Job("a", "songs/a"), {}, cancellable)
    assert seen == [cancellable]
