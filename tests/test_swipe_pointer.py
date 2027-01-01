"""Swipes and long presses on song rows with a real pointer (issues #192
and #253).
xdotool moves the X server's pointer, so GTK's own gestures decide who
gets the press; emitting their signals would not show that. Needs an X11
display and xdotool (scripts/check.sh installs it). A mouse, not a
finger, and the GTK installed here, not the phone's."""
import os
import shutil
import subprocess

import pytest

from conftest import run_until, visible

if not os.environ.get("DISPLAY") or shutil.which("xdotool") is None:
    pytest.skip("needs an X11 display and xdotool", allow_module_level=True)

from test_library_ui import open_album, window  # noqa: E402,F401
import gi  # noqa: E402
from gi.repository import Gdk, GLib, Graphene, Gtk  # noqa: E402

if not type(Gdk.Display.get_default()).__name__.startswith("X11"):
    pytest.skip("needs GTK on X11", allow_module_level=True)

gi.require_version("GdkX11", "4.0")
from gi.repository import GdkX11  # noqa: E402,F401  (Surface.get_xid)

pytestmark = pytest.mark.usefixtures("quiet")


def wait(milliseconds):
    """Let the app run for a while: the time is what is tested."""
    loop = GLib.MainLoop()
    GLib.timeout_add(milliseconds, loop.quit)
    loop.run()


def long_press_time():
    return Gtk.Settings.get_default().props.gtk_long_press_time


class Pointer:
    """The X pointer, in coordinates of a widget where it pressed."""

    def __init__(self):
        self.down = False

    def _do(self, *args):
        subprocess.run(["xdotool", *map(str, args)], check=True, timeout=10)
        wait(20)

    def press(self, widget, x, y):
        native = widget.get_native()
        ok, at = widget.compute_point(native, Graphene.Point().init(x, y))
        assert ok
        left, top = native.get_surface_transform()
        self.xid = native.get_surface().get_xid()
        self.x, self.y = round(at.x + left), round(at.y + top)
        self.move(0)
        self._do("mousedown", 1)
        self.down = True

    def move(self, dx, dy=0):
        self._do("mousemove", "--window", self.xid, self.x + dx, self.y + dy)

    def release(self):
        self.down = False
        self._do("mouseup", 1)


@pytest.fixture
def pointer():
    p = Pointer()
    yield p
    if p.down:
        p.release()


@pytest.fixture
def menus(monkeypatch):
    """The song menus that were opened: the ids of their songs."""
    from nauta.actions import SongActions
    opened, real = [], SongActions.open

    def open_menu(self, anchor, song, index):
        opened.append(song["id"])
        return real(self, anchor, song, index)
    monkeypatch.setattr(SongActions, "open", open_menu)
    return opened


def ready(row):
    """The row is laid out, with its page at rest."""
    run_until(lambda: row.get_mapped() and row.get_width() > 200)
    wait(100)
    return row


def next_up(window):
    page = open_album(window)
    window.player.play(page.album["song"], 0)
    window.show_now_playing()
    now = visible(window)
    scroller = now.queue.get_ancestor(Gtk.ScrolledWindow)
    row = ready(now.queue.list.get_row_at_index(0))
    # Next Up is below the player's buttons on a small window.
    ok, at = row.compute_point(scroller, Graphene.Point())
    assert ok
    adjustment = scroller.get_vadjustment()
    adjustment.set_value(adjustment.get_value() + at.y - 100)
    wait(100)
    return now.queue


def swipe(pointer, row, hold):
    """Press on the row and move left past a third of it in 8 steps;
    keep the button down for `hold` ms before lifting it."""
    width = row.get_width()
    pointer.press(row, width * 0.7, row.get_height() / 2)
    for step in range(1, 9):
        pointer.move(-round(width * 0.5 * step / 8))
    assert row.get_child().offset < 0       # the swipe has the drag
    wait(hold)
    pointer.release()


@pytest.mark.parametrize("slow", [True, False], ids=["slow", "quick"])
def test_a_swipe_in_next_up_opens_no_menu(window, pointer, menus, slow):
    queue = next_up(window)
    before = list(window.player.upcoming)
    swipe(pointer, queue.list.get_row_at_index(0),
          long_press_time() + 300 if slow else 0)
    # The long press's time also passes after a quick swipe.
    wait(long_press_time() + 300)
    assert menus == []
    assert window.player.upcoming == before[1:]


@pytest.mark.parametrize("slow", [True, False], ids=["slow", "quick"])
def test_a_swipe_on_an_album_opens_no_menu(window, pointer, menus, slow):
    """The row stays there after this swipe."""
    page = open_album(window)
    songs = page.album["song"]
    window.player.play(songs[:1])
    row = ready(page.list.get_row_at_index(1))
    swipe(pointer, row, long_press_time() + 300 if slow else 0)
    wait(long_press_time() + 300)
    assert menus == []
    assert window.player.queue == [songs[0], songs[1]]
    assert row.get_child().offset == 0
    # The row's next long press works again.
    pointer.press(row, row.get_width() / 2, row.get_height() / 2)
    wait(long_press_time() + 300)
    assert menus == [songs[1]["id"]]


def test_a_long_press_opens_the_menu_and_ends_the_swipe(window, pointer, menus):
    page = open_album(window)
    songs = page.album["song"]
    window.player.play(songs[:1])
    row = ready(page.list.get_row_at_index(1))
    pointer.press(row, row.get_width() * 0.7, row.get_height() / 2)
    wait(long_press_time() + 300)
    assert menus == [songs[1]["id"]]
    pointer.move(-round(row.get_width() * 0.5))
    assert row.get_child().offset == 0
    pointer.release()
    assert window.player.queue == songs[:1]


def test_holding_the_drag_handle_opens_no_menu(window, pointer, menus):
    queue = next_up(window)
    before = list(window.player.upcoming)
    row = queue.list.get_row_at_index(0)
    handle = row.get_child().child.get_first_child()
    pointer.press(handle, 22, handle.get_height() / 2)
    pointer.move(0, round(row.get_height() * 1.2))
    wait(long_press_time() + 300)
    assert queue.reorder.row is row
    pointer.release()
    wait(long_press_time() + 300)
    assert menus == []
    assert window.player.upcoming == [before[1], before[0], *before[2:]]


def test_a_press_ends_when_next_up_is_filled_again(window, pointer, menus):
    """As when the song changes while the finger is down. Whoever still
    holds the old row (`row` here) keeps its long press alive: its menu
    on a row outside every window crashed GTK (#253)."""
    queue = next_up(window)
    row = queue.list.get_row_at_index(0)
    pointer.press(row, row.get_width() * 0.7, row.get_height() / 2)
    window.player.next()
    assert row.get_root() is None
    wait(long_press_time() + 300)
    assert menus == []
    pointer.release()
    # The new row's long press works.
    row = ready(queue.list.get_row_at_index(0))
    pointer.press(row, row.get_width() * 0.7, row.get_height() / 2)
    wait(long_press_time() + 300)
    assert menus == [row.song["id"]]


def test_a_press_ends_when_the_window_is_closed(window, pointer, menus):
    """It is only hidden while music plays."""
    page = open_album(window)
    window.player.play(page.album["song"][:1])
    row = ready(page.list.get_row_at_index(1))
    pointer.press(row, row.get_width() / 2, row.get_height() / 2)
    window.close()
    assert not row.get_mapped()
    wait(long_press_time() + 300)
    assert menus == []
