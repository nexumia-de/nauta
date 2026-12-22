"""Smart downloads through the real engine, connection and demo server
(docs/smart-downloads.md): what is chosen and downloaded, plays on this
phone first, switching off, songs to keep, and making room for the
user's own downloads."""
from phosh_toolkit.download_fetch import SPACE
from phosh_toolkit.download_queue import FAILED

from conftest import run_until
from nauta import offline, smart
from nauta.demo import AUDIO_BYTES
from nauta.offline_store import ALBUM, SMART, SMART_ID
from test_offline import ALBUM_ID, conn, fetch, finished, manager  # noqa: F401

# Lanterns, the most played demo album: its first song is played most.
TOP = "Lanterns"


def switch_on(manager, conn, songs=10):
    conn.account.smart_downloads = True
    conn.account.smart_songs = songs
    manager.smart.refresh(full=True)
    run_until(lambda: not manager.smart.fetching
              and manager.store.get(SMART, SMART_ID) is not None
              and manager.status(SMART, SMART_ID)[0] == offline.FINISHED, 30)


def kept(manager):
    return manager.store.get(SMART, SMART_ID)["songs"]


def test_off_by_default_and_nothing_is_asked(manager, conn, demo):
    assert not conn.account.smart_downloads
    manager.smart.refresh(full=True)
    assert manager.store.get(SMART, SMART_ID) is None
    assert not [r for r in demo.requests if "getAlbumList2" in r[1]]


def test_the_most_played_songs_are_kept(manager, conn, demo):
    switch_on(manager, conn)
    songs = manager.smart.songs()
    assert len(songs) == 10 and kept(manager) == [s["id"] for s in songs]
    counts = [demo.songs[s["id"]]["playCount"] for s in songs]
    assert counts == sorted(counts, reverse=True)
    assert songs[0]["album"] == TOP
    for song in songs:
        assert manager.path(song["id"]).stat().st_size == AUDIO_BYTES
    # One full refresh a day: the next one asks the server nothing.
    asked = len(demo.requests)
    manager.smart.refresh()
    assert len([r for r in demo.requests[asked:] if "getAlbum" in r[1]]) == 0


def test_songs_played_on_this_phone_come_first(manager, conn, demo):
    played = demo.album_songs(ALBUM_ID)[2]      # Low Tide: never played on the server
    manager.played(played)
    switch_on(manager, conn, songs=5)
    assert kept(manager)[0] == played["id"] and len(kept(manager)) == 5
    # The history is kept for the next start.
    assert '"' + played["id"] + '"' in (manager.root / "history.json").read_text()


def test_switching_off_removes_them_and_fewer_songs_drop_the_rest(manager, conn):
    switch_on(manager, conn, songs=10)
    before = list(kept(manager))
    conn.account.smart_songs = 4
    manager.smart.refresh()
    assert kept(manager) == before[:4]
    assert all(manager.path(i) is None for i in before[4:])

    conn.account.smart_downloads = False
    manager.smart.refresh()
    assert manager.store.get(SMART, SMART_ID) is None
    assert all(manager.path(i) is None for i in before)


def test_songs_the_user_downloaded_are_not_kept_twice(manager, conn, demo):
    lanterns = next(a["id"] for a in demo.albums.values() if a["name"] == TOP)
    manager.download(ALBUM, lanterns, fetch(conn, ALBUM, lanterns))
    run_until(finished(manager, ALBUM, lanterns), 30)
    switch_on(manager, conn)
    album = {s["id"] for s in demo.album_songs(lanterns)}
    assert not album & set(kept(manager)) and len(kept(manager)) == 10
    # Remove All and the list are for what the user downloaded.
    assert [c["kind"] for c in manager.collections()] == [ALBUM]
    removals = manager.remove_all()
    assert [r.record["kind"] for r in removals] == [ALBUM]
    manager.finish_all(removals)
    assert manager.status(SMART, SMART_ID)[0] == offline.FINISHED
    numbers = manager.storage()
    assert numbers["smart"] >= 10 * AUDIO_BYTES


def test_the_users_download_takes_the_room_of_smart_downloads(manager, conn, demo):
    switch_on(manager, conn, songs=10)
    played_last = kept(manager)[-1]
    manager.played(demo.songs[played_last])
    # Room for two more songs, the album has six.
    manager.downloader.limit = manager.downloader.used() + 2 * AUDIO_BYTES + 1000
    manager.download(ALBUM, ALBUM_ID, fetch(conn, ALBUM, ALBUM_ID))
    run_until(finished(manager, ALBUM, ALBUM_ID), 30)

    left = kept(manager)
    assert 0 < len(left) < 10
    # The song played on this phone is the last to go.
    assert played_last in left
    assert all(manager.path(i) is not None for i in left)


def test_free_up_space_off_keeps_them_and_the_album_waits(manager, conn):
    switch_on(manager, conn, songs=10)
    conn.account.free_up_space = False
    manager.downloader.limit = manager.downloader.used() + 2 * AUDIO_BYTES + 1000
    manager.download(ALBUM, ALBUM_ID, fetch(conn, ALBUM, ALBUM_ID))
    run_until(lambda: manager.status(ALBUM, ALBUM_ID)[0] == offline.FULL and all(
        job.state == FAILED for job in manager.downloader.jobs()), 30)
    assert len(kept(manager)) == 10


def test_an_old_space_notice_of_a_song_queued_again_frees_nothing(
        manager, conn, demo):
    # A notice reaches the main loop late (#96): the song failed for
    # space, then a higher limit queued it again. Its old notice must
    # not remove smart downloads the song no longer needs room from.
    switch_on(manager, conn, songs=10)
    conn.account.free_up_space = False
    manager.downloader.limit = manager.downloader.used() + 2 * AUDIO_BYTES + 1000
    manager.download(ALBUM, ALBUM_ID, fetch(conn, ALBUM, ALBUM_ID))
    run_until(lambda: manager.status(ALBUM, ALBUM_ID)[0] == offline.FULL and all(
        job.state == FAILED for job in manager.downloader.jobs()), 30)
    old = manager.downloader.jobs()[0]
    assert old.error == SPACE and old.missing > 0

    conn.account.free_up_space = True
    conn.account.download_limit = 1          # 1 GB
    manager.apply_limit()
    manager._on_job(old)
    run_until(finished(manager, ALBUM, ALBUM_ID), 30)
    assert len(kept(manager)) == 10


def test_smart_downloads_that_do_not_fit_are_left_out(manager, conn):
    manager.downloader.limit = 3 * AUDIO_BYTES + 1000
    switch_on(manager, conn, songs=10)
    left = kept(manager)
    assert 0 < len(left) < 10
    assert not manager.downloader.jobs()
    assert manager.status(SMART, SMART_ID)[0] == offline.FINISHED


def test_a_new_start_chooses_from_the_saved_answers(conn, demo):
    first = offline.Offline(conn)
    switch_on(first, conn, songs=5)
    chosen = kept(first)
    first.close()
    asked = len(demo.requests)
    second = offline.Offline(conn)
    try:
        second.smart.refresh()
        assert kept(second) == chosen
        assert not [r for r in demo.requests[asked:] if "getAlbum" in r[1]]
    finally:
        second.close()
    assert smart.SIZES == (50, 100, 200, 500)
