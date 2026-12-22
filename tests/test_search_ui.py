"""The Search view of the main page (issue #70): a view of the library in
the bottom bar, results with Songs first, Show All and Find New Music at
the end (docs/design.md, "Search"). Needs a display."""
import os

import pytest

from conftest import run_until, visible

if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
    pytest.skip("needs a display", allow_module_level=True)

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk  # noqa: E402

from test_library_ui import window  # noqa: E402,F401

pytestmark = pytest.mark.usefixtures("quiet")


def song(n):
    return {"id": f"tr-{n}", "title": f"Song {n}", "artist": "Harbour",
            "album": "Docks", "duration": 180}


FOUND = {"song": [song(n) for n in range(8)],
         "artist": [{"id": "ar-1", "name": "Harbour", "albumCount": 2}],
         "album": [{"id": "al-1", "name": "Docks", "artist": "Harbour",
                    "year": 2021}]}


def sections(view):
    """The titles of the result blocks, top to bottom."""
    clamp = view.stack.get_child_by_name("results").get_child().get_child()
    titles = []
    for block in clamp.get_child():
        if isinstance(block, Gtk.ListBox):   # the Find New Music row
            titles.append(block.get_row_at_index(0).get_title())
            continue
        first = block.get_first_child()
        if isinstance(first, Gtk.Box):       # a title with Show All
            first = first.get_first_child()
        titles.append(first.get_label())
    return titles


def icons(widget):
    """The icon names of every image inside widget."""
    names = [widget.get_icon_name()] if isinstance(widget, Gtk.Image) else []
    child = widget.get_first_child()
    while child is not None:
        names += icons(child)
        child = child.get_next_sibling()
    return names


def focused(window, widget):
    focus = window.get_focus()
    return focus is not None and focus.is_ancestor(widget)


def rows(listbox):
    return list(listbox)


def test_search_is_a_view_in_the_bottom_bar(window):
    main = window.main
    names = [page.get_name() for page in main.stack.get_pages()]
    assert names == ["albums", "artists", "playlists", "search"]
    page = main.stack.get_page(main.views["search"])
    assert page.get_icon_name() == "system-search-symbolic"
    assert page.get_title() == "Search"
    # Choosing it focuses the entry; Ctrl+F comes back to it from a page.
    main.stack.set_visible_child_name("search")
    assert focused(window, main.views["search"].entry)
    window.show_artist({"id": "ar-1", "name": "Harbour"})
    window.show_search()
    assert visible(window) is main
    assert main.stack.get_visible_child_name() == "search"
    window.show_view(0)
    assert main.stack.get_visible_child_name() == "albums"
    # Back to results already found: no keyboard over them.
    main.views["search"].entry.set_text("harbour")
    window.set_focus(None)
    main.stack.set_visible_child_name("search")
    assert not focused(window, main.views["search"].entry)
    window.show_search()                 # Ctrl+F
    assert focused(window, main.views["search"].entry)


def test_songs_come_first_then_artists_albums_and_find(window, monkeypatch):
    asked = []
    monkeypatch.setattr(window, "read", lambda method, done, *a, **k: asked.append(done))
    view = window.main.views["search"]
    view.search("harbour")
    asked[-1](FOUND, None)
    assert view.get_visible_child_name() == "results"
    assert sections(view) == ["Songs", "Artists", "Albums", "Find New Music"]

    clamp = view.stack.get_child_by_name("results").get_child().get_child()
    songs = clamp.get_child().get_first_child()
    head, holder = songs.get_first_child(), songs.get_last_child()
    more = head.get_last_child()
    assert more.measure(Gtk.Orientation.VERTICAL, -1)[0] >= 44   # touch target
    assert len(rows(holder.get_child())) == 5
    played = []
    monkeypatch.setattr(window.player, "play", lambda s, i: played.append((s, i)))
    holder.get_child().emit("row-activated", holder.get_child().get_row_at_index(2))
    assert played == [(FOUND["song"], 2)]
    more.emit("clicked")
    assert len(rows(holder.get_child())) == 8 and not more.get_visible()

    # Albums are compact rows that open the album page.
    albums = clamp.get_child().get_last_child().get_prev_sibling().get_last_child()
    album = albums.get_row_at_index(0)
    assert isinstance(album, Adw.ActionRow)
    assert album.get_subtitle() == "Harbour · 2021"

    # Find New Music takes the query along and says "add", not "download" (#68).
    assert view._find_row.get_subtitle() == "Look for “harbour” to add to your library"
    assert "system-search-symbolic" in icons(view._find_row)
    assert "folder-download-symbolic" not in icons(view._find_row)
    shown = []
    monkeypatch.setattr(window, "show_find_music", shown.append)
    view._find_row.emit("activated")
    assert shown == ["harbour"]


def test_few_songs_have_no_show_all(window, monkeypatch):
    asked = []
    monkeypatch.setattr(window, "read", lambda method, done, *a, **k: asked.append(done))
    view = window.main.views["search"]
    view.search("docks")
    asked[-1]({"song": FOUND["song"][:2], "artist": [], "album": []}, None)
    assert sections(view) == ["Songs", "Find New Music"]


def test_the_demo_library_lists_songs_first(window):
    view = window.main.views["search"]
    window.show_search("harbour")      # app.search-for, for screenshots
    assert view.entry.get_text() == "harbour"
    run_until(lambda: view.get_visible_child_name() == "results")
    titles = sections(view)
    assert titles[-1] == "Find New Music"
    assert titles[0] == "Songs", titles


def test_search_for_asks_once(window, monkeypatch):
    """The entry's delayed search-changed after search() asks no second
    time; on a server the results would turn back into a spinner."""
    from gi.repository import GLib
    asked = []
    monkeypatch.setattr(window, "read",
                        lambda method, done, *a, **k: asked.append((method, a)))
    window.show_search("harbour")
    waited = []
    GLib.timeout_add(500, lambda: waited.append(1))
    run_until(lambda: waited)
    assert asked == [("search", ("harbour",))]
    view = window.main.views["search"]
    view.entry.set_text("harbour lights")
    run_until(lambda: len(asked) == 2)
    assert asked[-1] == ("search", ("harbour lights",))


def test_the_four_views_fit_the_header_switcher(window):
    """In the narrowest wide window the header switcher shows every
    label uncut, also with the Albums sort button beside the menu."""
    from nauta.window import NARROW_SP
    main = window.main
    main.show_view(0)

    # The default size includes the decorations' margins under xvfb.
    # Hiding and presenting the window again let it grow to the Albums
    # grid's natural width (990 px), so it is resized while shown.
    run_until(lambda: window.get_width() > 0)
    margin = window.get_default_size()[0] - window.get_width()
    window.set_default_size(NARROW_SP + 1 + margin, 600)
    run_until(lambda: window.get_width() == NARROW_SP + 1)
    run_until(lambda: main.header.get_title_widget() is main.switcher
              and main.switcher.get_width() > 0)
    assert main.sort_button.get_visible()

    def labels(widget):
        child = widget.get_first_child()
        while child is not None:
            if isinstance(child, Gtk.Label) and child.get_mapped():
                yield child
            yield from labels(child)
            child = child.get_next_sibling()
    shown = list(labels(main.switcher))
    assert {label.get_text() for label in shown} >= {"Albums", "Search"}
    for label in shown:
        assert label.get_width() >= label.measure(Gtk.Orientation.HORIZONTAL, -1)[1], \
            label.get_text()
        assert not label.get_layout().is_ellipsized(), label.get_text()


def test_new_songs_on_the_phone_search_again(window, monkeypatch):
    """A scan of the music folders (MainPage.phone_changed) searches
    again, also on the server, whose answers get the phone's songs
    (docs/local-music.md); the search view has the views' `phone` like
    the others."""
    asked = []
    monkeypatch.setattr(window, "read",
                        lambda method, done, *a, **k: asked.append((method, a)))
    view = window.main.views["search"]
    view.search("harbour")
    assert not view.phone
    window.main.phone_changed()
    assert [a for a in asked if a[0] == "search"] == [("search", ("harbour",))] * 2
    monkeypatch.setattr(window.reader, "phone", lambda only_downloaded=False: True)
    window.main.phone_changed()
    assert [a for a in asked if a[0] == "search"] == [("search", ("harbour",))] * 3


def test_sign_out_stops_listening_to_the_connection(window, monkeypatch):
    """MainPage.close() (Sign Out) also drops the search view's handler,
    so the old page is not kept alive by the connection (#109), and an
    answer that comes after it is dropped."""
    from gi.repository import GObject
    monkeypatch.setattr(window, "read", lambda *a, **k: None)
    view = window.main.views["search"]
    view.search("harbour")
    handler = view._handler
    assert GObject.signal_handler_is_connected(window.connection, handler)
    window.main.close()
    assert not GObject.signal_handler_is_connected(window.connection, handler)
    late = view._searches - 1            # a search sent before Sign Out
    view._on_results("harbour", late, FOUND, None)
    assert view.stack.get_child_by_name("results") is None
    window.main.close()                  # twice does no harm
