"""Preferences → Offline and the list of downloaded music through the
real widgets against the demo server (docs/offline.md). Needs a display."""
import os

import pytest

from conftest import run_until

if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
    pytest.skip("needs a display", allow_module_level=True)

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk  # noqa: E402

from nauta import offline, offline_sync, text  # noqa: E402
from nauta.demo import AUDIO_BYTES  # noqa: E402
from nauta.offline_list import DownloadedPage  # noqa: E402
from nauta.preferences import PreferencesDialog  # noqa: E402
from test_library_ui import ALBUM, open_album, window  # noqa: E402,F401
from test_offline_ui import children  # noqa: E402

pytestmark = pytest.mark.usefixtures("quiet")


@pytest.fixture(autouse=True)
def unmetered(monkeypatch):
    monkeypatch.setattr(offline.download_network, "metered", lambda monitor=None: False)


@pytest.fixture
def prefs(window):
    dialog = PreferencesDialog(window)
    dialog.toasts_seen = []
    real = dialog.add_toast
    dialog.add_toast = lambda toast: (dialog.toasts_seen.append(toast), real(toast))
    yield dialog
    dialog.force_close()


def download_album(window):
    page = open_album(window)
    page.download.emit("clicked")
    run_until(lambda: window.offline.status("album", ALBUM)[0] == offline.FINISHED, 30)
    return page


def labels(widget):
    return [w.get_label() for w in children(widget) if isinstance(w, Gtk.Label)]


def test_the_network_switches_set_the_policy(window, prefs):
    page = prefs.offline_page
    account = window.connection.account
    assert account.download_on == "wifi" and not page.mobile_row.get_active()

    page.mobile_row.set_active(True)
    assert account.download_on == "any" and window.offline.downloader.allowed
    page.home_row.set_active(True)          # the stricter choice wins
    assert account.download_on == "home" and not page.mobile_row.get_sensitive()
    page.home_row.set_active(False)
    assert account.download_on == "any" and page.mobile_row.get_sensitive()
    page.mobile_row.set_active(False)
    assert account.download_on == "wifi"
    # Saved: the next start has it.
    assert window.connection.store.load().download_on == "wifi"


def test_mobile_data_off_waits_for_wifi_on_a_metered_network(window, prefs, monkeypatch):
    monkeypatch.setattr(offline.download_network, "metered", lambda monitor=None: True)
    window.offline.update_network()
    assert not window.offline.downloader.allowed
    prefs.offline_page.mobile_row.set_active(True)
    assert window.offline.downloader.allowed


def test_the_quality_and_the_limit_are_saved(window, prefs):
    page = prefs.offline_page
    account = window.connection.account
    assert page.quality_row.get_selected() == 0
    page.quality_row.set_selected(2)
    assert account.download_quality == "opus-160"
    assert "72 MB" in page.quality_row.get_subtitle()
    assert window.connection.store.load().download_quality == "opus-160"
    assert window.offline.quality.bitrate == 160

    page.limit_row.set_selected(3)          # 4 GB
    assert account.download_limit == 4
    assert window.offline.downloader.limit == 4_000_000_000
    page.limit_row.set_selected(0)
    assert window.offline.downloader.limit is None


def test_a_new_quality_offers_download_again_with_undo(window, prefs):
    download_album(window)
    old = {i: window.offline.path(i) for i in window.offline.store.songs}
    prefs.offline_page.quality_row.set_selected(3)
    offer = prefs.toasts_seen[-1]
    assert offer.get_button_label() == "Download Again"
    assert "6 songs" in offer.get_title()

    offer.emit("button-clicked")
    undo = prefs.toasts_seen[-1]
    assert undo.get_title() == "Downloading again" and undo.get_button_label() == "Undo"
    run_until(lambda: window.offline.status("album", ALBUM)[0] == offline.FINISHED
              and all(window.offline.path(i).suffix == ".opus" for i in old), 30)
    undo.emit("button-clicked")
    assert all(window.offline.path(i) == path for i, path in old.items())


def test_the_storage_rows_show_sizes_and_open_the_list(window, prefs):
    download_album(window)
    rows = prefs.offline_page.storage_rows
    run_until(lambda: rows["downloads"].get_subtitle().endswith("MB"), 10)
    assert rows["downloads"].get_subtitle().endswith("MB")
    assert rows["free"].get_subtitle() and rows["cache"].get_subtitle()
    pushed = []
    prefs.push_subpage = pushed.append
    rows["downloads"].emit("activated")
    assert len(pushed) == 1 and isinstance(pushed[0], DownloadedPage)


def test_the_list_shows_the_size_and_removes_with_undo(window, prefs):
    download_album(window)
    page = DownloadedPage(prefs, window)
    texts = labels(page)
    assert "Downloaded" in texts and "Low Tide" in texts
    assert any(t.startswith("Album · 6 songs · ") and "MB" in t for t in texts)

    remove = next(w for w in children(page) if isinstance(w, Gtk.Button)
                  and w.get_tooltip_text() == "Remove from This Phone")
    remove.emit("clicked")
    assert window.offline.status("album", ALBUM)[0] == offline.NONE
    toast = prefs.toasts_seen[-1]
    assert toast.get_button_label() == "Undo"
    toast.emit("button-clicked")
    assert window.offline.status("album", ALBUM)[0] == offline.FINISHED


def test_the_list_total_counts_a_song_two_collections_hold(window, prefs, demo):
    download_album(window)
    manager = window.offline
    shared = window.connection.api.album(ALBUM)["song"][0]["id"]
    demo.playlists[0]["entries"] = [shared]
    manager.download("playlist", demo.playlists[0]["id"], offline_sync.playlist(
        window.connection.api.playlist(demo.playlists[0]["id"])))
    page = DownloadedPage(prefs, window)
    # Neither row counts the shared song; the total does.
    assert f"{text.size(6 * AUDIO_BYTES)} on this phone" in labels(page)


def test_the_list_sorts_by_size_and_name(window, prefs):
    download_album(window)
    window.offline.download("playlist", "pl-evening", offline_sync_playlist(window))
    run_until(lambda: window.offline.status("playlist", "pl-evening")[0] == offline.FINISHED, 30)
    page = DownloadedPage(prefs, window)

    names = {"Low Tide", "Quiet Evening"}

    def order():
        return [t for t in labels(page) if t in names]
    assert order() == ["Quiet Evening", "Low Tide"]     # nine songs weigh more than six
    page.sort_button.emit("clicked")
    assert order() == ["Low Tide", "Quiet Evening"]


def offline_sync_playlist(window):
    from nauta import offline_sync
    return offline_sync.playlist(window.connection.api.playlist("pl-evening"))


def test_an_empty_list_says_so(window, prefs):
    page = DownloadedPage(prefs, window)
    assert page.stack.get_visible_child_name() == "empty"


def test_in_progress_rows_have_pause_and_retry(window, prefs):
    window.offline.downloader.set_allowed(False)
    page = open_album(window)
    page.download.emit("clicked")
    window.offline.update_network = lambda: None
    list_page = DownloadedPage(prefs, window)
    texts = labels(list_page)
    assert "In Progress" in texts and "Waiting for Wi-Fi, 0 of 6 songs" in texts
    tips = [w.get_tooltip_text() for w in children(list_page) if isinstance(w, Gtk.Button)]
    assert "Pause" in tips and "Remove from This Phone" in tips
    next(w for w in children(list_page) if isinstance(w, Gtk.Button)
         and w.get_tooltip_text() == "Pause").emit("clicked")
    assert window.offline.status("album", ALBUM)[0] == offline.PAUSE
    list_page.refresh()
    tips = [w.get_tooltip_text() for w in children(list_page) if isinstance(w, Gtk.Button)]
    assert "Resume" in tips and "Pause" not in tips


def test_remove_all_downloads_acts_at_once_with_undo(window, prefs):
    page = prefs.offline_page
    assert not page.remove_button.get_sensitive()
    download_album(window)
    run_until(page.remove_button.get_sensitive, 5)
    page.remove_button.emit("clicked")
    assert window.offline.status("album", ALBUM)[0] == offline.NONE
    toast = prefs.toasts_seen[-1]
    assert toast.get_title() == "Removed all downloads"
    toast.emit("button-clicked")
    assert window.offline.status("album", ALBUM)[0] == offline.FINISHED


def test_an_album_that_does_not_fit_says_how_much_is_missing(window):
    window.offline.downloader.limit = 2 * AUDIO_BYTES
    page = open_album(window)
    notes = [w for w in children(page) if isinstance(w, Gtk.Label)
             and w.has_css_class("warning")]
    assert notes and not notes[0].get_visible()
    page.download.emit("clicked")
    # Both read the engine's live state on the same "changed": a song
    # that fails between the two updates shows on the button one later.
    run_until(lambda: notes[0].get_visible() and page.download.get_tooltip_text()
              .startswith("Waiting for space, "), 30)
    assert notes[0].get_label().startswith("Waiting for space, ")
    assert "missing" in notes[0].get_label()


def test_the_download_folder_is_chosen_and_the_old_songs_can_move(window, prefs, tmp_path):
    download_album(window)
    page = prefs.offline_page
    account = window.connection.account
    card = tmp_path / "card"
    card.mkdir()
    assert page.folder.row.get_subtitle() == "In the App"
    page.folder.row.choose(str(card))
    assert account.download_folder == str(card)
    assert window.connection.store.load().download_folder == str(card)
    assert window.offline.downloader.root == card
    toast = prefs.toasts_seen[-1]
    assert toast.get_title() == "6 songs stay in the old place"
    assert toast.get_button_label() == "Move Downloads"
    toast.emit("button-clicked")
    run_until(lambda: not window.offline.movable(), 30)
    assert len(list(card.rglob("*.flac"))) == 6


def test_a_missing_download_folder_shows_a_banner_until_it_is_back(window, tmp_path):
    card = tmp_path / "card"
    card.mkdir()
    window.connection.account.download_folder = str(card)
    window.offline.apply_folder()
    banner = window.main.folder_banner
    assert not banner.get_revealed()
    card.rmdir()
    window.offline.check_folders()
    assert banner.get_revealed()
    assert banner.get_title() == "The download folder is not available · Downloads wait"
    card.mkdir()
    banner.emit("button-clicked")
    assert not banner.get_revealed()


def test_the_play_cache_size_is_saved_and_clear_cache_empties_it(window, prefs):
    page = prefs.offline_page
    account = window.connection.account
    assert account.play_cache_mb == 1000 and page.cache.size_row.get_selected() == 3
    cache = window.offline.cache
    sink = cache.sink("/rest/stream?id=s1", 200, {"Content-Length": "5"})
    sink.write(b"12345")
    sink.finish()
    assert window.offline.storage()["plays"] == 5
    page.cache.size_row.set_selected(0)
    assert account.play_cache_mb == 0 and not cache.has("s1")
    assert window.connection.store.load().play_cache_mb == 0
    page.cache.size_row.set_selected(4)
    assert account.play_cache_mb == 2000
    sink = cache.sink("/rest/stream?id=s2", 200, {"Content-Length": "5"})
    sink.write(b"12345")
    sink.finish()
    page.cache.clear_button.emit("clicked")
    assert not cache.has("s2")
    assert prefs.toasts_seen[-1].get_title() == "Play cache cleared"
    assert "plays" in page.storage_rows


def test_the_window_gives_the_proxy_the_cache_hook(window):
    sink = window._tee("/rest/stream?id=s9", 200, {"Content-Length": "3"})
    assert sink is not None
    sink.abort()
    assert window.proxy.tee == window._tee
