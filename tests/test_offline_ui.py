"""The Download switch on the album, playlist and Liked Songs pages and
the "downloaded" mark of song rows, through the real widgets against the
demo server (docs/offline.md). Needs a display."""
import os

import pytest

from conftest import run_until, visible

if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
    pytest.skip("needs a display", allow_module_level=True)

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk  # noqa: E402

from nauta import offline  # noqa: E402
from test_library_ui import ALBUM, open_album, window  # noqa: E402,F401

pytestmark = pytest.mark.usefixtures("quiet")


@pytest.fixture(autouse=True)
def unmetered(monkeypatch):
    monkeypatch.setattr(offline.download_network, "metered", lambda monitor=None: False)


def children(widget):
    child = widget.get_first_child()
    while child is not None:
        yield child
        yield from children(child)
        child = child.get_next_sibling()


def marks(page):
    return [w for w in children(page) if isinstance(w, Gtk.Image)
            and w.get_tooltip_text() == "Downloaded" and w.get_visible()]


def test_the_switch_downloads_an_album_and_takes_it_back(window):
    page = open_album(window)
    songs = page.album["song"]
    button = page.download
    assert button.get_tooltip_text() == "Download to This Phone" and not marks(page)

    button.emit("clicked")
    run_until(lambda: button.get_tooltip_text().startswith("Downloaded"), 30)
    assert window.offline.status("album", ALBUM)[0] == offline.FINISHED
    assert button.has_css_class("accent")
    assert len(marks(page)) == len(songs)
    assert all(window.offline.path(s["id"]) for s in songs)

    button.emit("clicked")      # off: at once, with an Undo toast
    assert window.offline.status("album", ALBUM)[0] == offline.NONE
    assert button.get_tooltip_text() == "Download to This Phone" and not marks(page)


def test_a_downloaded_song_plays_from_the_phone(window, demo):
    page = open_album(window)
    page.download.emit("clicked")
    run_until(lambda: window.offline.status("album", ALBUM)[0] == offline.FINISHED, 30)
    demo.requests.clear()
    window.player.play(page.album["song"], 0)
    run_until(lambda: window.player.position > 0.3, 15)
    assert not [r for r in demo.requests if "/rest/stream" in r[1]]


def test_liked_songs_and_playlists_have_the_switch(window):
    from nauta.liked import LikedPage
    from nauta.pages import PlaylistPage
    window.show_liked()
    page = visible(window)
    assert isinstance(page, LikedPage)
    run_until(lambda: page.stack.get_visible_child_name() == "content")
    assert [w for w in children(page) if isinstance(w, Gtk.Button)
            and w.get_tooltip_text() == "Download to This Phone"]

    window.show_playlist({"id": "pl-commute"})
    page = visible(window)
    assert isinstance(page, PlaylistPage)
    run_until(lambda: page.stack.get_visible_child_name() == "content")
    assert page.download.get_tooltip_text() == "Download to This Phone"


def test_signing_out_closes_the_downloads(window):
    """Sign Out in the preferences shows the setup page without the
    "signed-out" signal; the next account must not get these downloads."""
    assert window.offline is not None
    window.connection.sign_out()
    window.show_setup()
    assert window.offline is None and window.player.offline is None


def test_the_old_library_page_is_gone_after_signing_out(window):
    """The page listened to the connection and stayed alive after Sign
    Out, reloading its views for the next account (#109)."""
    import gc
    import weakref

    page = weakref.ref(window.main)
    assert page() is not None
    window.connection.sign_out()
    window.show_setup()
    run_until(lambda: (gc.collect(), page() is None)[1])
    assert page() is None


def test_a_row_mark_lets_go_of_the_manager(window):
    """Rows are only removed, never destroyed: the mark must not keep
    a handler on the manager for every row ever shown."""
    import gc

    from gi.repository import GObject

    from nauta import offline_button

    class Manager(GObject.Object):
        __gsignals__ = {"changed": (GObject.SignalFlags.RUN_FIRST, None, ())}

        def downloaded(self, song_id):
            return True

        def path(self, song_id):
            return None

    class Owner:
        offline = Manager()

    manager = Owner.offline
    box = Gtk.Box()
    box.append(offline_button.mark(Owner, "tr-1"))
    manager.emit("changed")
    signal = GObject.signal_lookup("changed", Manager)
    assert GObject.signal_has_handler_pending(manager, signal, 0, False)
    box.remove(box.get_first_child())
    gc.collect()
    manager.emit("changed")
    assert not GObject.signal_has_handler_pending(manager, signal, 0, False)
