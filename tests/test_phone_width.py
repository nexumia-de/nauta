"""Pages with the cover, title and Play / Shuffle header fit the 360 px
phone screen (#66, rule 1 of the toolkit's adaptive libadwaita rules):
their minimum width, which the window can't go below, stays at 360 px or
less, also with long titles and button labels. Needs a display."""
import os

import pytest

from conftest import run_until, visible

if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
    pytest.skip("needs a display", allow_module_level=True)

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk  # noqa: E402

from test_library_ui import open_album, window  # noqa: E402,F401

pytestmark = pytest.mark.usefixtures("quiet")

PHONE = 360
LONG = "Zufallswiedergabe aller Titel dieses Albums"


def min_width(widget):
    return widget.measure(Gtk.Orientation.HORIZONTAL, -1)[0]


def title_label(header):
    child = header.get_first_child()
    while not (isinstance(child, Gtk.Label) and child.has_css_class("title-2")):
        child = child.get_next_sibling()
    return child


def loaded(window):
    page = visible(window)
    run_until(lambda: page.stack.get_visible_child_name() == "content")
    return page


def test_album_page_fits_the_phone(window):
    page = open_album(window)
    assert min_width(page) <= PHONE


def test_album_page_fits_with_long_labels(window):
    # Longer labels (a translation, a long album name) ellipsize or wrap
    # instead of widening the page.
    page = open_album(window)
    for button in (page.header.play_button, page.header.shuffle_button):
        button.get_child().set_label(LONG)
    page.set_title(LONG * 3)
    title_label(page.header).set_label(LONG.replace(" ", "") * 3)
    assert min_width(page) <= PHONE


def test_playlist_page_fits_the_phone(window):
    window.show_playlist({"id": "pl-commute", "name": "Commute"})
    assert min_width(loaded(window)) <= PHONE


def test_liked_songs_page_fits_the_phone(window):
    window.show_liked()
    assert min_width(loaded(window)) <= PHONE
