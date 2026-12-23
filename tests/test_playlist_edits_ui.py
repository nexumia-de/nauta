"""An open playlist page shows the user's own edits at once, before the
server answers (#193, docs/outbox.md). The answers are held back or
refused by hand, against the demo server. Needs a display."""
import os
import threading

import pytest

from conftest import run_until, visible

if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
    pytest.skip("needs a display", allow_module_level=True)

from phosh_toolkit import router  # noqa: E402
from phosh_toolkit.http import SERVER  # noqa: E402

from nauta import offline_sync, playlist_edit  # noqa: E402
from nauta.api import SubsonicError  # noqa: E402
from nauta.offline_store import Store  # noqa: E402
from nauta.pages import scrolled_to  # noqa: E402
from test_library_ui import window  # noqa: E402,F401
from test_local_ui import add_folder, folder, labels  # noqa: E402,F401
from test_reorder import finger_on, ids, open_playlist, rows  # noqa: E402

pytestmark = pytest.mark.usefixtures("quiet")

COMMUTE = "pl-commute"


class Gate:
    """Calls of `names` of the API wait for go(), then reach the server, or
    fail with `error`."""

    def __init__(self, monkeypatch, api, *names):
        self.calls, self.error, self._go = [], None, threading.Event()
        for name in names:
            monkeypatch.setattr(api, name, self._held(name, getattr(api, name)))

    def _held(self, name, real):
        def call(*args, **kwargs):
            self.calls.append(name)
            self._go.wait(15)
            if self.error is not None:
                raise self.error
            return real(*args, **kwargs)
        return call

    def go(self, error=None):
        self.error = error
        self._go.set()


@pytest.fixture
def saves(window, monkeypatch):  # noqa: F811
    gate = Gate(monkeypatch, window.connection.api,
                "update_playlist", "set_playlist_songs")
    yield gate
    gate.go()


def shown(page):
    return ids(r.song for r in rows(page.list))


def settled(window):  # noqa: F811
    return not window.sender.on_its_way(COMMUTE) and not window.sender.outbox.entries


def other_song(demo, page):
    return next(s for s in demo.library["songs"] if s["id"] not in ids(page.songs))


def record(page, monkeypatch):
    """The songs of every version the page shows from now on."""
    seen, build = [], page.build

    def recorded(playlist):
        body = build(playlist)
        seen.append(ids(page.songs))
        return body
    monkeypatch.setattr(page, "build", recorded)
    return seen


def test_two_quick_removals_leave_at_once(window, demo, saves, monkeypatch):  # noqa: F811
    page = open_playlist(window, demo)
    start = shown(page)
    seen = record(page, monkeypatch)
    page._remove(0)
    run_until(lambda: shown(page) == start[1:], 5)
    page._remove(0)
    run_until(lambda: shown(page) == start[2:], 5)
    run_until(lambda: saves.calls, 5)
    assert demo._find_playlist(COMMUTE)["entries"] == start     # not answered yet
    saves.go()
    run_until(lambda: settled(window), 10)
    assert demo._find_playlist(COMMUTE)["entries"] == start[2:]
    changed = demo._playlist(demo._find_playlist(COMMUTE), False)["changed"]
    run_until(lambda: page.playlist["changed"] == changed, 10)
    # No version in between brought a song back.
    assert all(s in (start[1:], start[2:]) for s in seen)
    assert seen[-1] == start[2:]


def test_an_added_song_and_a_new_name_show_at_once(window, demo, saves):  # noqa: F811
    page = open_playlist(window, demo)
    start, extra = shown(page), other_song(demo, page)
    playlist_edit.add_songs(window, page.playlist, [extra])
    run_until(lambda: shown(page) == [*start, extra["id"]], 5)
    assert f"{len(start) + 1} songs" in "\n".join(labels(page))
    rename = playlist_edit.rename_playlist(window, page.playlist)
    rename.entry.set_text("Tram")
    rename.emit("response", "ok")
    run_until(lambda: page.get_title() == "Tram", 5)
    assert demo._find_playlist(COMMUTE)["entries"] == start
    saves.go()
    run_until(lambda: settled(window), 10)
    assert demo._find_playlist(COMMUTE)["entries"] == [*start, extra["id"]]
    assert demo._find_playlist(COMMUTE)["name"] == "Tram"


def test_a_refused_edit_shows_the_servers_version_again(window, demo, saves):  # noqa: F811
    page = open_playlist(window, demo)
    start = shown(page)
    page._remove(1)
    run_until(lambda: shown(page) == start[:1] + start[2:], 5)
    saves.go(SubsonicError(SERVER, "Not allowed"))
    run_until(lambda: shown(page) == start, 10)
    assert window.toasts_seen[-1] == "Can't remove the song: Not allowed"


def test_an_edit_is_not_shown_twice_while_the_page_reads(
        window, demo, monkeypatch):  # noqa: F811
    """The server has the first edit and the page still waits for the new
    version: another edit neither loses the first nor shows it twice."""
    page = open_playlist(window, demo)
    start, extra = shown(page), other_song(demo, page)
    seen = record(page, monkeypatch)
    reads = Gate(monkeypatch, window.connection.api, "playlist")
    try:
        playlist_edit.add_songs(window, page.playlist, [extra])
        run_until(lambda: demo._find_playlist(COMMUTE)["entries"][-1] == extra["id"]
                  and not window.sender.on_its_way(COMMUTE) and reads.calls, 10)
        assert shown(page) == [*start, extra["id"]]
        # Moving a row reads the list first, so it stays on its way.
        page._move(0, 1)
        page.edited()
        run_until(lambda: not page._edit_shown, 5)
        moved = [start[1], start[0], *start[2:], extra["id"]]
        assert shown(page) == moved
    finally:
        reads.go()
    run_until(lambda: settled(window)
              and demo._find_playlist(COMMUTE)["entries"] == moved, 10)
    run_until(lambda: ids(page.server_playlist["entry"]) == moved
              and shown(page) == moved, 10)
    assert all(s.count(extra["id"]) == 1 for s in seen)


def test_an_edit_during_a_drag_waits_for_its_end(window, demo, saves):  # noqa: F811
    page = open_playlist(window, demo)
    start, extra = shown(page), other_song(demo, page)
    row = page.list.get_row_at_index(0)
    page.reorder.begin(None, row)
    finger_on(page.reorder, page.list.get_row_at_index(2))
    run_until(lambda: row.get_index() == 2)
    playlist_edit.add_songs(window, page.playlist, [extra])
    run_until(lambda: not page._edit_shown and saves.calls, 5)
    assert row.get_parent() is page.list and row.get_index() == 2
    page.reorder.end()
    moved = [*start[1:3], start[0], *start[3:], extra["id"]]
    run_until(lambda: shown(page) == moved, 5)
    saves.go()
    run_until(lambda: settled(window)
              and demo._find_playlist(COMMUTE)["entries"] == moved, 10)


def test_the_place_stays_when_the_edit_and_the_answer_come(
        window, demo, saves):  # noqa: F811
    window.set_default_size(360, 500)
    page = open_playlist(window, demo)

    def content():
        return page.stack.get_child_by_name("content")
    adjustment = content().get_vadjustment()
    run_until(lambda: adjustment.get_upper() - adjustment.get_page_size() > 150)
    adjustment.set_value(120)
    old = content()
    page._remove(0)
    run_until(lambda: content() is not old, 5)
    # Also when the next version comes before this one has a size.
    assert scrolled_to(content()) == 120
    page.loaded(page.playlist, None)
    assert scrolled_to(content()) == 120
    run_until(lambda: content().get_vadjustment().get_value() == 120, 5)
    # Scrolled on while the server takes its time.
    content().get_vadjustment().set_value(60)
    old = content()
    saves.go()
    run_until(lambda: settled(window) and content() is not old, 10)
    run_until(lambda: content().get_vadjustment().get_page_size() > 0, 5)
    assert content().get_vadjustment().get_value() == 60


@pytest.mark.parametrize("refused", [False, True])
def test_local_entries_go_with_the_servers_songs(
        window, demo, folder, saves, refused):  # noqa: F811
    add_folder(window, folder)
    local = next(iter(window.local.songs.values()))
    state = window.local_state
    start = demo._find_playlist(COMMUTE)["entries"][:]
    state.add(COMMUTE, [local], start[0])
    page = open_playlist(window, demo)
    before = [start[0], local["id"], *start[1:]]
    assert shown(page) == before
    page._remove_songs(page.songs, [1, 2])
    run_until(lambda: shown(page) == [start[0], *start[2:]], 5)
    saves.go(SubsonicError(SERVER, "Not allowed") if refused else None)
    if refused:
        run_until(lambda: shown(page) == before, 10)
        assert state.count(COMMUTE) == 1
        return
    run_until(lambda: "Removed 2 songs" in window.undos, 10)
    window.undos["Removed 2 songs"]()
    run_until(lambda: shown(page) == before, 5)
    run_until(lambda: demo._find_playlist(COMMUTE)["entries"] == start, 10)


def test_an_edit_on_its_way_stays_when_the_connection_goes(
        window, demo, saves):  # noqa: F811
    page = open_playlist(window, demo)
    start, extra = shown(page), other_song(demo, page)
    state = window.connection.state
    playlist_edit.add_songs(window, page.playlist, [extra])
    run_until(lambda: saves.calls and shown(page) == [*start, extra["id"]], 5)
    window.connection._set_state(router.OFFLINE)
    page._remove(0)
    assert shown(page) == [*start[1:], extra["id"]]
    window.connection._set_state(state)
    saves.go()
    run_until(lambda: settled(window), 10)
    assert demo._find_playlist(COMMUTE)["entries"] == [*start[1:], extra["id"]]
    assert shown(page) == [*start[1:], extra["id"]]


def changed(demo):
    return demo._playlist(demo._find_playlist(COMMUTE), False)["changed"]


def has(demo, window, songs):  # noqa: F811
    return settled(window) and demo._find_playlist(COMMUTE)["entries"] == songs


def refused_as_conflict(window):  # noqa: F811
    return any("changed on the server" in t for t in window.toasts_seen)


@pytest.mark.parametrize("own", ["direct", "undo", "outbox"])
def test_an_offline_edit_right_after_an_own_one_is_sent(
        window, demo, monkeypatch, own):  # noqa: F811
    """The connection goes before the page has read the playlist again: its
    `changed` is from before the user's own edit, which is no conflict (#205)."""
    page = open_playlist(window, demo)
    start, state = shown(page), window.connection.state
    now = [start[0], *start[2:]]
    if own == "undo":       # sent without a `changed` of its own
        page._remove(1)
        run_until(lambda: has(demo, window, now) and window.undos
                  and page.playlist["changed"] == changed(demo), 10)
    with monkeypatch.context() as patch:
        patch.setattr(window, "read", lambda *args, **kwargs: None)  # no answer
        if own == "undo":
            window.undos.popitem()[1]()
            now = start
        else:
            if own == "outbox":
                window.connection._set_state(router.OFFLINE)
            page._remove(1)
            window.connection._set_state(state)
        run_until(lambda: has(demo, window, now) and shown(page) == now, 10)
        window.connection._set_state(router.OFFLINE)
        page._remove(0)
        assert shown(page) == now[1:]
    window.connection._set_state(state)
    run_until(lambda: settled(window), 10)
    assert demo._find_playlist(COMMUTE)["entries"] == now[1:]
    assert not refused_as_conflict(window)
    run_until(lambda: page.playlist["changed"] == changed(demo), 10)


def test_an_edit_elsewhere_still_wins_once_the_page_has_read_again(
        window, demo):  # noqa: F811
    page = open_playlist(window, demo)
    start, extra, state = shown(page), other_song(demo, page), window.connection.state
    page._remove(1)
    now = [start[0], *start[2:]]
    run_until(lambda: has(demo, window, now)
              and page.playlist["changed"] == changed(demo), 10)
    window.connection._set_state(router.OFFLINE)
    page._remove(0)
    playlist = demo._find_playlist(COMMUTE)
    playlist["entries"].append(extra["id"])
    demo._touch(playlist)
    window.connection._set_state(state)
    run_until(lambda: refused_as_conflict(window), 10)
    assert playlist["entries"] == [*now, extra["id"]]


def test_a_version_held_back_by_a_drag_is_older_than_the_own_edit(
        window, demo, saves):  # noqa: F811
    page = open_playlist(window, demo)
    start, extra, state = shown(page), other_song(demo, page), window.connection.state
    page.reorder.begin(None, page.list.get_row_at_index(0))
    playlist_edit.add_songs(window, page.playlist, [extra])
    run_until(lambda: page._held is not None and saves.calls, 5)
    window.read = lambda *args, **kwargs: None      # the page's next read
    saves.go()
    run_until(lambda: has(demo, window, [*start, extra["id"]]), 10)
    window.connection._set_state(router.OFFLINE)
    page.reorder.end()      # not moved: the version held back is shown
    del window.read
    page._remove(0)
    window.connection._set_state(state)
    run_until(lambda: settled(window), 10)
    assert demo._find_playlist(COMMUTE)["entries"] == [*start[1:], extra["id"]]
    assert not refused_as_conflict(window)


def test_the_downloaded_playlist_is_older_than_the_own_edit(
        window, demo, monkeypatch):  # noqa: F811
    """Opened from the phone, or chosen in "Add to Playlist…", before the
    download was compared with the server again."""
    page = open_playlist(window, demo)
    start, state = shown(page), window.connection.state
    window.offline.download("playlist", COMMUTE, offline_sync.playlist(
        demo._playlist(demo._find_playlist(COMMUTE), True)))
    monkeypatch.setattr(window.offline, "sync", lambda *args: None)
    page._remove(1)
    run_until(lambda: has(demo, window, [start[0], *start[2:]]), 10)
    window.connection._set_state(router.OFFLINE)
    window.nav.pop()
    (found,) = playlist_edit.downloaded_playlists(window)
    assert not found["changed"]
    window.show_playlist(found)
    page = visible(window)
    run_until(lambda: page.stack.get_visible_child_name() == "content", 10)
    page._remove(0)
    window.connection._set_state(state)
    run_until(lambda: settled(window), 10)
    assert demo._find_playlist(COMMUTE)["entries"] == start[2:]
    assert not refused_as_conflict(window)


def test_a_change_elsewhere_wins_when_the_page_missed_the_read_after_an_edit(
        window, demo, monkeypatch):  # noqa: F811
    """The connection went before the page could read the playlist again: it
    does so when the server is back, not only after the next edit."""
    page = open_playlist(window, demo)
    start, state = shown(page), window.connection.state
    with monkeypatch.context() as patch:
        patch.setattr(window, "read", lambda *args, **kwargs: None)  # no answer
        page._remove(1)
        run_until(lambda: has(demo, window, [start[0], *start[2:]]), 10)
        window.connection._set_state(router.OFFLINE)
    window.connection._set_state(state)
    run_until(lambda: page.playlist["changed"] == changed(demo), 10)
    window.connection._set_state(router.OFFLINE)
    playlist = demo._find_playlist(COMMUTE)
    playlist["name"] = "Tram"
    demo._touch(playlist)
    playlist_edit.rename_playlist(window, page.playlist).emit("response", "ok")
    window.connection._set_state(state)
    run_until(lambda: refused_as_conflict(window), 10)
    assert playlist["name"] == "Tram"


def test_what_the_page_gave_away_is_older_than_the_own_edit(
        window, demo, saves):  # noqa: F811
    """A Rename dialog opened, and a Download button built, while the edit
    was on its way."""
    page = open_playlist(window, demo)
    start, extra, state = shown(page), other_song(demo, page), window.connection.state
    playlist_edit.add_songs(window, page.playlist, [extra])
    run_until(lambda: shown(page) == [*start, extra["id"]] and saves.calls, 5)
    rename = playlist_edit.rename_playlist(window, page.playlist)
    window.read = lambda *args, **kwargs: None      # the page's next read
    saves.go()
    run_until(lambda: has(demo, window, [*start, extra["id"]]), 10)
    page.download.emit("clicked")
    assert window.offline.store.get("playlist", COMMUTE)["changed"] == ""
    window.connection._set_state(router.OFFLINE)
    rename.entry.set_text("Tram")
    rename.emit("response", "ok")
    del window.read
    window.connection._set_state(state)
    run_until(lambda: settled(window), 10)
    assert demo._find_playlist(COMMUTE)["name"] == "Tram"
    assert not refused_as_conflict(window)


def test_a_sync_from_before_the_own_edit_is_read_again(
        window, demo, monkeypatch):  # noqa: F811
    page = open_playlist(window, demo)
    start = shown(page)
    window.offline.download("playlist", COMMUTE, offline_sync.playlist(
        demo._playlist(demo._find_playlist(COMMUTE), True)))
    kept = lambda: window.offline.store.get("playlist", COMMUTE)  # noqa: E731
    run_until(lambda: not window.offline.updates.running, 10)
    answers, real = [], offline_sync.fetch

    def late(api, record, complete):
        """The server's version now, which arrives later."""
        go, fresh = threading.Event(), real(api, record, False)
        answers.append(go)
        go.wait(15)
        return fresh
    monkeypatch.setattr(offline_sync, "fetch", late)
    window.offline.sync(("playlist",))
    run_until(lambda: len(answers) == 1, 5)
    page._move(0, 1)        # a moved row starts no sync of its own
    now = [start[1], start[0], *start[2:]]
    run_until(lambda: has(demo, window, now), 10)
    answers[0].set()
    run_until(lambda: len(answers) == 2, 5)
    assert kept()["changed"] == ""
    answers[1].set()
    run_until(lambda: kept()["changed"] == changed(demo), 5)
    assert kept()["songs"] == now


def download(window, demo):  # noqa: F811
    window.offline.download("playlist", COMMUTE, offline_sync.playlist(
        demo._playlist(demo._find_playlist(COMMUTE), True)))
    run_until(lambda: not window.offline.updates.running, 10)


def on_phone(window):  # noqa: F811
    """The songs of the downloaded playlist, as a restart reads them."""
    return ids(Store(window.offline.root).snapshot(f"playlist:{COMMUTE}")["entry"])


def opened_offline(window):  # noqa: F811
    """The playlist's page opened again, from the phone."""
    window.connection._set_state(router.OFFLINE)
    window.nav.pop()
    (found,) = window.library.playlists()
    window.show_playlist(found)
    page = visible(window)
    run_until(lambda: page.stack.get_visible_child_name() == "content", 10)
    return found, page


@pytest.mark.parametrize("edit", ["remove", "add", "move", "rename"])
def test_the_downloaded_playlist_has_the_own_edit(
        window, demo, monkeypatch, edit):  # noqa: F811
    """#208: the connection goes before a sync has read it again."""
    page = open_playlist(window, demo)
    start, extra, name = shown(page), other_song(demo, page), page.get_title()
    download(window, demo)
    window.library.playlists()      # read before the edit
    monkeypatch.setattr(window.offline, "sync", lambda *args: None)
    now = start
    if edit == "remove":
        page._remove(1)
        now = [start[0], *start[2:]]
    elif edit == "add":
        playlist_edit.add_songs(window, page.playlist, [extra])
        now = [*start, extra["id"]]
    elif edit == "move":
        page._move(0, 1)
        now = [start[1], start[0], *start[2:]]
    else:
        name = "Tram"
        window.sender.edit_playlist(
            page.playlist, {"op": "rename", "name": name}, lambda *args: None)
    run_until(lambda: settled(window), 10)
    assert demo._find_playlist(COMMUTE)["entries"] == now
    assert demo._find_playlist(COMMUTE)["name"] == name
    found, page = opened_offline(window)
    assert (found["name"], found["songCount"]) == (name, len(now))
    assert (page.get_title(), shown(page)) == (name, now)
    assert on_phone(window) == now


def test_the_downloaded_playlist_has_edits_sent_from_the_outbox(
        window, demo, monkeypatch):  # noqa: F811
    page = open_playlist(window, demo)
    start, state = shown(page), window.connection.state
    download(window, demo)
    monkeypatch.setattr(window.offline, "sync", lambda *args: None)
    window.connection._set_state(router.OFFLINE)
    page._remove(0)
    page._remove(0)
    assert on_phone(window) == start    # the server has none of them yet
    window.connection._set_state(state)
    run_until(lambda: settled(window), 10)
    assert demo._find_playlist(COMMUTE)["entries"] == start[2:]
    _, page = opened_offline(window)
    assert shown(page) == start[2:]


def test_a_moved_row_starts_a_sync(window, demo):  # noqa: F811
    page = open_playlist(window, demo)
    start = shown(page)
    download(window, demo)
    page._move(0, 1)
    now = [start[1], start[0], *start[2:]]
    run_until(lambda: has(demo, window, now), 10)
    record = lambda: window.offline.store.get("playlist", COMMUTE)  # noqa: E731
    run_until(lambda: record()["changed"] == changed(demo), 5)
    assert record()["songs"] == now


class LateAnswer:
    """The server takes an edit, whose answer comes with go()."""

    def __init__(self, monkeypatch, api):
        self.taken, self.go, real = threading.Event(), threading.Event(), \
            api.update_playlist

        def call(*args, **kwargs):
            result = real(*args, **kwargs)
            self.taken.set()
            self.go.wait(15)
            return result
        monkeypatch.setattr(api, "update_playlist", call)


def test_a_sync_that_read_the_edit_before_its_answer_does_not_double_it(
        window, demo, monkeypatch):  # noqa: F811
    page = open_playlist(window, demo)
    start, extra = shown(page), other_song(demo, page)
    download(window, demo)
    late = LateAnswer(monkeypatch, window.connection.api)
    reads, real = [], offline_sync.fetch
    monkeypatch.setattr(offline_sync, "fetch", lambda *args: (
        reads.append(1), real(*args))[1])
    try:
        playlist_edit.add_songs(window, page.playlist, [extra])
        run_until(late.taken.is_set, 5)
        window.offline.sync(("playlist",))
        run_until(lambda: reads and not window.offline.updates.running, 5)
        # The sync asks again once the edit is answered, not before.
        assert len(reads) == 1
        with monkeypatch.context() as m:
            m.setattr(window.offline, "sync", lambda *args: None)
            late.go.set()
            run_until(lambda: settled(window), 10)
            assert on_phone(window) == [*start, extra["id"]]
    finally:
        late.go.set()


def test_a_download_while_an_edit_is_on_its_way_does_not_double_it(
        window, demo, monkeypatch):  # noqa: F811
    page = open_playlist(window, demo)
    start, extra = shown(page), other_song(demo, page)
    late = LateAnswer(monkeypatch, window.connection.api)
    monkeypatch.setattr(window.offline, "sync", lambda *args: None)
    try:
        playlist_edit.add_songs(window, page.playlist, [extra])
        run_until(lambda: late.taken.is_set() and extra["id"] in shown(page), 5)
        page.download.emit("clicked")
        late.go.set()
        run_until(lambda: settled(window), 10)
        assert on_phone(window) == [*start, extra["id"]]
    finally:
        late.go.set()


def test_undo_of_the_download_removal_has_the_edits_made_meanwhile(
        window, demo, monkeypatch):  # noqa: F811
    """#209: the connection goes before a sync has read the playlist again.
    An offline edit made then is sent, not dropped for the own edit."""
    page = open_playlist(window, demo)
    start, state = shown(page), window.connection.state
    download(window, demo)
    toasts = []
    monkeypatch.setattr(window.toasts, "add_toast", toasts.append)
    page.download.emit("clicked")
    assert window.offline.store.get("playlist", COMMUTE) is None
    page._remove(0)
    run_until(lambda: settled(window), 10)
    assert demo._find_playlist(COMMUTE)["entries"] == start[1:]
    monkeypatch.setattr(window.offline, "sync", lambda *args: None)
    (offer,) = [t for t in toasts if t.get_title() == "Removed from this phone"]
    offer.emit("button-clicked")
    _, page = opened_offline(window)
    assert shown(page) == start[1:] == on_phone(window)
    page._remove(0)
    window.connection._set_state(state)
    run_until(lambda: settled(window), 10)
    assert demo._find_playlist(COMMUTE)["entries"] == start[2:]
    assert not refused_as_conflict(window)
