"""Download quality, space limit, storage and Remove All of the offline
downloads through the real engine, connection and demo server
(docs/offline.md): converted files, Download Again with Undo, songs
waiting for space, the sizes and removing everything."""
import threading
import time

from phosh_toolkit.download_budget import Budget
from phosh_toolkit.download_queue import FAILED, PAUSED

from conftest import run_until
from nauta import offline, offline_jobs, offline_quality, offline_sync
from nauta.demo import AUDIO_BYTES, AUDIO_SECONDS
from nauta.offline_store import ALBUM, PLAYLIST, Store, entry_target, target_for
from test_offline import (ALBUM_ID, PLAYLIST_ID, conn, fetch, finished,  # noqa: F401
                          large, manager)


def use(conn, quality):
    conn.account.download_quality = quality
    conn.save()


def downloads(demo, **form):
    return [r for r in demo.requests if "/rest/download" in r[1]
            and all(r[2].get(k) == v for k, v in form.items())]


def test_a_converted_album_is_opus_at_the_chosen_bitrate(manager, conn, demo):
    use(conn, "opus-96")
    manager.download(ALBUM, ALBUM_ID, fetch(conn, ALBUM, ALBUM_ID))
    run_until(finished(manager, ALBUM, ALBUM_ID), 30)

    songs = conn.api.album(ALBUM_ID)["song"]
    asked = downloads(demo, format="opus", bitrate="96")
    # One request that only asks what the server converts to, then six songs.
    assert len(asked) == 7 and not downloads(demo, format="raw")
    for song in songs:
        entry = manager.store.songs[song["id"]]
        assert entry["quality"] == "opus-96" and entry["ext"] == "opus"
        path = manager.path(song["id"])
        assert path.suffix == ".opus"
        # What the bitrate makes, not the original's length.
        assert path.stat().st_size == 96 * 125 * AUDIO_SECONDS < AUDIO_BYTES
        assert entry["bytes"] == path.stat().st_size
    # A conversion is not asked for a range.
    assert all("Range" not in str(r) for r in asked)
    assert manager.store.total_bytes() == 6 * 96 * 125 * AUDIO_SECONDS


def test_a_large_playlist_is_planned_with_one_write_of_the_index(
        manager, conn, monkeypatch):
    use(conn, "opus-96")
    manager.downloader.set_allowed(False)
    song = fetch(conn, ALBUM, ALBUM_ID).songs[0]
    songs = [{**song, "id": f"tr-{n}", "title": f"Song {n}"} for n in range(300)]
    # The format is not known yet: nothing is queued.
    manager.download(PLAYLIST, "pl-large", offline_sync.Fresh("Large", songs))
    assert manager.downloader.jobs() == []

    writes = []         # jobs in the queue at each write of the index
    real = Store.save
    monkeypatch.setattr(Store, "save", lambda store: writes.append(
        len(manager.downloader.jobs())) or real(store))
    manager._probed("opus")
    assert writes == [0]            # once, before the jobs
    assert len(manager.downloader.jobs()) == 300
    # The file on the disk has the format of every song.
    saved = Store(manager.store.root).songs
    assert {saved[s["id"]]["ext"] for s in songs} == {"opus"}
    # Nothing new to plan: no write.
    manager._resume_queue()
    assert writes == [0]


def test_jobs_of_the_quality_before_leave_the_queue_with_one_write(
        manager, conn, large):      # noqa: F811
    songs, writes = large
    use(conn, "opus-96")
    # The server has not said yet what it converts to: the jobs go, none come.
    manager.download(PLAYLIST, "pl-large", offline_sync.Fresh("Large", songs))
    assert writes == [0] and manager.downloader.jobs() == []


def test_a_converted_album_finishes_while_frames_are_slow(
        manager, conn, slow_frames):
    # The format probe's answer reaches the main loop at default priority;
    # as an idle source it never ran while a window kept redrawing (#98).
    use(conn, "opus-96")
    manager.download(ALBUM, ALBUM_ID, fetch(conn, ALBUM, ALBUM_ID))
    run_until(finished(manager, ALBUM, ALBUM_ID), 30)
    song = conn.api.album(ALBUM_ID)["song"][0]
    assert manager.store.songs[song["id"]]["ext"] == "opus"


def test_a_server_without_opus_gives_mp3_at_the_same_bitrate(manager, conn, demo):
    demo.opus = False
    use(conn, "opus-160")
    manager.download(ALBUM, ALBUM_ID, fetch(conn, ALBUM, ALBUM_ID))
    run_until(finished(manager, ALBUM, ALBUM_ID), 30)
    song = conn.api.album(ALBUM_ID)["song"][0]
    assert manager.store.songs[song["id"]]["ext"] == "mp3"
    assert manager.path(song["id"]).suffix == ".mp3"
    assert len(downloads(demo, format="mp3", bitrate="160")) == 6
    # One probe for the format, the songs after it.
    assert len(downloads(demo, format="opus")) == 1


def test_a_converted_download_falls_back_to_stream_where_downloads_are_off(
        manager, conn, demo):
    demo.downloads_enabled = False
    use(conn, "opus-96")
    manager.download(ALBUM, ALBUM_ID, fetch(conn, ALBUM, ALBUM_ID))
    run_until(finished(manager, ALBUM, ALBUM_ID), 30)
    streams = [r for r in demo.requests if "/rest/stream" in r[1]
               and r[2].get("format") == "opus"]
    assert len(streams) >= 6 and all(r[2]["maxBitRate"] == "96" for r in streams)


def test_a_new_quality_applies_to_songs_not_yet_downloaded(manager, conn):
    manager.downloader.set_allowed(False)
    manager.update_network = lambda: None
    manager.download(ALBUM, ALBUM_ID, fetch(conn, ALBUM, ALBUM_ID))
    song_id = conn.api.album(ALBUM_ID)["song"][0]["id"]
    assert manager.store.songs[song_id]["quality"] == "original"
    use(conn, "opus-160")
    assert manager.apply_quality() == 0        # nothing finished to download again
    assert manager.store.songs[song_id]["quality"] == "opus-160"
    assert manager.store.target(song_id) is None    # the format comes with the first request


def test_download_again_keeps_the_old_files_until_the_new_are_complete(
        manager, conn, demo):
    manager.download(ALBUM, ALBUM_ID, fetch(conn, ALBUM, ALBUM_ID))
    run_until(finished(manager, ALBUM, ALBUM_ID), 30)
    songs = conn.api.album(ALBUM_ID)["song"]
    old = {s["id"]: manager.path(s["id"]) for s in songs}

    use(conn, "opus-160")
    assert manager.apply_quality() == 6
    change = manager.download_again()
    assert change is not None
    # Playing never stops: the old file plays while the new one comes.
    assert all(manager.downloaded(s["id"]) for s in songs)
    run_until(finished(manager, ALBUM, ALBUM_ID), 30)
    new = {s["id"]: manager.path(s["id"]) for s in songs}
    assert all(new[i].suffix == ".opus" and old[i].exists() for i in new)

    manager.finish_again(change)             # the toast is gone
    assert not any(path.exists() for path in old.values())
    assert all(path.exists() for path in new.values())
    assert manager.apply_quality() == 0
    assert not manager.store.other_quality("opus-160")


def test_undoing_download_again_brings_the_old_quality_back(manager, conn):
    manager.download(ALBUM, ALBUM_ID, fetch(conn, ALBUM, ALBUM_ID))
    run_until(finished(manager, ALBUM, ALBUM_ID), 30)
    songs = conn.api.album(ALBUM_ID)["song"]
    old = {s["id"]: manager.path(s["id"]) for s in songs}

    use(conn, "opus-96")
    manager.apply_quality()
    change = manager.download_again()
    run_until(finished(manager, ALBUM, ALBUM_ID), 30)
    new = {s["id"]: manager.path(s["id"]) for s in songs}
    use(conn, "original")
    manager.undo_again(change)

    assert manager.status(ALBUM, ALBUM_ID)[0] == offline.FINISHED
    assert {i: manager.path(i) for i in old} == old
    assert all(path.exists() for path in old.values())
    assert not any(path.exists() for path in new.values())
    assert not manager.store.other_quality("original")


def test_undoing_download_again_stops_the_new_downloads(manager, conn):
    manager.download(ALBUM, ALBUM_ID, fetch(conn, ALBUM, ALBUM_ID))
    run_until(finished(manager, ALBUM, ALBUM_ID), 30)
    manager.downloader.set_allowed(False)
    manager.update_network = lambda: None
    manager._codec = "opus"         # asked before
    use(conn, "opus-96")
    manager.apply_quality()
    change = manager.download_again()
    assert len(manager.downloader.jobs()) == 6
    manager.undo_again(change)
    # The songs are complete again: their jobs would only fetch files
    # that are thrown away.
    assert manager.downloader.jobs() == []


def held(manager, conn):
    """Album and playlist queued, nothing running."""
    manager.downloader.set_allowed(False)
    manager.update_network = lambda: None
    manager.download(ALBUM, ALBUM_ID, fetch(conn, ALBUM, ALBUM_ID))
    manager.download(PLAYLIST, PLAYLIST_ID, fetch(conn, PLAYLIST, PLAYLIST_ID))


def states(manager, kind, item_id):
    mine = set(manager.store.get(kind, item_id)["songs"])
    return {job.state for job in manager.downloader.jobs() if job.id in mine}


def test_a_sync_keeps_what_the_user_paused(manager, conn):
    held(manager, conn)
    manager.pause_collection(ALBUM, ALBUM_ID)
    manager._synced()
    assert states(manager, ALBUM, ALBUM_ID) == {PAUSED}
    assert manager.status(ALBUM, ALBUM_ID)[0] == offline.PAUSE


def test_resuming_one_collection_leaves_the_other_paused(manager, conn):
    held(manager, conn)
    manager.pause_collection(ALBUM, ALBUM_ID)
    manager.pause_collection(PLAYLIST, PLAYLIST_ID)
    manager.resume_collection(ALBUM, ALBUM_ID)
    assert PAUSED not in states(manager, ALBUM, ALBUM_ID)
    album = set(manager.store.get(ALBUM, ALBUM_ID)["songs"])
    # The songs only the playlist holds stay paused.
    assert {job.state for job in manager.downloader.jobs()
            if job.id not in album} == {PAUSED}


def test_a_new_quality_stops_the_old_download_before_the_format_is_known(
        manager, conn):
    manager.downloader.set_allowed(False)       # no probe either
    manager.update_network = lambda: None
    manager.download(ALBUM, ALBUM_ID, fetch(conn, ALBUM, ALBUM_ID))
    assert len(manager.downloader.jobs()) == 6
    use(conn, "opus-96")
    manager.apply_quality()
    assert manager.downloader.jobs() == []


def test_an_earlier_toast_does_not_release_what_a_later_undo_needs(manager, conn):
    manager.download(ALBUM, ALBUM_ID, fetch(conn, ALBUM, ALBUM_ID))
    run_until(finished(manager, ALBUM, ALBUM_ID), 30)
    song_id = conn.api.album(ALBUM_ID)["song"][0]["id"]
    manager.downloader.set_allowed(False)
    manager.update_network = lambda: None
    manager._codec = "opus"
    store = manager.store

    def complete():      # the song's new file arrives while Undo is offered
        (manager.root / store.target(song_id)).write_bytes(b"x" * 40)
        store.finish(song_id, 40, keep_old=True)
        return manager.root / store.target(song_id)
    use(conn, "opus-96")
    manager.apply_quality()
    first = manager.download_again()
    second_best = complete()
    use(conn, "opus-160")
    manager.apply_quality()
    second = manager.download_again()
    complete()
    manager.finish_again(first)                 # the first toast goes
    assert second_best.exists()
    manager.undo_again(second)
    assert manager.path(song_id) == second_best


def test_a_restart_makes_download_again_final(conn, demo):
    first = offline.Offline(conn)
    try:
        first.download(ALBUM, ALBUM_ID, fetch(conn, ALBUM, ALBUM_ID))
        run_until(finished(first, ALBUM, ALBUM_ID), 30)
        songs = conn.api.album(ALBUM_ID)["song"]
        old = [first.path(s["id"]) for s in songs]
        use(conn, "opus-96")
        first.apply_quality()
        first.download_again()
        run_until(finished(first, ALBUM, ALBUM_ID), 30)
        assert all(path.exists() for path in old)
    finally:
        first.close()
    again = offline.Offline(conn)
    try:
        assert not any(path.exists() for path in old)
        assert all(again.path(s["id"]).suffix == ".opus" for s in songs)
    finally:
        again.close()


def test_songs_that_do_not_fit_wait_for_space_and_follow_a_higher_limit(
        manager, conn, demo):
    manager.downloader.limit = 3 * AUDIO_BYTES + 1000
    manager.download(ALBUM, ALBUM_ID, fetch(conn, ALBUM, ALBUM_ID))
    # Until the songs that fit are complete and counted: a song can wait
    # for space while two others are still on their way.
    def settled():
        state, done, total = manager.status(ALBUM, ALBUM_ID)
        jobs = manager.downloader.jobs()
        return state == offline.FULL and done + len(jobs) == total and all(
            job.state == FAILED for job in jobs)
    run_until(settled, 30)

    state, done, total = manager.status(ALBUM, ALBUM_ID)
    # The limit counts everything the downloads keep (covers, lyrics).
    assert 0 < done < 6 and total == 6
    assert manager.missing(ALBUM, ALBUM_ID) > (6 - done - 1) * AUDIO_BYTES
    info = manager.collections()[0]
    assert info["state"] == offline.FULL and info["missing"] > 0
    assert info["reason"] == ""             # waiting for space is not a failure

    conn.account.download_limit = 1          # 1 GB
    manager.apply_limit()
    run_until(finished(manager, ALBUM, ALBUM_ID), 30)
    assert manager.missing(ALBUM, ALBUM_ID) == 0


def test_removing_a_collection_makes_room_for_the_one_that_waited(
        manager, conn, demo):
    evening = "pl-evening"        # nine songs
    manager.downloader.limit = 10 * AUDIO_BYTES + AUDIO_BYTES // 2
    manager.download(ALBUM, ALBUM_ID, fetch(conn, ALBUM, ALBUM_ID))
    run_until(finished(manager, ALBUM, ALBUM_ID), 30)
    manager.download(PLAYLIST, evening, fetch(conn, PLAYLIST, evening))
    run_until(lambda: manager.status(PLAYLIST, evening)[0] == offline.FULL, 30)

    manager.finish_removal(manager.remove(ALBUM, ALBUM_ID))
    run_until(finished(manager, PLAYLIST, evening), 30)


def test_a_song_that_measured_the_room_before_a_removal_tries_again(
        manager, conn, demo, monkeypatch):
    # Both workers measure the room while the album is still there and
    # fail for space only after the removal has queued the waiting
    # songs again (#91): they get one more try instead of waiting.
    evening = "pl-evening"        # nine songs
    manager.downloader.limit = 10 * AUDIO_BYTES + AUDIO_BYTES // 2
    manager.download(ALBUM, ALBUM_ID, fetch(conn, ALBUM, ALBUM_ID))
    run_until(finished(manager, ALBUM, ALBUM_ID), 30)
    measured, go = [], threading.Event()
    real = Budget.claim

    def claim(*args):   # held after measuring, without the engine's locks
        short = real(*args)
        if short and not go.is_set():
            measured.append(short)
            go.wait(10)
        return short
    monkeypatch.setattr(Budget, "claim", claim)
    manager.download(PLAYLIST, evening, fetch(conn, PLAYLIST, evening))
    run_until(lambda: len(measured) == offline.WORKERS, 30)

    manager.finish_removal(manager.remove(ALBUM, ALBUM_ID))
    go.set()
    run_until(finished(manager, PLAYLIST, evening), 30)


def test_a_song_that_measured_early_and_still_does_not_fit_tries_once_more(
        manager, conn, demo, monkeypatch):
    # The room did not grow after all: each song held while it measured
    # gets exactly one more try, then waits for space like the others.
    evening = "pl-evening"
    manager.downloader.limit = 10 * AUDIO_BYTES + AUDIO_BYTES // 2
    manager.download(ALBUM, ALBUM_ID, fetch(conn, ALBUM, ALBUM_ID))
    run_until(finished(manager, ALBUM, ALBUM_ID), 30)
    short, go = [], threading.Event()
    real = Budget.claim

    def claim(*args):   # held after measuring, without the engine's locks
        result = real(*args)
        if result:
            short.append(result)
            if not go.is_set():
                go.wait(10)
        return result
    monkeypatch.setattr(Budget, "claim", claim)
    manager.download(PLAYLIST, evening, fetch(conn, PLAYLIST, evening))
    run_until(lambda: len(short) == offline.WORKERS, 30)

    manager.retry_space()
    go.set()

    def settled():
        jobs = manager.downloader.jobs()
        return manager.status(PLAYLIST, evening)[0] == offline.FULL and all(
            job.state == FAILED for job in jobs)
    run_until(settled, 30)
    until = time.monotonic() + 0.5
    run_until(lambda: time.monotonic() > until)
    jobs = manager.downloader.jobs()
    assert jobs and all(job.state == FAILED for job in jobs)
    assert len(short) == len(jobs) + offline.WORKERS


def test_a_collection_shows_what_removing_it_frees(manager, conn, demo):
    manager.download(ALBUM, ALBUM_ID, fetch(conn, ALBUM, ALBUM_ID))
    run_until(finished(manager, ALBUM, ALBUM_ID), 30)
    shared = conn.api.album(ALBUM_ID)["song"][0]["id"]
    demo.playlists[0]["entries"][0] = shared
    manager.download(PLAYLIST, PLAYLIST_ID, fetch(conn, PLAYLIST, PLAYLIST_ID))
    run_until(finished(manager, PLAYLIST, PLAYLIST_ID), 30)

    sizes = {c["id"]: c for c in manager.collections()}
    songs = len(manager.store.get(PLAYLIST, PLAYLIST_ID)["songs"])
    # The song both hold is not freed by removing either of them.
    assert sizes[ALBUM_ID]["bytes"] == 5 * AUDIO_BYTES
    assert sizes[PLAYLIST_ID]["bytes"] == (songs - 1) * AUDIO_BYTES
    assert manager.store.total_bytes() == (6 + songs - 1) * AUDIO_BYTES


def test_the_storage_figures(manager, conn):
    manager.download(ALBUM, ALBUM_ID, fetch(conn, ALBUM, ALBUM_ID))
    run_until(finished(manager, ALBUM, ALBUM_ID), 30)
    numbers = manager.storage()
    assert numbers["downloads"] >= 6 * AUDIO_BYTES
    assert 0 < numbers["free"] <= numbers["total"]
    assert numbers["cache"] >= 0


def test_remove_all_acts_at_once_and_can_be_undone(manager, conn):
    manager.download(ALBUM, ALBUM_ID, fetch(conn, ALBUM, ALBUM_ID))
    manager.download(PLAYLIST, PLAYLIST_ID, fetch(conn, PLAYLIST, PLAYLIST_ID))
    run_until(lambda: finished(manager, ALBUM, ALBUM_ID)()
              and finished(manager, PLAYLIST, PLAYLIST_ID)(), 30)
    files = list((manager.root / "songs").iterdir())

    removals = manager.remove_all()
    assert len(removals) == 2 and manager.collections() == []
    assert files and all(path.exists() for path in files)   # until the toast is gone
    manager.undo_all(removals)
    assert {c["id"] for c in manager.collections()} == {ALBUM_ID, PLAYLIST_ID}
    assert manager.status(ALBUM, ALBUM_ID)[0] == offline.FINISHED

    manager.finish_all(manager.remove_all())
    assert not list((manager.root / "songs").iterdir())
    assert manager.store.total_bytes() == 0 and manager.collections() == []


def test_pausing_and_retrying_a_collection(manager, conn, demo):
    manager.downloader.set_allowed(False)
    manager.update_network = lambda: None
    manager.download(ALBUM, ALBUM_ID, fetch(conn, ALBUM, ALBUM_ID))
    manager.pause_collection(ALBUM, ALBUM_ID)
    assert manager.status(ALBUM, ALBUM_ID)[0] == offline.PAUSE
    manager.downloader.set_allowed(True)
    manager.resume_collection(ALBUM, ALBUM_ID)
    run_until(finished(manager, ALBUM, ALBUM_ID), 30)


def test_a_failed_song_gives_its_reason_and_retries(manager, conn, demo):
    song = conn.api.album(ALBUM_ID)["song"][0]["id"]
    fresh = fetch(conn, ALBUM, ALBUM_ID)
    saved = demo.songs.pop(song)      # gone from the server before it is asked
    manager.download(ALBUM, ALBUM_ID, fresh)
    run_until(lambda: any(j.state == FAILED for j in manager.downloader.jobs()), 30)
    assert manager.status(ALBUM, ALBUM_ID)[0] == offline.FAILING
    assert manager.collections()[0]["reason"]
    demo.songs[song] = saved
    manager.resume_collection(ALBUM, ALBUM_ID)
    run_until(finished(manager, ALBUM, ALBUM_ID), 30)


# --- the index -------------------------------------------------------------


def song(song_id, size=100, suffix="flac", duration=60):
    return {"id": song_id, "size": size, "suffix": suffix, "coverArt": "c",
            "duration": duration}


def test_a_converted_file_has_its_own_path(tmp_path):
    store = Store(tmp_path)
    store.set_collection(ALBUM, "al", "A", [song("a")], quality="opus-96")
    assert store.target("a") is None            # no format yet
    store.plan("a", "opus")
    path = store.target("a")
    assert path.endswith(".opus") and path != target_for("a", "opus")
    assert path == target_for("a", "opus", "opus-96", 100)
    assert target_for("a", "flac") == target_for("a", "flac", "original", 100)


def test_a_converted_song_the_server_replaced_gets_a_new_path(tmp_path):
    store = Store(tmp_path)
    store.set_collection(ALBUM, "al", "A", [song("a")], quality="opus-96")
    store.plan("a", "opus")
    first = store.target("a")
    store.finish("a", 40)
    wanted, _ = store.set_collection(ALBUM, "al", "A", [song("a", size=120)],
                                     quality="opus-96")
    assert wanted == ["a"] and store.target("a") != first
    assert store.take_stale() == [first]


def test_an_unfinished_song_follows_the_quality_asked_now(tmp_path):
    store = Store(tmp_path)
    store.set_collection(ALBUM, "al", "A", [song("a"), song("b")])
    store.finish("a")
    store.set_collection(ALBUM, "al", "A", [song("a"), song("b")], quality="opus-96")
    assert store.songs["a"]["quality"] == "original"     # on the phone: stays
    assert store.songs["b"]["quality"] == "opus-96"
    assert store.other_quality("opus-96") == 1


def test_requalify_revert_and_release(tmp_path):
    store = Store(tmp_path)
    store.set_collection(ALBUM, "al", "A", [song("a"), song("b")])
    store.finish("a", 100)
    (tmp_path / "songs").mkdir()
    (tmp_path / store.target("a")).write_bytes(b"x" * 100)

    change = store.requalify("opus-96")
    assert change is not None and store.requalify("opus-96") is None
    assert store.take_stale() == [target_for("b", "flac")]    # b had no file yet
    assert store.is_done("a") and store.counts(ALBUM, "al") == (0, 2)
    assert store.path("a") == tmp_path / target_for("a", "flac")     # still plays
    assert store.total_bytes() == 100
    store.plan("a", "opus")
    new = store.target("a")
    assert store.finish("a", 40, keep_old=True)
    assert store.take_stale() == []
    assert store.total_bytes() == 140       # both files, until the toast is gone

    store.revert(change)
    assert store.songs["a"]["quality"] == "original" and store.songs["a"]["done"]
    assert new in store.take_stale()

    change = store.requalify("opus-96")
    store.plan("a", "opus")
    store.finish("a", 40, keep_old=True)
    store.release_old()
    assert target_for("a", "flac") in store.take_stale()
    assert store.total_bytes() == 40 and "old" not in store.songs["a"]


def test_a_third_quality_lets_the_file_before_last_go(tmp_path):
    store = Store(tmp_path)
    store.set_collection(ALBUM, "al", "A", [song("a")])
    store.finish("a", 100)
    store.requalify("opus-96")
    store.plan("a", "opus")
    store.finish("a", 40, keep_old=True)      # the first toast is still there
    store.take_stale()
    second = store.requalify("opus-160")
    assert store.take_stale() == [target_for("a", "flac")]
    assert store.songs["a"]["old"]["quality"] == "opus-96"
    store.revert(second)
    # Its "old" was the file deleted above: not counted, not kept.
    assert "old" not in store.songs["a"] and store.total_bytes() == 40


def test_a_legacy_entry_without_a_quality_is_not_retargeted(tmp_path):
    store = Store(tmp_path)
    store.set_collection(ALBUM, "al", "A", [song("a")])
    del store.songs["a"]["quality"]        # an index from before #55
    store.retarget_unfinished("original")
    assert store.take_stale() == []


def test_strays_do_not_include_the_files_a_song_keeps(tmp_path):
    store = Store(tmp_path)
    store.set_collection(ALBUM, "al", "A", [song("a")])
    store.finish("a")
    (tmp_path / "songs").mkdir()
    (tmp_path / store.target("a")).write_bytes(b"x")
    store.requalify("opus-96")
    store.plan("a", "opus")
    (tmp_path / store.target("a")).write_bytes(b"y")
    assert store.stray_files() == []


def test_the_quality_presets():
    assert offline_quality.lookup("nonsense").key == "original"
    assert [q.bitrate for q in offline_quality.QUALITIES] == [0, 256, 160, 96]
    assert offline_quality.lookup("opus-160").estimate(3600) == 72_000_000
    assert offline_quality.limit_bytes(0) is None
    assert offline_quality.limit_bytes(4) == 4_000_000_000
    assert offline_quality.limit_name(0) == "No Limit"
    assert entry_target("a", {"suffix": "flac", "size": 1}) == target_for("a", "flac")


def test_a_probe_that_failed_is_asked_again(manager, conn, monkeypatch):
    waits = []
    monkeypatch.setattr(offline.GLib, "timeout_add_seconds",
                        lambda seconds, callback: waits.append(seconds) or 1)
    monkeypatch.setattr(offline_jobs.GLib, "timeout_add_seconds",
                        lambda seconds, callback: waits.append(seconds) or 1)
    manager._probed(None)
    manager._probed(None)
    assert waits == [30, 60] and manager._codec is None
    manager._probed("opus")
    assert manager._codec == "opus" and manager._probe_failures == 0
