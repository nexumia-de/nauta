"""The server's lists for the local songs come in the background (#134,
docs/local-music.md): the pages show the server's music at once and take
the local songs in place when the lists are there. Needs a display."""
import os
import threading

import pytest

from conftest import run_until, visible

if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
    pytest.skip("needs a display", allow_module_level=True)

from nauta import local_online  # noqa: E402
from nauta.demo_local import make  # noqa: E402
from nauta.local_merge import MERGED  # noqa: E402
from test_library_ui import ALBUM, SONG, window  # noqa: E402,F401
from test_local_ui import add_folder  # noqa: E402

pytestmark = pytest.mark.usefixtures("quiet")


class SlowLists:
    """local_online.catalogue that waits until `gate` is set."""

    def __init__(self):
        self.gate, self.calls = threading.Event(), 0

    def __call__(self, api, stopped):
        self.calls += 1
        assert self.gate.wait(30)
        return local_online.catalogue(api, stopped)


@pytest.fixture
def slow(window):
    lists = window.local_online._fetch = SlowLists()
    yield lists
    lists.gate.set()


@pytest.fixture
def folder(tmp_path):
    """An album only on the phone, and two songs of the server's Low
    Tide: one it has, one it lacks."""
    root = tmp_path / "Card"
    root.mkdir()
    make(str(root / "1.flac"), seconds=1, title="Nothing", artist="Zed", album="Zero",
         track_number=1)
    make(str(root / "2.flac"), seconds=1, title="Morning Swell", artist="Harbour Lights",
         album="Low Tide", track_number=1, musicbrainz_trackid="rec-lowtide-1")
    make(str(root / "3.flac"), seconds=1, title="Sea Glass (Demo)",
         artist="Harbour Lights", album="Low Tide", track_number=7)
    return root


def shown(view):
    return view.get_visible_child_name() == "content"


def names(view):
    return [entry.data["name"] for entry in view.store]


def open_views(window, *names):
    for name in names:
        window.main.stack.set_visible_child_name(name)
        run_until(lambda: shown(window.main.views[name]))


def test_pages_show_at_once_and_take_the_local_songs_later(window, slow, folder):
    open_views(window, "artists", "albums")
    add_folder(window, folder)
    run_until(lambda: slow.calls == 1)
    # Everything opens while the server is still listing its albums.
    window.show_album({"id": ALBUM, "name": "Low Tide"})
    album = visible(window)
    run_until(lambda: album.stack.get_visible_child_name() == "content")
    songs = len(album.album["song"])
    window.show_artist({"id": album.album["artistId"], "name": "Harbour Lights"})
    artist = visible(window)
    run_until(lambda: artist.stack.get_visible_child_name() == "content")
    albums, artists = window.main.views["albums"], window.main.views["artists"]
    assert "Zero" not in names(albums) and "Zed" not in names(artists)
    assert not window.offline.downloaded(SONG)
    grid, before = albums.get_child_by_name("content"), names(albums)

    slow.gate.set()
    run_until(lambda: "Zero" in names(albums) and "Zed" in names(artists))
    # In place: the same grid, the server's albums untouched.
    assert albums.get_child_by_name("content") is grid
    assert [n for n in names(albums) if n != "Zero"] == before
    run_until(lambda: len(album.album["song"]) == songs + 1)
    assert album.album["song"][-1]["title"] == "Sea Glass (Demo)"
    assert window.offline.downloaded(SONG)
    assert slow.calls == 1


def test_a_page_that_is_still_loading_gets_them_too(window, slow, folder):
    """The lists arrive between the two pages of the album list."""
    from nauta import library
    open_views(window, "albums")
    albums = window.main.views["albums"]
    before = names(albums)
    add_folder(window, folder)
    run_until(lambda: slow.calls == 1)
    size, library.PAGE = library.PAGE, 2
    read, held = albums.read, []
    try:
        albums.read = lambda method, done, *args: (
            read(method, done, *args) if args[-1] == 0 else held.append((method, done, args)))
        albums.load()
        run_until(lambda: held)
        slow.gate.set()
        run_until(lambda: albums._merge_due)
        assert "Zero" not in names(albums)
        albums.read = read
        method, done, args = held.pop()
        read(method, done, *args)
        run_until(lambda: "Zero" in names(albums))
    finally:
        library.PAGE = size
    assert sorted(names(albums)) == sorted([*before, "Zero"])


@pytest.mark.parametrize("opened_first", [True, False])
def test_liked_songs_note_their_files(window, slow, folder, opened_first):
    """Liked Songs open when the lists come, and opened after."""
    window.favourites.set_liked("song", {"id": SONG}, True)
    run_until(lambda: SONG in window.favourites.ids)
    add_folder(window, folder)
    run_until(lambda: slow.calls == 1)

    def open_liked():
        window.show_liked()
        liked = visible(window)
        run_until(lambda: liked.stack.get_visible_child_name() == "content")
        assert SONG in [s["id"] for s in liked.songs]
    if opened_first:
        open_liked()
        assert not window.offline.downloaded(SONG)
    slow.gate.set()
    run_until(lambda: window.local_online.latest is not None)
    if not opened_first:
        open_liked()
    run_until(lambda: window.offline.downloaded(SONG))


def test_search_results_take_the_local_ones(window, slow, folder):
    add_folder(window, folder)
    search = window.main.views["search"]
    window.show_search("nothing")
    run_until(lambda: search.get_visible_child_name() == "empty")
    slow.gate.set()
    run_until(lambda: search.get_visible_child_name() == "results")
    assert [s["title"] for s in search._found["song"]] == ["Nothing"]


def long_list(window, name):
    """The Albums or Artists view at phone size with 300 server items,
    which all sort after the local album Zero and its artist Zed."""
    from nauta.widgets import Entry
    window.connection.account.album_sort = "alphabeticalByName"
    # A size set before the window has its first one is lost, and a later
    # one arrives some frames after: the layout for it would come after a
    # test has scrolled, and send the grid to its top (#164).
    run_until(lambda: window.get_width() > 0)
    window.set_default_size(360, 720)
    run_until(lambda: 0 < window.get_width() <= 360)
    open_views(window, name)
    view = window.main.views[name]
    view.store.splice(0, len(view.store), [Entry(
        {"id": f"id-{n}", "name": f"Zz {n:03}", "artist": "Ann"}) for n in range(300)])
    adjustment = view.get_child_by_name("content").get_vadjustment()
    run_until(lambda: view.get_mapped() and adjustment.get_upper() > 10000)
    frames(window)
    return view, adjustment


def frames(window, count=5):
    clock = window.get_frame_clock()
    window.queue_draw()
    seen, start = [], clock.get_frame_counter()
    run_until(lambda: window.queue_draw() or seen.append(1)
              or clock.get_frame_counter() > start + count)


LISTS = pytest.mark.parametrize("name, first", [("albums", "Zero"), ("artists", "Zed")])


@LISTS
def test_a_list_keeps_its_place_when_the_lists_come(window, slow, folder, name, first):
    view, adjustment = long_list(window, name)
    adjustment.set_value(8000)
    frames(window)
    add_folder(window, folder)
    slow.gate.set()
    run_until(lambda: names(view)[0] == first)
    frames(window)
    assert len(view.store) == 301
    # Less than two rows of cards off.
    assert abs(adjustment.get_value() - 8000) < 500


@LISTS
@pytest.mark.parametrize("away", ["tab", "page"])
def test_a_list_not_on_screen_keeps_its_place(window, slow, folder, name, first, away):
    """The lists come while another tab, or a page above, is shown (#164)."""
    view, adjustment = long_list(window, name)
    adjustment.set_value(8000)
    frames(window)
    if away == "tab":
        window.main.stack.set_visible_child_name("playlists")
    else:
        window.show_liked()
    run_until(lambda: not view.get_mapped())
    add_folder(window, folder)
    slow.gate.set()
    run_until(lambda: window.local_online.latest is not None)
    frames(window)
    if away == "tab":
        window.main.stack.set_visible_child_name(name)
    else:
        window.nav.pop()
    run_until(lambda: view.get_mapped() and names(view)[0] == first)
    frames(window)
    assert len(view.store) == 301
    assert abs(adjustment.get_value() - 8000) < 500


def resize(window, width, height):
    """Another window size, as when the phone is rotated."""
    window.set_default_size(width, height)
    # The default size counts the window's border, the width does not.
    run_until(lambda: abs(window.get_width() - width) < 20
              and abs(window.get_height() - height) < 20)
    frames(window, 10)


@LISTS
@pytest.mark.parametrize("wide", [(720, 360), (1000, 700)])
def test_a_list_keeps_its_place_when_the_phone_is_rotated(window, name, first, wide):
    """To the wide layout and back (#168): GTK gave the focus to the first
    artist, and the list scrolled to it."""
    view, adjustment = long_list(window, name)
    adjustment.set_value(8000)
    frames(window)
    resize(window, *wide)
    resize(window, 360, 720)
    assert abs(adjustment.get_value() - 8000) < 500
    assert window.get_content().get_can_focus()     # for the keyboard again


def test_typing_a_search_goes_on_when_the_phone_is_rotated(window):
    long_list(window, "artists")
    window.main.show_search()
    entry = window.main.views["search"].entry
    entry.set_text("low")
    entry.set_position(2)
    for size in ((720, 360), (360, 720)):
        resize(window, *size)
        focus = window.get_focus()
        assert focus is not None and focus.is_ancestor(entry)
        # The next letter does not replace the text.
        assert entry.get_position() == 2 and not entry.get_selection_bounds()


@LISTS
def test_a_local_item_sorting_first_is_seen_at_the_top(window, slow, folder, name, first):
    view, adjustment = long_list(window, name)
    add_folder(window, folder)
    slow.gate.set()
    run_until(lambda: names(view)[0] == first)
    frames(window)
    assert adjustment.get_value() == 0


def test_a_scan_leaves_the_servers_list_in_place(window, folder):
    open_views(window, "albums")
    albums = window.main.views["albums"]
    grid = albums.get_child_by_name("content")
    add_folder(window, folder)
    run_until(lambda: "Zero" in names(albums))
    (folder / "1.flac").unlink()
    window.local.rescan()
    run_until(lambda: "Zero" not in names(albums))
    assert albums.get_child_by_name("content") is grid
    assert not any(entry.data.get(MERGED) for entry in albums.store)


def test_refresh_reads_the_server_and_the_folders_again(window, demo, folder):
    open_views(window, "albums")
    albums = window.main.views["albums"]
    fetch, calls = window.local_online._fetch, []

    def counted(api, stopped):
        calls.append(1)
        return fetch(api, stopped)
    window.local_online._fetch = counted
    add_folder(window, folder)
    run_until(lambda: "Zero" in names(albums))
    assert len(calls) == 1
    # New on the server and new in the folder since.
    demo.library["albums"].append({**demo.library["albums"][0], "id": "al-new",
                                   "name": "Brand New"})
    make(str(folder / "4.flac"), seconds=1, title="Late", artist="Zed", album="Zone")
    window.get_application().activate_action("refresh", None)
    run_until(lambda: {"Brand New", "Zero", "Zone"} <= set(names(albums)))
    run_until(lambda: len(calls) == 2)
    assert names(albums).count("Zero") == 1


def test_signing_out_while_the_lists_are_read(window, slow, folder):
    add_folder(window, folder)
    open_views(window, "albums")
    run_until(lambda: slow.calls == 1)
    online = window.local_online
    window.show_setup()
    slow.gate.set()
    run_until(lambda: not online._reading)
    assert online.latest is None and window.local_online is None


def test_the_phones_answer_of_a_slow_server_is_left_alone(window, slow, folder):
    """The server timed out while the route stayed: the view shows what
    the phone holds, with the local songs in it already."""
    from phosh_toolkit.http import NETWORK, HttpError
    add_folder(window, folder)
    open_views(window, "artists")       # starts the reading of the lists
    run_until(lambda: slow.calls == 1)

    def timeout(*args):
        raise HttpError(NETWORK, "Timed out")
    window.connection.api.albums = window.connection.api.search = timeout
    albums, search = window.main.views["albums"], window.main.views["search"]
    albums.load()
    window.show_search("nothing")
    run_until(lambda: "Zero" in names(albums), 30)
    run_until(lambda: search.get_visible_child_name() == "results", 30)
    del window.connection.api.albums, window.connection.api.search
    slow.gate.set()
    run_until(lambda: "Zed" in names(window.main.views["artists"]))
    assert names(albums).count("Zero") == 1
    assert [s["title"] for s in search._found["song"]] == ["Nothing"]
