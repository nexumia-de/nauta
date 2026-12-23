"""Selecting several songs of a list and what is done with them
(docs/library.md#selection), through the real widgets against the demo
server. Needs a display."""
import os

import pytest

from conftest import run_until, visible

if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
    pytest.skip("needs a display", allow_module_level=True)

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gtk  # noqa: E402
from phosh_toolkit import router  # noqa: E402
from phosh_toolkit.route import REMOTE  # noqa: E402

from nauta.selection import SelectionPage  # noqa: E402
from test_library_ui import (all_labels, open_album, wait_for_list,  # noqa: E402,F401
                             window)
from test_offline_settings_ui import children  # noqa: E402
from test_local_ui import add_folder, folder  # noqa: E402,F401

pytestmark = pytest.mark.usefixtures("quiet")


def select(page, *indexes):
    """Select Songs from the menu of the first of `indexes`, then tap the
    others."""
    helper = page.song_actions
    menu, group = helper.song_menu(helper.songs[indexes[0]], indexes[0])
    assert "Select Songs" in all_labels(menu)
    group.activate_action("select", None)
    selection = visible(page.window)
    assert isinstance(selection, SelectionPage)
    for index in indexes[1:]:
        selection.list.emit("row-activated", selection.list.get_row_at_index(index))
    return selection


def more(selection, name):
    menu, group = selection.more_menu()
    assert group.has_action(name), all_labels(menu)
    group.activate_action(name, None)


def open_playlist(window, playlist_id="pl-commute"):
    window.show_playlist({"id": playlist_id})
    page = visible(window)
    run_until(lambda: page.stack.get_visible_child_name() == "content", 15)
    return page


def ids(songs):
    return [s["id"] for s in songs]


def test_songs_are_marked_counted_and_queued(window):
    page = open_album(window)
    selection = select(page, 2, 0)
    assert selection.get_title() == "2 Selected"
    assert [selection.list.get_row_at_index(i).check.get_active()
            for i in range(3)] == [True, False, True]
    # Rows look like the album's, without its menu and swipe.
    assert not hasattr(selection.list.get_row_at_index(0), "more")

    selection.play_next.emit("clicked")
    assert visible(window) is page
    songs = page.album["song"]
    # In the order of the list, not of the taps.
    assert ids(window.player.queue) == ids([songs[0], songs[2]])
    assert window.toasts_seen[-1] == "2 songs play next"

    select(page, 1, 3).queue.emit("clicked")
    assert ids(window.player.queue)[-2:] == ids([songs[1], songs[3]])
    assert window.toasts_seen[-1] == "Added 2 songs to the queue"


def test_select_all_none_and_back(window):
    page = open_album(window)
    selection = select(page, 0)
    assert selection.all.get_tooltip_text() == "Select All"
    selection.all.emit("clicked")
    assert len(selection.chosen) == len(page.album["song"])
    assert selection.all.get_active()
    assert selection.all.get_tooltip_text() == "Select None"
    selection.all.emit("clicked")
    # Nothing to act on, but still selecting.
    assert selection.chosen == [] and selection.get_title() == "Select Songs"
    assert not selection.all.get_active()
    assert not any(b.get_sensitive() for b in selection.buttons)
    assert visible(window) is selection
    window.nav.pop()
    assert visible(window) is page


def test_ctrl_a_comes_before_the_lists_own(window):
    """GtkListBox binds Ctrl+A itself and keeps the key from the page while
    a song has the focus, as after Select Songs. GTK has no way to send a
    key from here: this checks the order and the action, not the key."""
    page = open_album(window)
    selection = select(page, 1)
    keys = next(c for c in selection.observe_controllers()
                if isinstance(c, Gtk.ShortcutController) and any(
                    s.get_trigger().to_string() == "<Control>a" for s in c))
    assert keys.get_propagation_phase() == Gtk.PropagationPhase.CAPTURE
    shortcut = keys.get_item(0)
    assert shortcut.get_action().activate(0, selection, None)
    assert len(selection.chosen) == len(page.album["song"])


def test_the_album_menu_starts_with_nothing_selected(window):
    from nauta import actions, favourites
    page = open_album(window)
    menu, group = actions.collection_menu(
        window, page.album["song"], favourites.ALBUM, page.album,
        select=page.song_actions)
    assert "Select Songs" in all_labels(menu)
    group.activate_action("select", None)
    assert visible(window).chosen == []


def test_a_single_song_and_the_queue_have_no_selection(window):
    from nauta import actions, widgets
    helper = actions.SongActions(window)
    song = open_album(window).album["song"][0]
    assert "Select Songs" not in all_labels(helper.song_menu(song, 0)[0])
    widgets.song_list([song], lambda i: None, actions=helper)
    assert "Select Songs" not in all_labels(helper.song_menu(song, 0)[0])


def test_search_results_are_selected_in_the_list_shown(window):
    window.show_search("harbour")
    view = window.main.views["search"]
    run_until(lambda: view.get_visible_child_name() == "results")
    first = next(w for w in children(view.stack.get_child_by_name("results"))
                 if hasattr(w, "more"))
    first.more.emit("clicked")
    popover = first.more.get_last_child()
    assert isinstance(popover, Gtk.PopoverMenu)
    popover.activate_action("item.select", None)
    selection = visible(window)
    assert ids(selection.chosen) == [first.song["id"]]
    window.nav.pop()
    assert visible(window) is window.main


def test_likes_with_one_undo_and_one_request(window, demo, monkeypatch):
    page = open_album(window)
    songs = page.album["song"]
    new = [i for i, s in enumerate(songs) if s["id"] not in demo.starred][:3]
    wanted = set(ids(songs[i] for i in new))
    calls = []
    star = window.connection.api.star
    monkeypatch.setattr(window.connection.api, "star",
                        lambda **k: (calls.append(k), star(**k)))
    selection = select(page, *new)
    assert "Remove from Liked Songs" not in all_labels(selection.more_menu()[0])
    more(selection, "like")
    run_until(lambda: wanted <= demo.starred)
    assert window.toasts_seen[-1] == "Added 3 songs to Liked Songs"
    assert len(calls) == 1

    # Some liked, some not: both are offered, each for those it changes.
    other = next(i for i, s in enumerate(songs) if i not in new)
    demo.starred.discard(songs[other]["id"])
    window.favourites.load()
    run_until(lambda: not window.favourites.liked(songs[other]))
    selection = select(page, new[0], new[1], other)
    assert {"Add to Liked Songs", "Remove from Liked Songs"} <= set(
        all_labels(selection.more_menu()[0]))
    more(selection, "unlike")
    gone = {songs[new[0]]["id"], songs[new[1]]["id"]}
    run_until(lambda: not gone & demo.starred)
    window.undos["Removed 2 from Likes"]()
    run_until(lambda: gone <= demo.starred)
    assert songs[other]["id"] not in demo.starred


def test_liked_songs_loads_once_after_an_unlike(window, demo):
    window.show_liked()
    page = visible(window)
    run_until(lambda: page.stack.get_visible_child_name() == "content")
    before = ids(page.songs)
    assert len(before) > 2
    reloads = []
    reload = page.reload
    page.reload = lambda: (reloads.append(1), reload())
    more(select(page, 0, 1), "unlike")
    run_until(lambda: page.stack.get_visible_child_name() == "content"
              and ids(page.songs) == before[2:])
    assert len(reloads) == 1


def test_likes_are_undone_when_the_server_refuses(window, demo, monkeypatch):
    from nauta.api import SubsonicError
    page = open_album(window)
    songs = page.album["song"]
    new = [i for i, s in enumerate(songs) if s["id"] not in demo.starred][:2]

    def refuse(**_):
        raise SubsonicError(70, "not found")
    monkeypatch.setattr(window.connection.api, "star", refuse)
    more(select(page, *new), "like")
    run_until(lambda: window.toasts_seen[-1].startswith("Can't save this"))
    assert not any(window.favourites.liked(songs[i]) for i in new)


def test_likes_offline_are_kept_and_sent(window, demo):
    page = open_album(window)
    songs = page.album["song"]
    new = [i for i, s in enumerate(songs) if s["id"] not in demo.starred][:2]
    window.connection._set_state(router.OFFLINE)
    more(select(page, *new), "like")
    assert [e["item"] for e in window.sender.outbox.entries] == ids(
        songs[i] for i in new)
    window.connection._set_state(REMOTE)
    run_until(lambda: set(ids(songs[i] for i in new)) <= demo.starred, 10)


def test_added_to_a_playlist_chosen_in_the_dialog(window, demo, monkeypatch):
    from nauta import playlist_edit
    dialogs = []
    choose = playlist_edit.choose_playlist
    monkeypatch.setattr(playlist_edit, "choose_playlist",
                        lambda *a: dialogs.append(choose(*a)))
    page = open_album(window)
    selection = select(page, 0, 1)
    selection.playlist.emit("clicked")
    wait_for_list(dialogs[0])
    dialogs[0].close()
    # Closed without a choice: the selection is still there.
    assert visible(window) is selection and len(selection.chosen) == 2
    selection.playlist.emit("clicked")
    row = wait_for_list(dialogs[1]).get_visible_child().get_child() \
        .get_child().get_child().get_first_child()
    while "Commute" not in (row.get_title() or ""):
        row = row.get_next_sibling()
    row.emit("activated")
    assert visible(window) is page
    run_until(lambda: demo._find_playlist("pl-commute")["entries"][-2:]
              == ids(page.album["song"][:2]))


def test_a_playlist_page_takes_several_songs_out_with_one_undo(window, demo):
    page = open_playlist(window)
    start = ids(page.songs)
    more(select(page, 3, 0), "remove")
    run_until(lambda: demo._find_playlist("pl-commute")["entries"]
              == start[1:3] + start[4:])
    run_until(lambda: "Removed 2 songs" in window.undos
              and ids(page.songs) == start[1:3] + start[4:])
    window.undos["Removed 2 songs"]()
    run_until(lambda: demo._find_playlist("pl-commute")["entries"] == start)
    run_until(lambda: ids(page.songs) == start)


def test_a_playlist_that_changed_meanwhile_loses_only_the_selected(window, demo):
    page = open_playlist(window)
    start = ids(page.songs)
    selection = select(page, 1, 2)
    # Another device takes the first song out while the user selects.
    window.connection.api.update_playlist("pl-commute", remove=[0])
    more(selection, "remove")
    run_until(lambda: demo._find_playlist("pl-commute")["entries"] == start[3:])


def test_removed_offline_and_sent_later(window, demo):
    page = open_playlist(window)
    start = ids(page.songs)
    window.connection._set_state(router.OFFLINE)
    more(select(page, 0, 2), "remove")
    assert ids(page.songs) == [start[1]] + start[3:]
    message = window.toasts_seen[-1]
    assert message.startswith("Removed 2 songs. ")
    window.undos[message]()
    assert ids(page.songs) == start
    more(select(page, 0, 2), "remove")
    window.connection._set_state(REMOTE)
    run_until(lambda: not window.sender.outbox.entries, 10)
    assert demo._find_playlist("pl-commute")["entries"] == [start[1]] + start[3:]


def test_server_songs_and_local_entries_go_together(window, folder, demo):  # noqa: F811
    """The server's index counts only its own songs; one Undo puts the
    entries of the phone back too."""
    from nauta import playlist_edit
    add_folder(window, folder)
    local = sorted(window.local.songs.values(), key=lambda s: s["track"])[:2]
    playlist_edit.add_local(window, {"id": "pl-commute", "name": "Commute"}, local)
    run_until(lambda: window.local_state.count("pl-commute") == 2, 15)
    page = open_playlist(window)
    server = demo._find_playlist("pl-commute")["entries"][:]
    # Both to the start, before all the server's songs.
    for _ in local:
        page._moved(len(page.songs) - 1, 0)
        run_until(lambda: page.stack.get_visible_child_name() == "content", 15)
    shown = ids(page.songs)
    assert shown[2:] == server
    selection = select(page, 0, 1, 3)
    assert "Upload 2 songs to Server" in all_labels(selection.more_menu()[0])
    more(selection, "remove")
    run_until(lambda: demo._find_playlist("pl-commute")["entries"]
              == [server[0]] + server[2:], 15)
    run_until(lambda: "Removed 3 songs" in window.undos, 15)
    assert window.local_state.count("pl-commute") == 0
    window.undos["Removed 3 songs"]()
    run_until(lambda: demo._find_playlist("pl-commute")["entries"] == server, 15)
    run_until(lambda: ids(page.songs) == shown, 15)


def test_a_refused_removal_keeps_everything(window, folder, demo, monkeypatch):  # noqa: F811
    from nauta import playlist_edit
    from nauta.api import SubsonicError
    add_folder(window, folder)
    song = next(iter(window.local.songs.values()))
    playlist_edit.add_local(window, {"id": "pl-commute", "name": "Commute"}, [song])
    run_until(lambda: window.local_state.count("pl-commute") == 1, 15)
    page = open_playlist(window)

    def refuse(*_, **__):
        raise SubsonicError(50, "not allowed")
    monkeypatch.setattr(window.connection.api, "update_playlist", refuse)
    more(select(page, 0, len(page.songs) - 1), "remove")
    run_until(lambda: window.toasts_seen[-1].startswith("Can't remove the songs"), 15)
    assert window.local_state.count("pl-commute") == 1


def test_the_selection_fits_the_phone_with_touch_targets(window):
    page = open_playlist(window)
    selection = select(page, 0)
    selection.select_all()
    minimum = selection.measure(Gtk.Orientation.HORIZONTAL, -1)[0]
    assert minimum <= 360
    for button in selection.buttons:
        width, height = (button.measure(o, -1)[0] for o in (
            Gtk.Orientation.HORIZONTAL, Gtk.Orientation.VERTICAL))
        assert height >= 44 and max(width, 360 // 4 - 12) >= 44


def test_it_opens_at_the_song_it_was_started_from(window):
    page = open_album(window)
    last = len(page.album["song"]) - 1
    selection = select(page, last)
    row = selection.list.get_row_at_index(last)
    scrolled = selection.get_child().get_content()
    run_until(lambda: row.get_mapped() and scrolled.get_vadjustment().get_value() > 0
              or scrolled.get_vadjustment().get_upper()
              <= scrolled.get_vadjustment().get_page_size() > 0)
    ok, bounds = row.compute_bounds(scrolled)
    assert ok and bounds.get_y() >= 0
    assert bounds.get_y() + bounds.get_height() <= scrolled.get_height()
