import atexit
import logging
import os
import shutil
import tempfile
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from nauta import (APP_ID, NAME, NIGHTLY, REPO, REPO_URL, SUPPORT_URL,  # noqa: E402
                   VERSION, VERSION_LABEL, offline_sync)

log = logging.getLogger("nauta")

# The metainfo in the source tree, for the release notes when Nauta runs
# without being installed.
SOURCE_METAINFO = (Path(__file__).resolve().parent.parent / "data"
                   / "de.nexumia.Nauta.metainfo.xml")


def demo_folder():
    """A new folder for the demo's data, removed when the app quits."""
    folder = tempfile.mkdtemp(prefix="nauta-demo-")
    atexit.register(shutil.rmtree, folder, ignore_errors=True)
    return Path(folder)


def demo_connection():
    """NAUTA_DEMO=<dir>: signed in to the recorded demo library served by
    nauta.demo, with nothing stored on disk or in the keyring (store
    screenshots, docs/release-channels.md)."""
    os.environ["NAUTA_KEYRING"] = "memory"
    from nauta import connection, keyring, settings
    from nauta.demo import PASSWORD, DemoServer
    server = DemoServer(os.environ["NAUTA_DEMO"]).start()
    store = settings.Store(demo_folder() / "account.json")
    account = store.load()
    account.remote_url = server.url
    account.user_name = server.library["user"]
    account.server_type = server.library["server"]["type"]
    account.server_version = server.library["server"]["serverVersion"]
    # Whatever network the screenshot host has, downloads may run.
    account.download_on = "any"
    # A music folder of its own instead of ~/Music (docs/local-music.md).
    account.music_default_on = False
    try:
        from nauta.demo_local import make_folder
        music = make_folder(demo_folder() / "Music",
                            Path(os.environ["NAUTA_DEMO"]) / "local.json")
        account.music_folders = [str(music)]
    except Exception:
        log.exception("demo: no music folder")
    store.save(account)
    keyring.store(keyring.PASSWORD, PASSWORD)
    conn = connection.Connection(store, watch=False)
    conn.demo_server = server
    conn.offline_root = demo_folder() / "offline"
    return conn


def demo_downloads():
    """NAUTA_DEMO: the download server is nauta.demo's MeTube stand-in,
    and YouTube Music's search its stand-in too."""
    from nauta import downloads, settings
    from nauta.demo import DemoMeTube, DemoYouTubeMusic
    server = DemoMeTube(os.environ["NAUTA_DEMO"]).start()
    youtube_music = DemoYouTubeMusic(os.environ["NAUTA_DEMO"]).start()
    store = settings.DownloadStore(
        demo_folder() / "downloads.json")
    account = store.load()
    account.remote_url = server.url
    store.save(account)
    dl = downloads.Downloads(store, watch=False)
    dl.youtube_music.base_url = youtube_music.url
    dl.demo_server = server
    dl.demo_youtube_music = youtube_music
    return dl


def demo_musicbrainz():
    """NAUTA_DEMO: MusicBrainz is nauta.demo_musicbrainz's stand-in with
    the invented discography of the demo artist."""
    from nauta.demo_musicbrainz import DemoMusicBrainz
    from nauta.musicbrainz import MusicBrainz
    server = DemoMusicBrainz(os.environ["NAUTA_DEMO"]).start()
    mb = MusicBrainz(base_url=server.base_url, cover_url=server.url, interval=0)
    mb.demo_server = server
    return mb


def demo_link(connection):
    """NAUTA_DEMO: the sync service runs in the app with made-up devices
    (nauta.demo_sync); this device is "Robin's Phone"."""
    from nauta import settings
    from nauta.demo_sync import DemoSync
    from nauta.sync.link import Link
    sync = DemoSync(connection.demo_server.url, connection.account.user_name)
    store = settings.SyncStore(
        demo_folder() / "sync.json")
    account = store.load()
    account.remote_url = sync.url
    account.device_name = "Robin's Phone"
    store.save(account)
    link = Link(connection, store, watch=False)
    link.demo_sync = sync
    return link


def _when(ready, then, tries=50):
    """then() once ready() is true, looking every 0.2 s (screenshot
    actions come one right after the other)."""
    def look():
        nonlocal tries
        if ready():
            then()
            return GLib.SOURCE_REMOVE
        tries -= 1
        return GLib.SOURCE_CONTINUE if tries > 0 else GLib.SOURCE_REMOVE
    GLib.timeout_add(200, look)


class Application(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID,
                         flags=Gio.ApplicationFlags.HANDLES_OPEN)
        self.connection = None
        self.downloads = None
        self.musicbrainz = None
        self.link = None
        self.whats_new = None
        for name, callback in (("about", self._on_about),
                               ("find-music", self._on_find_music),
                               ("preferences", self._on_preferences),
                               ("search", self._on_search),
                               ("refresh", self._on_refresh),
                               ("play-pause", self._on_play_pause),
                               ("now-playing", self._on_now_playing),
                               ("show-liked", self._on_show_liked),
                               ("smart-downloads", self._on_smart_downloads),
                               ("show-lyrics", self._on_show_lyrics),
                               ("devices", self._on_devices),
                               ("listen-together", self._on_listen_together),
                               ("quit", self._on_quit)):
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", callback)
            self.add_action(action)
        # App actions with parameters, so screenshots can open states over
        # D-Bus (release.toml): show-view(n) for Albums (0), Artists (1),
        # Playlists (2) and Search (3); show-album, play-album, download-album and
        # go-offline-with take an album id,
        # show-artist an artist id; search-for searches the library and
        # find-music-for new music for a query; show-offline-settings
        # opens Preferences → Offline, with "list" the list of downloaded
        # music.
        for name, kind, callback in (("show-view", "i", self._on_show_view),
                                     ("search-for", "s", self._on_search_for),
                                     ("find-music-for", "s", self._on_find_music_for),
                                     ("show-album", "s", self._on_show_album),
                                     ("show-artist", "s", self._on_show_artist),
                                     ("download-album", "s", self._on_download_album),
                                     ("show-offline-settings", "s",
                                      self._on_show_offline_settings),
                                     ("play-album", "s", self._on_play_album),
                                     ("play-on", "s", self._on_play_on),
                                     ("go-offline-with", "s", self._on_go_offline_with)):
            action = Gio.SimpleAction.new(name, GLib.VariantType(kind))
            action.connect("activate", callback)
            self.add_action(action)
        self.set_accels_for_action("app.quit", ["<Control>q"])
        self.set_accels_for_action("app.preferences", ["<Control>comma"])
        self.set_accels_for_action("app.search", ["<Control>f"])
        self.set_accels_for_action("app.find-music", ["<Control>d"])
        self.set_accels_for_action("app.refresh", ["F5", "<Control>r"])
        for n in range(4):
            self.set_accels_for_action(f"app.show-view({n})", [f"<Control>{n + 1}"])

    def do_startup(self):
        Adw.Application.do_startup(self)
        css = Gtk.CssProvider()
        css.load_from_path(str(Path(__file__).with_name("style.css")))
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        # Running from the source tree: the app icon is not installed.
        icons = Path(__file__).resolve().parent.parent / "data" / "icons"
        if icons.is_dir():
            Gtk.IconTheme.get_for_display(Gdk.Display.get_default()) \
                .add_search_path(str(icons))
        if os.environ.get("NAUTA_DEMO"):
            self.connection = demo_connection()
            self.downloads = demo_downloads()
            self.musicbrainz = demo_musicbrainz()
            self.link = demo_link(self.connection)
        else:
            from nauta.connection import Connection
            from nauta.downloads import Downloads
            self.connection = Connection()
            self.downloads = Downloads(after=self.connection)
        # Offline Mode (docs/offline.md): a checkmark in the main menu.
        action = Gio.SimpleAction.new_stateful(
            "offline-mode", None,
            GLib.Variant.new_boolean(self.connection.account.offline_mode))
        action.connect("change-state", self._on_offline_mode)
        self.add_action(action)
        from phosh_toolkit import feedback, style, whats_new
        style.apply(self.connection.account.style)
        # Report a Problem: no `client`, the connection's own one carries
        # the music server's certificate and proxy login, which must never
        # go to api.github.com.
        from nauta.keyring import KEYRING
        feedback.install(self, repo=REPO, app_name=NAME,
                         version=VERSION_LABEL, keyring=KEYRING)
        # What's New (docs/release-channels.md#whats-new-in-the-app).
        self.whats_new = whats_new.install(self, source=SOURCE_METAINFO)

    def do_activate(self):
        window = self._present_window()
        # The demo stores nothing, and its screenshots show no toast.
        if not os.environ.get("NAUTA_DEMO"):
            self.whats_new.announce(window.toasts.add_toast)

    def _present_window(self):
        from nauta.window import Window
        # A window hidden while music plays is not "active" any more.
        window = self.props.active_window or next(iter(self.get_windows()), None)
        if window is None:
            window = Window(self, self.connection, self.downloads, self.musicbrainz,
                            self.link)
            if os.environ.get("NAUTA_DEMO"):
                window.maximize()
            if NIGHTLY:
                # libadwaita's striped header bar for development builds.
                window.add_css_class("devel")
        window.present()
        return window

    def do_open(self, files, *_):
        """A join link (docs/connect.md#the-join-link), also as the start
        of the app. What's New waits for the next start without a link: its
        toast would delay the link's own or run out behind its dialog."""
        window = self._present_window()
        window.join_links.open(files[0].get_uri())

    def _on_offline_mode(self, action, value):
        # A window hidden while music plays is not "active".
        window = self._window() or next(iter(self.get_windows()), None)
        if window is not None:
            window.set_offline_mode(value.get_boolean())

    def _window(self):
        return self.props.active_window

    def _on_refresh(self, *_):
        if self._window():
            self._window().refresh()

    def _on_show_view(self, action, index):
        if self._window():
            self._window().show_view(index.unpack())

    def _on_show_album(self, action, album_id):
        if self._window() and self._window().main is not None:
            self._window().show_album({"id": album_id.unpack()})

    def _on_show_artist(self, action, artist_id):
        if self._window() and self._window().main is not None:
            self._window().show_artist({"id": artist_id.unpack()})

    def _on_show_liked(self, *_):
        if self._window() and self._window().main is not None:
            self._window().show_liked()

    def _on_smart_downloads(self, *_):
        """Switch smart downloads on and show them (screenshots)."""
        window = self._window()
        if window is None or window.main is None or window.offline is None:
            return
        window.connection.account.smart_downloads = True
        window.connection.save()
        window.offline.smart.refresh(full=True)
        window.show_smart()

    def _on_devices(self, *_):
        if self._window():
            self._window().show_devices()

    def _on_play_on(self, action, name):
        """Hand playback to the device of that name (screenshots), once
        the link is up and a song is loaded."""
        window, wanted = self._window(), name.unpack()

        def device():
            return next((d for d in window.link.others()
                         if d.get("name") == wanted), None)
        if window is not None:
            _when(lambda: device() is not None and window.player.song is not None,
                  lambda: window.link.transfer(device()["id"],
                                               window.follower.own_state()))

    def _on_listen_together(self, *_):
        """Start a listening session with the queue (screenshots)."""
        window = self._window()
        if window is not None:
            _when(lambda: window.link.signed_in and window.player.song is not None
                  and window.link.group is None,
                  lambda: window.link.start(window.follower.own_state()))

    def _on_show_lyrics(self, *_):
        if self._window():
            self._window().show_lyrics()

    def _on_play_album(self, action, album_id):
        window = self._window()
        if window is None or window.main is None:
            return

        def done(album, error):
            if error is None and album.get("song"):
                window.player.play(album["song"])
                window.show_now_playing()
        self.connection.call(self.connection.api.album, done, album_id.unpack())

    def _on_download_album(self, action, album_id):
        """Keep an album on the phone (screenshots of downloaded music)."""
        window = self._window()
        if window is None or window.offline is None:
            return

        def done(album, error):
            if error is None and window.offline is not None:
                window.offline.download("album", album["id"], offline_sync.album(album))
        self.connection.call(self.connection.api.album, done, album_id.unpack())

    def _on_go_offline_with(self, action, album_id):
        """Keep an album on the phone, then turn Offline Mode on
        (screenshots of the offline state)."""
        window = self._window()
        if window is None or window.offline is None:
            return
        self._on_download_album(action, album_id)
        manager, wanted = window.offline, album_id.unpack()

        def finished(*_):
            if manager.status("album", wanted)[0] == "done":
                manager.disconnect(handler)
                window.set_offline_mode(True)
        handler = manager.connect("changed", finished)
        finished()

    def _on_quit(self, *_):
        window = next(iter(self.get_windows()), None)
        if window is not None and hasattr(window, "quit_app"):
            window.quit_app()
        else:
            self.quit()

    def _on_play_pause(self, *_):
        if self._window():
            self._window().player.toggle()

    def _on_now_playing(self, *_):
        if self._window():
            self._window().show_now_playing()

    def _on_find_music(self, *_):
        if self._window():
            self._window().show_find_music()

    def _on_find_music_for(self, action, query):
        if self._window():
            self._window().show_find_music(query.unpack())

    def _on_search_for(self, action, query):
        if self._window():
            self._window().show_search(query.unpack())

    def _on_search(self, *_):
        if self._window():
            self._window().show_search()

    def _on_preferences(self, *_):
        window = self._window()
        if window and window.connection.usable:
            from nauta.preferences import PreferencesDialog
            PreferencesDialog(window).present(window)

    def _on_show_offline_settings(self, action, where):
        window = self._window()
        if window and window.connection.signed_in:
            from nauta.preferences import PreferencesDialog
            dialog = PreferencesDialog(window)
            dialog.show_offline(where.unpack() == "list")
            dialog.present(window)

    def _on_about(self, *_):
        from phosh_toolkit import feedback, release_notes
        dialog = Adw.AboutDialog(
            application_name=NAME,
            application_icon=APP_ID,
            version=VERSION_LABEL,
            developer_name="suitably",
            website=REPO_URL,
            issue_url=feedback.issue_url(REPO, VERSION),
            license_type=Gtk.License.AGPL_3_0,
            comments="Listen to your Navidrome library on a Phosh phone. Not "
                     "affiliated with the Navidrome project.",
        )
        release_notes.add_to(dialog, APP_ID, SOURCE_METAINFO)
        dialog.add_link("Support Development", SUPPORT_URL)
        # Data sources of the discography (docs/discography.md#licences).
        dialog.add_acknowledgement_section("Discography", [
            "MusicBrainz https://musicbrainz.org",
            "Cover Art Archive https://coverartarchive.org"])
        dialog.present(self._window())


def main(argv):
    # NAUTA_DEBUG=1 logs routes, requests and playback.
    logging.basicConfig(format="nauta: %(name)s: %(message)s")
    if os.environ.get("NAUTA_DEBUG"):
        logging.getLogger("nauta").setLevel(logging.DEBUG)
        logging.getLogger("phosh_toolkit").setLevel(logging.DEBUG)
    return Application().run(argv)
