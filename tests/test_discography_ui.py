"""The discography on the artist page, the release page and Download
through the real widgets against the demo servers (docs/discography.md).
Needs a display."""
import os

import pytest

from conftest import run_until, visible

if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
    pytest.skip("needs a display", allow_module_level=True)

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from phosh_toolkit import router  # noqa: E402

from nauta import connection, downloads, keyring, settings  # noqa: E402
from nauta.demo import PASSWORD  # noqa: E402
from nauta.demo_musicbrainz import DemoMusicBrainz  # noqa: E402
from nauta.musicbrainz import SINGLE, MusicBrainz  # noqa: E402

pytestmark = pytest.mark.usefixtures("quiet")

ARTIST = {"id": "ar-0cc9bd8a19dfe4c22d8f", "name": "Harbour Lights"}
DEMO = os.path.join(os.path.dirname(__file__), "data", "demo")


@pytest.fixture
def mb_server():
    server = DemoMusicBrainz(DEMO).start()
    yield server
    server.stop()


def make_window(app, demo, mb_server, monkeypatch, dl=None):
    from nauta.window import Window
    monkeypatch.setattr(router.network, "current_ssids", lambda: None)
    store = settings.Store()
    account = store.load()
    account.remote_url, account.user_name = demo.url, "robin"
    store.save(account)
    keyring.store(keyring.PASSWORD, PASSWORD)
    mb = MusicBrainz(base_url=mb_server.base_url, cover_url=mb_server.url, interval=0)
    win = Window(app, connection.Connection(store, watch=False),
                 dl or downloads.Downloads(watch=False), mb)
    win.toasts_seen = []
    monkeypatch.setattr(win, "toast", win.toasts_seen.append)
    win.present()
    return win


def open_discography(window):
    window.show_artist(ARTIST)
    page = visible(window)
    run_until(lambda: page.stack.get_visible_child_name() == "content")
    section = page.discography
    run_until(lambda: section.releases is not None)
    return page, section


def cards(flow):
    child = flow.get_first_child()
    while child is not None:
        yield child.get_child()
        child = child.get_next_sibling()


def test_discography_tabs_and_a_single_from_the_library(app, demo, mb_server, monkeypatch):
    from nauta.pages import AlbumPage
    from nauta.release import ReleasePage
    window = make_window(app, demo, mb_server, monkeypatch)
    try:
        page, section = open_discography(window)
        assert section.heading.get_label() == "Discography"
        flow = section.body.get_last_child()
        albums = list(cards(flow))
        assert [c.album["name"] for c in albums] == [
            "Low Tide", "Saltwater Letters", "Salt and Static", "Lanterns"]
        assert albums[0].subtitle.get_label() == "2025 • Album • In Library"
        assert albums[1].subtitle.get_label() == "2024 • Album"
        # An album of the library opens the library's album page.
        flow.emit("child-activated", flow.get_child_at_index(0))
        assert isinstance(visible(window), AlbumPage)
        window.nav.pop()

        section.tab_buttons[SINGLE].set_active(True)
        flow = section.body.get_last_child()
        singles = list(cards(flow))
        assert [c.album["name"] for c in singles] == [
            "Glass Harbour (Acoustic)", "Beacon", "Harbour Nights"]
        assert singles[1].subtitle.get_label() == "2025 • Single • In Library"
        flow.emit("child-activated", flow.get_child_at_index(1))
        release = visible(window)
        assert isinstance(release, ReleasePage)
        run_until(lambda: release.stack.get_visible_child_name() == "content")
        # "Beacon" is the Low Tide song (same recording); the night version
        # is not in the library and greyed out.
        rows = []
        row = release.list.get_first_child()
        while row is not None:
            rows.append(row)
            row = row.get_next_sibling()
        assert hasattr(rows[0], "play_index") and not hasattr(rows[1], "play_index")
        assert release.download_button is not None
        release.list.emit("row-activated", rows[0])
        run_until(lambda: window.player.song is not None)
        assert window.player.song["album"] == "Low Tide"
        assert window.player.song["title"] == "Beacon"
        # No MeTube server yet: Add to Library opens its setup.
        release.download_button.emit("clicked")
        from nauta.find import DownloadSetupPage
        assert isinstance(visible(window), DownloadSetupPage)
    finally:
        window.player.clear()
        window.destroy()


def test_download_a_missing_album_through_metube(app, demo, mb_server, metube,
                                                 youtube_music, monkeypatch):
    from nauta.release import ReleasePage
    monkeypatch.setattr(downloads, "POLL", 1)
    dl_store = settings.DownloadStore()
    dl_account = dl_store.load()
    dl_account.remote_url = metube.url
    dl_store.save(dl_account)
    dl = downloads.Downloads(dl_store, watch=False)
    dl.youtube_music.base_url = youtube_music.url
    window = make_window(app, demo, mb_server, monkeypatch, dl)
    try:
        page, section = open_discography(window)
        flow = section.body.get_last_child()
        flow.emit("child-activated", flow.get_child_at_index(1))   # Saltwater Letters
        release = visible(window)
        assert isinstance(release, ReleasePage)
        run_until(lambda: release.stack.get_visible_child_name() == "content")
        release.download_button.emit("clicked")
        run_until(lambda: any("Added to Library: “Saltwater Letters”" in t
                              for t in window.toasts_seen), 20)
        added = [b for m, p, b in metube.requests if p == "add"]
        assert [b["url"] for b in added] == [
            "https://music.youtube.com/playlist?list=OLAK5uy_demoHarbour01"]
        assert not release.download_button.get_sensitive()
    finally:
        window.destroy()


def test_without_musicbrainz_the_library_albums_stay(app, demo, mb_server, monkeypatch):
    window = make_window(app, demo, mb_server, monkeypatch)
    # Nothing listens on port 9: MusicBrainz unreachable, as offline.
    window.musicbrainz.base_url = "http://127.0.0.1:9/ws/2"
    try:
        window.show_artist(ARTIST)
        page = visible(window)
        run_until(lambda: page.stack.get_visible_child_name() == "content")
        section = page.discography
        run_until(lambda: section._waiting == 0)
        assert section.releases is None
        assert section.heading.get_label() == "Albums"
        albums = list(cards(section.body.get_last_child()))
        assert [c.subtitle.get_label() for c in albums] == ["2025", "2024", "2023"]
    finally:
        window.destroy()


def test_offline_mode_sends_nothing_from_the_release_page(app, demo, mb_server, metube,
                                                          youtube_music, monkeypatch):
    from nauta.release import ReleasePage
    dl_store = settings.DownloadStore()
    dl_account = dl_store.load()
    dl_account.remote_url = metube.url
    dl_store.save(dl_account)
    dl = downloads.Downloads(dl_store, watch=False)
    asked = []
    monkeypatch.setattr(dl.youtube_music, "search", lambda *a: asked.append(a))
    window = make_window(app, demo, mb_server, monkeypatch, dl)
    try:
        page, section = open_discography(window)
        flow = section.body.get_last_child()
        flow.emit("child-activated", flow.get_child_at_index(1))   # Saltwater Letters
        release = visible(window)
        assert isinstance(release, ReleasePage)
        run_until(lambda: release.stack.get_visible_child_name() == "content")
        window.set_offline_mode(True)
        assert window.musicbrainz.quiet
        mb_server.requests.clear()
        release.download_button.emit("clicked")
        run_until(lambda: any("Can't search YouTube Music" in t
                              for t in window.toasts_seen))
        assert asked == []
        assert release.download_button.get_sensitive()
        # Covers of releases: refused, not remembered as missing.
        got = []
        window.release_covers.load("mb:rg-beacon", 96, got.append)
        run_until(lambda: got)
        assert got == [None] and "rg-beacon-250" not in window.release_covers._missing
        assert mb_server.requests == []
    finally:
        window.destroy()
