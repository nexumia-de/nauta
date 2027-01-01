"""Closed pages and dialogs are freed (#180): each kind is opened over
the demo servers, closed as the user does, and then nothing may hold it.
What this does not show: the memory of a phone. Needs a display."""
import gc
import os
import time
from collections import Counter

import pytest

from conftest import DEMO, run_until, visible

if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
    pytest.skip("needs a display", allow_module_level=True)

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk  # noqa: E402
from phosh_toolkit import router  # noqa: E402

from nauta import (connection, downloads, find, keyring,  # noqa: E402
                   playlist_edit, settings)
from nauta.demo import PASSWORD  # noqa: E402
from nauta.demo_musicbrainz import DemoMusicBrainz  # noqa: E402
from nauta.musicbrainz import MusicBrainz  # noqa: E402

pytestmark = pytest.mark.usefixtures("quiet")

ALBUM = {"id": "al-195308cfb6d233b94d9b", "name": "Low Tide"}
ARTIST = {"id": "ar-0cc9bd8a19dfe4c22d8f", "name": "Harbour Lights"}
PLAYLIST = {"id": "pl-commute", "name": "Commute"}
TIMES = 3


@pytest.fixture
def window(app, demo, metube, youtube_music, monkeypatch):
    from nauta.window import Window
    monkeypatch.setattr(router.network, "current_ssids", lambda: None)
    store = settings.Store()
    account = store.load()
    account.remote_url, account.user_name = demo.url, "robin"
    store.save(account)
    keyring.store(keyring.PASSWORD, PASSWORD)
    dl = downloads.Downloads(watch=False)
    dl.account.remote_url = metube.url
    dl.youtube_music.base_url = youtube_music.url
    dl.reconnect()
    mb_server = DemoMusicBrainz(DEMO).start()
    win = Window(app, connection.Connection(store, watch=False), dl, MusicBrainz(
        base_url=mb_server.base_url, cover_url=mb_server.url, interval=0))
    win.present()
    run_until(lambda: win.favourites.loaded, 10)
    yield win
    win.player.clear()
    win.sleep_timer.cancel()
    win.destroy()
    mb_server.stop()


def shown(page, name="content"):
    run_until(lambda: page.stack.get_visible_child_name() == name)
    return page


def wait(seconds):
    end = time.monotonic() + seconds
    run_until(lambda: time.monotonic() > end)


def play(window):
    if window.player.song is None:
        album = window.connection.api.album(ALBUM["id"])
        window.player.play(album["song"])


def album(window):
    window.show_album(ALBUM)
    shown(visible(window))


def artist(window):
    window.show_artist(ARTIST)
    section = shown(visible(window)).discography
    run_until(lambda: section.releases is not None)


def discography(window):
    from nauta.discography_view import DiscographyPage
    artist(window)
    page = visible(window)
    section = page.discography
    window.nav.push(DiscographyPage(window, page.artist, section.library,
                                    section.releases, section.tab))


def release(window):
    from nauta.release import ReleasePage
    artist(window)
    page = visible(window)
    section = page.discography
    missing = next(r for r in section.releases if section.library.album(r) is None)
    window.nav.push(ReleasePage(window, page.artist, missing, section.library))
    shown(visible(window))


def playlist(window):
    window.show_playlist(PLAYLIST)
    shown(visible(window))


def liked(window):
    window.show_liked()
    shown(visible(window))


def smart(window):
    window.show_smart()
    shown(visible(window))


def lyrics(window):
    play(window)
    window.show_lyrics()
    shown(visible(window), "lyrics")


def now_playing(window):
    play(window)
    window.show_now_playing()


def selection(window):
    album(window)
    visible(window).song_actions.select(0)


def find_music(window):
    window.show_find_music("harbour")
    shown(visible(window), "results")


def collection(window):
    window.downloads.account.kind = "albums"
    find_music(window)
    page = visible(window)
    row = page.stack.get_child_by_name("results").get_child().get_child() \
        .get_child().get_row_at_index(0)
    row.emit("activated")
    shown(visible(window), "songs")


def requests(window):
    window.nav.push(find.DownloadsPage(window))


def metube_setup(window):
    window.nav.push(find.DownloadSetupPage(window))


PAGES = [album, artist, discography, release, playlist, liked, smart, lyrics,
         now_playing, selection, find_music, collection, requests, metube_setup]


def devices(window):
    from nauta.sync.devices import DevicesDialog
    return DevicesDialog(window)


def preferences(window):
    from nauta.preferences import PreferencesDialog
    return PreferencesDialog(window)


def downloaded_music(window):
    dialog = preferences(window)
    dialog.show_offline(downloaded=True)
    return dialog


def add_to_playlist(window):
    return playlist_edit.choose_playlist(window, [])


def new_playlist(window):
    return playlist_edit.new_playlist(window)


def delete_playlist(window):
    return playlist_edit.delete_playlist(window, PLAYLIST)


DIALOGS = [devices, preferences, downloaded_music, add_to_playlist, new_playlist,
           delete_playlist]


def tree(widget):
    """`widget` and all widgets in it."""
    found = [widget]
    for parent in found:        # grows
        child = parent.get_first_child()
        while child is not None:
            found.append(child)
            child = child.get_next_sibling()
    return found


def parts(widget):
    """Weak references to `widget` and those in it that hold Python data
    (a song row, a cover). To the widgets, not their Python objects: with
    PyGObject 3.56 those go while the widget is still there (#247)."""
    return [part.weak_ref() for part in tree(widget) if vars(part)]


def left(refs):
    """The types of what is still there after a while."""
    end = time.monotonic() + 15
    # Not a collection for every turn of the main loop: they are slow, and
    # what is left to do there takes over a hundred turns.
    while any(r() for r in refs) and time.monotonic() < end:
        wait(0.1)
        gc.collect()
    return Counter(type(r()).__name__ for r in refs if r() is not None)


@pytest.mark.parametrize("open_page", PAGES, ids=lambda f: f.__name__)
def test_a_closed_page_is_freed(window, open_page):
    refs = []
    for _ in range(TIMES):
        open_page(window)
        for page in window.nav.get_navigation_stack():
            if page is not window.main:
                refs += parts(page)
        del page
        window.nav.pop_to_page(window.main)
    assert len(refs) >= TIMES
    assert not left(refs)


@pytest.mark.parametrize("make", DIALOGS, ids=lambda f: f.__name__)
def test_a_closed_dialog_is_freed(window, make):
    refs = []
    for _ in range(TIMES):
        dialog = make(window)
        if dialog.get_parent() is None:
            dialog.present(window)
        # libadwaita 1.5 forgets a close() that comes while it opens.
        wait(0.4)
        refs += parts(dialog)
        dialog.close()
        run_until(lambda: dialog.get_parent() is None)
        del dialog
    assert not left(refs)


@pytest.mark.parametrize("open_page", [
    lambda w: w.show_album(ALBUM), lambda w: w.show_artist(ARTIST),
    lambda w: w.show_playlist(PLAYLIST), lambda w: w.show_liked(),
    lambda w: (play(w), w.show_lyrics()), lambda w: w.show_find_music("harbour"),
    lambda w: w.show_find_music("https://music.youtube.com/playlist?list=PLx")],
    ids=["album", "artist", "playlist", "liked", "lyrics", "find", "collection"])
def test_a_page_closed_before_its_answer_is_freed(window, open_page, capfd):
    """The answer finds the page without its content and leaves it so."""
    refs = []
    for _ in range(TIMES):
        open_page(window)
        page = visible(window)
        assert page is not window.main
        refs += parts(page)
        del page
        window.nav.pop_to_page(window.main)
    assert not left(refs)
    assert "Traceback" not in capfd.readouterr().err


def test_downloaded_music_left_while_preferences_stay_is_freed(window):
    """The toolkit does not follow a dialog's subpages; the page asks
    for it itself."""
    from nauta.offline_list import DownloadedPage
    dialog = downloaded_music(window)
    dialog.present(window)
    wait(0.4)
    page = next(w for w in pages(dialog) if isinstance(w, DownloadedPage))
    refs = parts(page)
    del page
    dialog.pop_subpage()
    assert not left(refs)
    dialog.close()


def test_preferences_closed_while_saving_still_save(window, demo):
    """The answer of the check saves the form's fields: the dialog keeps
    them until then."""
    dialog = preferences(window)
    dialog.present(window)
    wait(0.4)
    refs = parts(dialog)
    account = window.connection.account
    address = demo.url.replace("127.0.0.1", "localhost")
    dialog.form.remote.set_text(address)
    dialog.save.emit("clicked")
    assert dialog.waiting
    dialog.close()
    del dialog
    run_until(lambda: account.remote_url == address)
    assert not left(refs)


def test_preferences_closed_on_the_proxys_login_are_freed(window, monkeypatch):
    """The login page answers when it is taken away; a stand-in for it, as
    the web view is missing here."""
    from phosh_toolkit import http, proxy_login
    monkeypatch.setattr(proxy_login, "available", lambda: True)
    monkeypatch.setattr(proxy_login, "make_page", lambda *args, **kwargs:
                        Adw.NavigationPage(title="Login", child=Gtk.Label()))
    dialog = preferences(window)
    dialog.present(window)
    wait(0.4)
    refs = parts(dialog)
    account = window.connection.account
    address = account.remote_url

    def refuse(client):
        def probe(url, timeout):
            raise http.HttpError(http.PROXY_LOGIN, "login")
        return probe
    dialog.form.probe = refuse
    dialog.form.remote.set_text("http://localhost:9")
    dialog.save.emit("clicked")
    run_until(lambda: any(page.get_title() == "Login" for page in pages(dialog)))
    dialog.close()
    del dialog
    assert not left(refs)
    assert account.remote_url == address


def pages(widget):
    """The navigation pages in `widget`."""
    return [w for w in tree(widget) if isinstance(w, Adw.NavigationPage)]


def next_up_menu(window):
    """(Next Up, the open menu of its first song)."""
    now_playing(window)
    wait(0.4)
    queue = visible(window).queue
    menu = queue.actions.open(list(queue.list)[0].more,
                              window.player.upcoming[0], 0)
    wait(0.4)
    return queue, menu


def test_a_menu_may_remove_its_own_row(window):
    """The row goes before the menu does; a crash ends the test run."""
    queue, menu = next_up_menu(window)
    songs = len(window.player.upcoming)
    entry = next(w for w in tree(menu) if w.find_property("text") is not None
                 and w.get_property("text") == "Remove from Queue")
    refs = [list(queue.list)[0].weak_ref()]
    entry.emit("clicked")
    assert len(window.player.upcoming) == songs - 1
    del entry
    wait(0.4)
    assert menu.get_parent() is None
    assert not left(refs)


def test_a_row_may_go_while_its_menu_is_open(window):
    """The song ends: Next Up fills its rows anew."""
    queue, menu = next_up_menu(window)
    refs = [list(queue.list)[0].weak_ref()]
    queue.fill()
    assert not left(refs)
    assert menu.get_parent() is None


def test_rows_shown_before_are_freed(window):
    """A page that loads again and Next Up after every song build their
    rows anew."""
    album(window)
    page, refs = visible(window), []
    for _ in range(TIMES):
        refs += parts(page.list)
        page.reload()
        shown(page)
    now_playing(window)
    queue = visible(window).queue
    for _ in range(TIMES):
        refs += [ref for row in list(queue.list) for ref in parts(row)]
        queue.fill()
    assert len(refs) > 2 * TIMES
    assert not left(refs)


def test_sign_out_frees_the_pages_above_the_library(window):
    refs = []
    album(window)
    refs += parts(visible(window))
    window.connection.sign_out()
    window.show_setup()
    assert not left(refs)
