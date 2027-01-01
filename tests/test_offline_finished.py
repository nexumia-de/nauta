"""Songs that got their name in the user's download folder while the app
was closed or killed (#220, docs/offline.md): the next start takes the
file as the song's, and never one of the user's. The kill is a copy of
the files as they are at that moment, not a real one."""
import json
import shutil
import time

import pytest
from phosh_toolkit import router
from phosh_toolkit.download_queue import Job, Queue

from conftest import run_until
from nauta import connection, keyring, offline, offline_sync, settings
from nauta.demo import AUDIO_BYTES, PASSWORD
from nauta.offline_finished import Finished
from nauta.offline_store import ALBUM

ALBUM_ID = "al-195308cfb6d233b94d9b"      # Low Tide
NAME = "Harbour Lights/Low Tide/01 Morning Swell.flac"
SECOND = "Harbour Lights/Low Tide/01 Morning Swell (2).flac"


@pytest.fixture
def conn(demo, monkeypatch, tmp_path):
    monkeypatch.setattr(router.network, "current_ssids", lambda: None)
    monkeypatch.setattr(offline.download_network, "metered", lambda monitor=None: False)
    store = settings.Store()
    account = store.load()
    account.remote_url, account.user_name = demo.url, "robin"
    account.download_folder = str(tmp_path / "card")
    store.save(account)
    keyring.store(keyring.PASSWORD, PASSWORD)
    c = connection.Connection(store, watch=False)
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
def start(conn, card):
    """Open the downloads as a start of the app does."""
    opened = []

    def open_(root=None):
        opened.append(offline.Offline(conn, root=root))
        return opened[-1]
    yield open_
    for manager in opened:
        manager.close()


def one_song(conn):
    fresh = offline_sync.album(conn.api.album(ALBUM_ID))
    fresh.songs = fresh.songs[:1]
    return fresh, fresh.songs[0]["id"]


def files(folder):
    return sorted(str(p.relative_to(folder)) for p in folder.rglob("*") if p.is_file())


def swells(folder):
    """The files of the first song: a sync at the start may have brought
    the rest of the album."""
    return [name for name in files(folder) if "/01 " in name]


def unhandled(manager, conn):
    """Download one song without the main loop: its file is complete, but
    the index does not say so. Its id."""
    fresh, song_id = one_song(conn)
    manager.download(ALBUM, ALBUM_ID, fresh)
    until = time.monotonic() + 15
    while manager.downloader.get(song_id) is not None:
        assert time.monotonic() < until, "still queued"
        time.sleep(0.02)
    assert not manager.store.songs[song_id]["done"]
    return song_id


def finish(manager):
    run_until(lambda: manager.status(ALBUM, ALBUM_ID)[0] == offline.FINISHED, 30)


def test_a_song_that_finished_while_the_app_closed_is_not_downloaded_again(
        start, conn, card):
    first = start()
    song_id = unhandled(first, conn)
    first.close()
    again = start()
    # At once, also without a network.
    assert again.path(song_id) == card / NAME
    assert again.downloader.jobs() == []
    assert files(card) == [NAME]
    assert not (again.root / "finished.json").exists()
    # It is the app's file now, also to delete.
    again.finish_removal(again.remove(ALBUM, ALBUM_ID))
    assert files(card) == []


def test_a_kill_at_any_write_of_the_queue_leaves_one_file(
        start, conn, card, tmp_path, monkeypatch):
    first, saved, real = start(), [], Queue.save

    def save(queue):
        result = real(queue)
        copy = tmp_path / "killed" / str(len(saved))
        shutil.copytree(first.root, copy / "root")
        shutil.copytree(card, copy / "card")
        saved.append((copy, [job.published for job in queue.jobs()]))
        return result
    with monkeypatch.context() as patch:
        patch.setattr(Queue, "save", save)
        unhandled(first, conn)
        first.close()
    # Queued, begun, about to be published, complete.
    assert [jobs for _copy, jobs in saved] == [[False], [False], [True], []]
    for copy, _jobs in saved:
        shutil.rmtree(card)
        shutil.copytree(copy / "card", card)
        # Covers of the closed ones may still arrive in first.root.
        again = start(copy / "root")
        finish(again)
        again.close()
        assert swells(card) == [NAME], copy.name


def test_a_kill_after_the_file_got_its_name_leaves_one_file(
        start, conn, card):
    # The job is still in the queue file and says `published`; the index
    # must know the song's place for it to be the same job again.
    first = start()
    song_id = unhandled(first, conn)
    first.close()
    first.finished.drop(song_id, NAME)
    size = (card / NAME).stat().st_size
    Queue(first.root / "queue.json").add(
        Job(song_id, NAME, size=size, published=True))
    again = start()
    finish(again)
    assert again.path(song_id) == card / NAME
    assert swells(card) == [NAME]


def test_a_file_the_user_put_there_meanwhile_is_not_taken(start, conn, card):
    first = start()
    song_id = unhandled(first, conn)
    first.close()
    (card / NAME).write_bytes(b"mine")
    again = start()
    finish(again)
    assert (card / NAME).read_bytes() == b"mine"
    assert again.path(song_id) == card / SECOND
    again.finish_removal(again.remove(ALBUM, ALBUM_ID))
    assert files(card) == [NAME]


def test_a_file_of_the_right_size_is_not_taken_without_a_record(
        start, conn, card):
    # The song was only queued when the app closed.
    first = start()
    first.downloader.set_allowed(False)
    fresh, song_id = one_song(conn)
    first.download(ALBUM, ALBUM_ID, fresh)
    first.close()
    mine = b"m" * AUDIO_BYTES
    (card / NAME).parent.mkdir(parents=True)
    (card / NAME).write_bytes(mine)
    again = start()
    finish(again)
    assert (card / NAME).read_bytes() == mine
    assert again.path(song_id) == card / SECOND


def test_a_song_on_a_card_that_is_out_at_the_start_is_there_with_it(
        start, conn, card, tmp_path):
    first = start()
    song_id = unhandled(first, conn)
    first.close()
    card.rename(tmp_path / "out")
    again = start()
    assert not again.downloaded(song_id)
    (tmp_path / "out").rename(card)
    again.check_folders()
    assert again.path(song_id) == card / NAME
    assert again.downloader.jobs() == []
    assert files(card) == [NAME]


def test_a_song_that_finished_as_the_folder_changes_stays_where_it_is(
        start, conn, card, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    manager = start()
    song_id = unhandled(manager, conn)
    conn.account.download_folder = str(other)
    assert manager.apply_folder()
    finish(manager)
    assert manager.path(song_id) == card / NAME
    assert swells(card) == [NAME] and swells(other) == []


def test_a_finished_song_nobody_wants_any_more_is_deleted(start, conn, card):
    first = start()
    song_id = unhandled(first, conn)
    first.remove(ALBUM, ALBUM_ID)
    first.close()
    (card / "Notes.txt").write_text("mine")
    again = start()
    assert again.path(song_id) is None
    assert files(card) == ["Notes.txt"]
    assert not (card / "Harbour Lights").exists()


def test_a_record_the_index_has_already_taken_changes_nothing(
        start, conn, card):
    first = start()
    song_id = unhandled(first, conn)
    record = (first.root / "finished.json").read_text()
    finish(first)
    assert not (first.root / "finished.json").exists()
    first.close()
    (first.root / "finished.json").write_text(record)
    again = start()
    assert again.path(song_id) == card / NAME
    assert files(card) == [NAME]
    assert not (again.root / "finished.json").exists()


@pytest.mark.parametrize("text", [
    "", "[]", "{}", '{"version": 1, "songs": []}',
    json.dumps({"version": 1, "songs": {"s1": {"folder": "/x"}}})])
def test_a_broken_record_is_no_record(tmp_path, text):
    (tmp_path / "finished.json").write_text(text)
    assert Finished(tmp_path / "finished.json").songs() == []
