"""Drag a song by its handle in a playlist and in Next Up, and the
menu's Move to Top / Move to Bottom (nauta/reorder.py, issue #72). The
finger is fed to the drag as the handle's gesture would; rows move on
the list's frame clock. Needs a display."""
import os
import threading

import pytest

from conftest import run_until, visible

if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
    pytest.skip("needs a display", allow_module_level=True)

from test_library_ui import open_album, window  # noqa: E402,F401
from gi.repository import Graphene, Gtk  # noqa: E402  (version set there)

pytestmark = pytest.mark.usefixtures("quiet")


def rows(listbox):
    out, n = [], 0
    while (row := listbox.get_row_at_index(n)) is not None:
        out.append(row)
        n += 1
    return out


def ids(songs):
    return [s["id"] for s in songs]


def laid_out(listbox):
    """The rows' places match their order: no move waits for a layout."""
    tops = [r.compute_point(listbox, Graphene.Point())[1].y
            for r in rows(listbox)]
    return tops == sorted(tops) and len(set(tops)) == len(tops)


def finger_on(reorder, row):
    """Put the finger on the middle of `row`. Rows just moved (a step or
    a cancelled drag) keep their old places until the next layout, so
    wait for it: else the finger lands on another row."""
    run_until(lambda: laid_out(row.get_parent()))
    reorder.point(row, 10, row.get_height() / 2)


def open_playlist(window, demo, playlist_id="pl-commute"):
    from nauta.pages import PlaylistPage
    window.show_playlist(demo._playlist(demo._find_playlist(playlist_id), True))
    page = visible(window)
    assert isinstance(page, PlaylistPage)
    run_until(lambda: page.stack.get_visible_child_name() == "content")
    run_until(lambda: page.list.get_mapped() and page.list.get_height() > 0)
    return page


@pytest.fixture
def saves(monkeypatch):
    from nauta import playlist_edit
    calls = []
    real = playlist_edit.save_order

    def save_order(window, playlist, songs, done=None):
        calls.append(ids(songs))
        real(window, playlist, songs, done)
    monkeypatch.setattr(playlist_edit, "save_order", save_order)
    return calls


def test_dragging_a_playlist_song_saves_the_order_once(window, demo, saves):
    page = open_playlist(window, demo)
    start = ids(page.songs)
    reorder = page.reorder
    first = page.list.get_row_at_index(0)
    handle = first.get_child().child.get_first_child()
    assert handle.get_icon_name() == "list-drag-handle-symbolic"
    assert handle.get_width() >= 44 and handle.get_height() >= 44
    reorder.begin(None, first)
    assert first.has_css_class("nauta-dragging")
    # Over the third row, then the fourth: the rows make room on the way.
    finger_on(reorder, page.list.get_row_at_index(2))
    run_until(lambda: first.get_index() == 2)
    finger_on(reorder, page.list.get_row_at_index(3))
    run_until(lambda: first.get_index() == 3)
    assert saves == []      # nothing saved while the finger is down
    reorder.end()
    assert not first.has_css_class("nauta-dragging")
    moved = start[1:4] + start[:1] + start[4:]
    assert saves == [moved]
    # The menu and swipe of every row act on its new place.
    assert [r.index for r in rows(page.list)] == list(range(len(start)))
    assert ids(r.song for r in rows(page.list)) == moved
    run_until(lambda: demo._find_playlist("pl-commute")["entries"] == moved)
    run_until(lambda: page.stack.get_visible_child_name() == "content"
              and ids(page.songs) == moved and page.list.get_row_at_index(3).song["id"]
              == start[0])
    # Tapping a row plays the song shown there.
    page.list.emit("row-activated", page.list.get_row_at_index(3))
    run_until(lambda: window.player.song is not None)
    assert window.player.song["id"] == start[0]


def test_a_drag_put_back_or_cancelled_saves_nothing(window, demo, saves):
    page = open_playlist(window, demo)
    start = ids(page.songs)
    reorder = page.reorder
    row = page.list.get_row_at_index(1)
    reorder.begin(None, row)
    finger_on(reorder, page.list.get_row_at_index(4))
    run_until(lambda: row.get_index() == 4)
    reorder.end(cancelled=True)
    assert ids(r.song for r in rows(page.list)) == start
    reorder.begin(None, row)
    finger_on(reorder, page.list.get_row_at_index(3))
    run_until(lambda: row.get_index() == 3)
    finger_on(reorder, page.list.get_row_at_index(1))
    run_until(lambda: row.get_index() == 1)
    reorder.end()
    assert saves == []


def test_the_list_scrolls_at_its_edges_while_dragging(window, demo):
    window.set_default_size(360, 500)
    page = open_playlist(window, demo)
    scroller = page.list.get_ancestor(Gtk.ScrolledWindow)
    adjustment = scroller.get_vadjustment()
    run_until(lambda: adjustment.get_upper() > adjustment.get_page_size() > 0)
    reorder = page.reorder
    row = page.list.get_row_at_index(0)
    reorder.begin(None, row)
    reorder.point(scroller, 100, scroller.get_height() - 5)
    run_until(lambda: adjustment.get_value()
              >= adjustment.get_upper() - adjustment.get_page_size() - 1, 10)
    # The row followed to the end of the list.
    run_until(lambda: row.get_index() == len(page.songs) - 1)
    reorder.point(scroller, 100, 5)
    run_until(lambda: adjustment.get_value() == 0, 10)
    run_until(lambda: row.get_index() == 0)
    reorder.end()


def test_a_failed_save_shows_the_servers_order(window, demo, saves, monkeypatch):
    page = open_playlist(window, demo)
    start = ids(page.songs)
    answers = []
    monkeypatch.setattr(window.sender, "edit_playlist",
                        lambda playlist, op, done: answers.append(done))
    page._move(5, 0)
    assert page.list.get_row_at_index(0).song["id"] == start[5]
    answers.pop()(RuntimeError("Server error"), False)
    assert window.toasts_seen[-1] == "Can't save the order: Server error"
    run_until(lambda: page.stack.get_visible_child_name() == "content"
              and ids(r.song for r in rows(page.list)) == start)


@pytest.mark.parametrize("edit", ["remove", "add"])
def test_a_move_right_after_an_edit_keeps_the_edit(window, demo, monkeypatch, edit):
    """The order is made on a list from before the edit (#186)."""
    from nauta import playlist_edit
    page = open_playlist(window, demo)
    before = list(page.songs)
    start = ids(before)
    extra = next(s for s in demo.library["songs"] if s["id"] not in start)
    api, calls, go = window.connection.api, [], threading.Event()
    real = api.update_playlist

    def held(*args, **kwargs):
        calls.append(args)
        go.wait(15)
        real(*args, **kwargs)
    monkeypatch.setattr(api, "update_playlist", held)
    try:
        if edit == "remove":
            page._remove(0)
            expected = [start[-1], *start[1:-1]]
        else:
            playlist_edit.add_songs(window, page.playlist, [extra])
            expected = [start[-1], *start[:-1], extra["id"]]
        run_until(lambda: calls, 10)
        # As if the page had not shown the edit yet: the order saved is
        # that of the songs from before it.
        page.songs[:] = before
        page._moved(len(start) - 1, 0)
    finally:
        go.set()
    run_until(lambda: not window.sender.unsettled("pl-commute")
              and not window.sender.outbox.entries, 10)
    assert demo._find_playlist("pl-commute")["entries"] == expected
    run_until(lambda: ids(r.song for r in rows(page.list)) == expected, 10)


def menu_action(page, row, label):
    """Run the entry `label` of `row`'s song menu."""
    menu, group = page.song_actions.song_menu(row.song, row.index)
    for i in range(menu.get_n_items()):
        section = menu.get_item_link(i, "section")
        for j in range(section.get_n_items()):
            if section.get_item_attribute_value(j, "label", None).unpack() == label:
                action = section.get_item_attribute_value(j, "action", None).unpack()
                group.activate_action(action.removeprefix("item."), None)
                return
    raise AssertionError(f"no {label} in the menu")


def test_move_to_top_and_bottom_in_the_menu(window, demo, saves):
    from test_library_ui import all_labels
    page = open_playlist(window, demo)
    start = ids(page.songs)
    row = page.list.get_row_at_index(4)
    labels = all_labels(page.song_actions.song_menu(row.song, row.index)[0])
    assert labels.index("Move to Top") < labels.index("Move Up") \
        < labels.index("Move Down") < labels.index("Move to Bottom")
    menu_action(page, row, "Move to Top")
    top = [start[4]] + start[:4] + start[5:]
    # The row moves at once, before the server answers.
    assert page.list.get_row_at_index(0) is row and row.index == 0
    assert saves == [top]
    run_until(lambda: demo._find_playlist("pl-commute")["entries"] == top)
    run_until(lambda: page.stack.get_visible_child_name() == "content"
              and ids(page.songs) == top)
    menu_action(page, page.list.get_row_at_index(0), "Move to Bottom")
    assert saves[-1] == top[1:] + top[:1]


def test_dragging_in_next_up_moves_the_song_once(window, demo):
    page = open_album(window)
    songs = page.album["song"]
    window.player.play(songs, 0)
    window.show_now_playing()
    now = visible(window)
    queue = now.queue
    run_until(lambda: queue.list.get_mapped() and queue.list.get_height() > 0)
    moves = []
    real = window.player.move
    window.player.move = lambda index, to: (moves.append((index, to)), real(index, to))
    row = queue.list.get_row_at_index(0)
    assert row.song is songs[1]
    queue.reorder.begin(None, row)
    finger_on(queue.reorder, queue.list.get_row_at_index(2))
    run_until(lambda: row.get_index() == 2)
    assert moves == []
    queue.reorder.end()
    assert moves == [(1, 3)]
    assert window.player.upcoming[:3] == [songs[2], songs[3], songs[1]]
    # Next Up was filled again in the new order.
    assert [r.song for r in rows(queue.list)][:3] == [songs[2], songs[3], songs[1]]
    # Move to Bottom and Move to Top from the menu.
    queue._move(0, len(window.player.upcoming) - 1)
    assert window.player.upcoming[-1] is songs[2]
    queue._move(len(window.player.upcoming) - 1, 0)
    assert window.player.upcoming[0] is songs[2]


def test_a_new_version_waits_until_the_finger_is_lifted(window, demo, saves):
    page = open_playlist(window, demo)
    start = ids(page.songs)
    reorder = page.reorder
    listbox = page.list
    row = listbox.get_row_at_index(0)
    reorder.begin(None, row)
    finger_on(reorder, listbox.get_row_at_index(2))
    run_until(lambda: row.get_index() == 2)
    # The playlist is fetched again (an edit was sent, the outbox
    # emptied): the rows under the finger stay.
    page.reload()
    run_until(lambda: page._held is not None)
    assert page.list is listbox and row.get_parent() is listbox
    finger_on(reorder, listbox.get_row_at_index(3))
    run_until(lambda: row.get_index() == 3)
    reorder.end()
    moved = start[1:4] + start[:1] + start[4:]
    assert saves == [moved] and page._held is None
    run_until(lambda: page.list is not listbox and ids(page.songs) == moved)
    # A drag put back shows the version that came meanwhile.
    listbox = page.list
    row = listbox.get_row_at_index(0)
    page.reorder.begin(None, row)
    page.reload()
    run_until(lambda: page._held is not None)
    assert page.list is listbox
    page.reorder.end()
    assert page.list is not listbox and ids(page.songs) == moved
    assert len(saves) == 1


def test_a_second_finger_on_another_handle_does_nothing(window, demo, saves):
    page = open_playlist(window, demo)
    reorder = page.reorder

    def drag_of(row):
        handle = row.get_child().child.get_first_child()
        return next(c for c in handle.observe_controllers()
                    if isinstance(c, Gtk.GestureDrag))
    first, other = page.list.get_row_at_index(1), page.list.get_row_at_index(5)
    first_drag, other_drag = drag_of(first), drag_of(other)
    first_drag.emit("drag-begin", 22, 22)
    assert reorder.row is first and reorder._gesture is first_drag
    other_drag.emit("drag-begin", 22, 22)
    other_drag.emit("drag-update", 0, 100)
    other_drag.emit("drag-end", 0, 100)
    assert reorder.row is first and first.has_css_class("nauta-dragging")
    finger_on(reorder, page.list.get_row_at_index(3))
    run_until(lambda: first.get_index() == 3)
    first_drag.emit("drag-end", 0, 0)
    assert reorder.row is None and not first.has_css_class("nauta-dragging")
    assert len(saves) == 1 and other.get_index() == 5
