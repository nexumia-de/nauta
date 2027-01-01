"""The downloads on a full disk (#258, docs/offline.md): a sync that can't
save ends and a later one works, removing makes room, no song loses its
file, and what was not saved is saved once there is space. What this does
not show: a disk that is really full (the writes below the downloads
directory are made to fail half way), a phone."""
from pathlib import Path

import pytest

from conftest import run_until
from test_offline import (ALBUM_ID, PLAYLIST_ID, conn, fetch,  # noqa: F401
                          finished)

from nauta import offline
from nauta.offline_store import ALBUM, PLAYLIST, Store

NO_SPACE = "No space left on device"


class Disk:
    """`full` says what no longer fits: a function of the path written."""

    def __init__(self):
        self.full = None


@pytest.fixture
def disk(monkeypatch):
    found, real = Disk(), Path.write_text

    def write_text(path, data, *args, **kwargs):
        if found.full is not None and found.full(path):
            real(path, data[:10])
            raise OSError(28, NO_SPACE)
        return real(path, data, *args, **kwargs)
    monkeypatch.setattr(Path, "write_text", write_text)
    return found


@pytest.fixture
def manager(conn, disk):  # noqa: F811
    m = offline.Offline(conn)
    yield m
    m.close()


def download(manager, kind, item_id):
    manager.download(kind, item_id, fetch(manager.connection, kind, item_id))
    run_until(finished(manager, kind, item_id), 30)


def songs_on_disk(manager):
    return sorted(f"songs/{p.name}" for p in (manager.root / "songs").iterdir())


def saved(manager):
    """The index as the next start reads it."""
    return Store(manager.root)


def idle(manager):
    return lambda: not manager.updates.running


@pytest.mark.parametrize("full", [
    lambda path: True,
    lambda path: path.name == "offline.tmp",
    lambda path: path.parent.name == "collections"],
    ids=["all", "index", "page"])
def test_a_sync_that_cannot_save_ends_and_a_later_one_works(
        manager, disk, full):
    download(manager, PLAYLIST, PLAYLIST_ID)
    before = manager.store.get(PLAYLIST, PLAYLIST_ID)["songs"]
    gone = manager.path(before[0])
    disk.full = full
    manager.connection.api.update_playlist(PLAYLIST_ID, remove=[0])
    manager.sync()
    run_until(idle(manager), 10)
    # Done in this run of the app, the file is gone, nothing half written.
    assert manager.store.get(PLAYLIST, PLAYLIST_ID)["songs"] == before[1:]
    assert not gone.exists() and manager.store.unsaved == NO_SPACE
    # (covers/ may hold a file the worker is still writing.)
    assert not list(manager.root.glob("*.tmp"))
    assert not list((manager.root / "collections").glob("*.tmp"))
    page = manager.store.snapshot(f"playlist:{PLAYLIST_ID}")
    assert [s["id"] for s in page["entry"]] == before[1:]
    assert saved(manager).get(PLAYLIST, PLAYLIST_ID)["songs"] == before

    manager.connection.api.update_playlist(PLAYLIST_ID, remove=[0])
    disk.full = None
    manager.sync()
    run_until(idle(manager), 10)
    again = saved(manager)
    assert again.get(PLAYLIST, PLAYLIST_ID)["songs"] == before[2:]
    page = again.snapshot(f"playlist:{PLAYLIST_ID}")
    assert [s["id"] for s in page["entry"]] == before[2:]
    assert not manager.store.unsaved


def test_removing_makes_room_and_is_saved_then(manager, disk):
    download(manager, ALBUM, ALBUM_ID)
    download(manager, PLAYLIST, PLAYLIST_ID)
    count = len(songs_on_disk(manager))
    # Full until a song is deleted.
    disk.full = lambda path: len(songs_on_disk(manager)) == count
    removal = manager.remove(ALBUM, ALBUM_ID)
    assert manager.status(ALBUM, ALBUM_ID)[0] == offline.NONE
    assert len(songs_on_disk(manager)) == count     # Undo is still offered
    manager.finish_removal(removal)
    assert not manager.store.unsaved
    assert list(saved(manager).collections) == [f"playlist:{PLAYLIST_ID}"]
    assert songs_on_disk(manager) == sorted(
        manager.store.target(i) for i in manager.store.songs)
    assert len(list((manager.root / "collections").iterdir())) == 1


def test_remove_all_and_undo_while_nothing_can_be_saved(manager, disk):
    download(manager, ALBUM, ALBUM_ID)
    page = manager.store.snapshot(f"album:{ALBUM_ID}")
    disk.full = lambda path: True
    removals = manager.remove_all()
    assert manager.collections() == []
    manager.undo_all(removals)
    assert manager.status(ALBUM, ALBUM_ID)[0] == offline.FINISHED
    assert manager.store.snapshot(f"album:{ALBUM_ID}") == page
    # The next start knows the album with its page, too.
    assert saved(manager).snapshot(f"album:{ALBUM_ID}") == page


def test_what_was_not_saved_is_saved_once_there_is_space(manager, disk):
    problems = []
    manager.connect("problem", lambda m, text: problems.append(text))
    disk.full = lambda path: True
    manager.download(ALBUM, ALBUM_ID, fetch(manager.connection, ALBUM, ALBUM_ID))
    run_until(finished(manager, ALBUM, ALBUM_ID), 30)
    assert saved(manager).collections == {}
    manager._on_check()
    manager._on_check()
    assert problems == ["Downloads not saved: " + NO_SPACE]
    disk.full = None
    manager._on_check()
    assert saved(manager).counts(ALBUM, ALBUM_ID)[0] == 6
    assert saved(manager).snapshot(f"album:{ALBUM_ID}")["song"]


def test_closing_saves_what_was_not_saved(manager, disk):
    disk.full = lambda path: True
    manager.download(ALBUM, ALBUM_ID, fetch(manager.connection, ALBUM, ALBUM_ID))
    run_until(finished(manager, ALBUM, ALBUM_ID), 30)
    disk.full = None
    manager.close()
    assert saved(manager).counts(ALBUM, ALBUM_ID)[0] == 6


def test_a_file_left_behind_stays_until_the_index_is_saved(manager, disk):
    """Until then the next start would look for it."""
    download(manager, ALBUM, ALBUM_ID)
    old = songs_on_disk(manager)
    manager.connection.account.download_quality = "opus-160"
    change = manager.download_again()
    run_until(finished(manager, ALBUM, ALBUM_ID), 30)
    disk.full = lambda path: True
    manager.finish_again(change)
    assert set(old) < set(songs_on_disk(manager))
    disk.full = None
    manager._on_check()
    assert songs_on_disk(manager) == sorted(
        manager.store.target(i) for i in manager.store.songs)
    assert not set(old) & set(songs_on_disk(manager))


def test_a_file_left_behind_goes_after_any_save_that_works(manager, disk):
    """Not only after the retry: whatever change is saved first."""
    download(manager, ALBUM, ALBUM_ID)
    download(manager, PLAYLIST, PLAYLIST_ID)
    old = songs_on_disk(manager)
    manager.connection.account.download_quality = "opus-160"
    change = manager.download_again()
    run_until(finished(manager, ALBUM, ALBUM_ID), 30)
    run_until(finished(manager, PLAYLIST, PLAYLIST_ID), 30)
    disk.full = lambda path: True
    manager.finish_again(change)
    disk.full = None
    manager.remove(PLAYLIST, PLAYLIST_ID)
    assert not manager.store.unsaved
    manager.close()
    assert not set(old) & set(songs_on_disk(manager))


def test_undo_keeps_files_that_waited_and_are_in_use_again(manager, disk):
    """Download Again, undone and done again: its files waited to be
    deleted, and now belong to a removal the user may undo."""
    download(manager, ALBUM, ALBUM_ID)
    manager.connection.account.download_quality = "opus-160"
    change = manager.download_again()
    run_until(finished(manager, ALBUM, ALBUM_ID), 30)
    disk.full = lambda path: True
    manager.undo_again(change)
    change = manager.download_again()
    run_until(finished(manager, ALBUM, ALBUM_ID), 30)
    manager.finish_again(change)
    removal = manager.remove(ALBUM, ALBUM_ID)
    disk.full = None
    manager._on_check()
    assert not manager.store.unsaved
    manager.undo(removal)
    assert manager.status(ALBUM, ALBUM_ID)[0] == offline.FINISHED


def test_a_closed_manager_leaves_the_index_to_the_next(conn, disk):  # noqa: F811
    """The toast with Undo outlives the account's manager."""
    first = offline.Offline(conn)
    download(first, ALBUM, ALBUM_ID)
    disk.full = lambda path: True
    removal = first.remove(ALBUM, ALBUM_ID)
    first.close()
    disk.full = None
    second = offline.Offline(conn)
    try:
        download(second, PLAYLIST, PLAYLIST_ID)
        first.finish_removal(removal)
        assert f"playlist:{PLAYLIST_ID}" in saved(second).collections
    finally:
        second.close()


def test_a_finished_songs_record_goes_once_the_index_is_saved(
        conn, disk, tmp_path):  # noqa: F811
    """A record that stayed would take a file the user puts at the name
    of a removed song for the app's, and delete it at the next start."""
    card = tmp_path / "card"
    card.mkdir()
    conn.account.download_folder = str(card)
    manager = offline.Offline(conn)
    try:
        disk.full = lambda path: True
        download(manager, ALBUM, ALBUM_ID)
        assert len(manager.finished.songs()) == 6
        path = manager.path(next(iter(manager.store.songs)))
        data = path.read_bytes()
        disk.full = None
        manager.finish_removal(manager.remove(ALBUM, ALBUM_ID))
        assert manager.finished.songs() == [] and not path.exists()
    finally:
        manager.close()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)      # the user's own copy
    offline.Offline(conn).close()
    assert path.read_bytes() == data


def test_moving_on_a_full_disk_keeps_every_song(manager, disk, tmp_path):
    card = tmp_path / "card"
    card.mkdir()
    download(manager, ALBUM, ALBUM_ID)
    before = songs_on_disk(manager)
    manager.connection.account.download_folder = str(card)
    manager.apply_folder()

    def moved():
        result = []
        manager.move_downloads(lambda done, total: None, result.append)
        run_until(lambda: result, 30)
        return result[0]
    disk.full = lambda path: True
    result = moved()
    # It stops at the first song: the others could not be saved either.
    assert (result.moved, result.failed, result.problem) == (0, 1, NO_SPACE)
    assert songs_on_disk(manager) == before
    assert not [p for p in card.rglob("*") if p.is_file()]
    assert all(manager.path(i).is_file() for i in manager.store.songs)
    disk.full = None
    assert moved().moved == 6
    assert all(saved(manager).path(i).is_relative_to(card)
               for i in manager.store.songs)
