"""Now Playing in a desktop window puts Next Up beside the player, on a
phone under it (#73). Needs a display."""
import os

import pytest

from conftest import run_until, visible

if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
    pytest.skip("needs a display", allow_module_level=True)

from test_library_ui import open_album, window  # noqa: E402,F401

pytestmark = pytest.mark.usefixtures("quiet")


def now_playing(window, width):
    page = open_album(window)
    window.player.play(page.album["song"], 0)
    window.show_now_playing()
    playing = visible(window)
    window.set_default_size(width, 700)
    window.present()
    return playing


def test_next_up_beside_the_player_when_wide(window):
    playing = now_playing(window, 1000)
    run_until(lambda: playing.wide)
    assert playing.queue.get_parent() is playing.side_box
    assert playing.side.get_visible()
    # The rows keep their 40 px covers with room to spare.
    run_until(lambda: playing.queue.list.get_row_at_index(0).get_width() > 0)
    row = playing.queue.list.get_row_at_index(0)
    from nauta.widgets import Cover
    cover = next(w for w in descendants(row) if isinstance(w, Cover))
    assert cover.get_child().get_width() == 40
    # Narrower again (a phone): under the player once more.
    window.set_default_size(360, 700)
    run_until(lambda: not playing.wide)
    assert playing.queue.get_parent() is playing.body
    assert not playing.side.get_visible()


def descendants(widget):
    child = widget.get_first_child()
    while child is not None:
        yield child
        yield from descendants(child)
        child = child.get_next_sibling()


def test_player_takes_the_whole_width_when_nothing_comes_next(window):
    """With an empty Next Up the column beside the player is hidden, so
    the player is not pushed into the left half of a wide window."""
    page = open_album(window)
    window.player.play(page.album["song"], len(page.album["song"]) - 1)
    window.show_now_playing()
    playing = visible(window)
    window.set_default_size(1000, 700)
    window.present()
    run_until(lambda: playing.wide)
    assert not playing.queue.get_visible()
    assert not playing.side.get_visible()
    # A song added to Next Up opens the column; clearing closes it again.
    window.player.play_next([page.album["song"][0]])
    run_until(lambda: playing.side.get_visible())
    window.player.clear_upcoming()
    run_until(lambda: not playing.side.get_visible())
