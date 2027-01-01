import logging

from gi.repository import Adw, GLib, Gtk
from phosh_toolkit import closing, proxy_login
from phosh_toolkit.proxy import MediaProxy

from nauta import NAME
from nauta import connection as connection_module
from nauta import downloads as downloads_module
from nauta import local_pages, upload_ui
from nauta.artist import ArtistPage
from nauta.favourites import Favourites
from nauta.discography_view import ReleaseCovers
from nauta.images import Covers
from nauta.main_page import MainPage
from nauta.musicbrainz import MusicBrainz
from nauta.layout_focus import LayoutFocus
from nauta.liked import LikedPage
from nauta.local_handover import (hand_over, hand_over_downloads, make_waiting,
                                  own_downloads)
from nauta.local_music import LocalMusic
from nauta.local_state import LocalState
from nauta.lyrics import LyricsPage
from nauta.nowplaying import NowPlayingPage
from nauta.offline import Offline, connection_root, without_server_root
from nauta.offline_store import PLAYLIST
from nauta.outbox import Outbox
from nauta.outbox_sender import Sender
from nauta.pages import AlbumPage, LoadingPage, PlaylistPage
from nauta.player import Player
from nauta.player_bar import PlayerBar
from nauta.reader import Reader
from nauta.resume import QueueMemory
from nauta.setup import SetupPage
from nauta.sleep import SleepTimer
from nauta.stored import Stored
from nauta.smart_page import SmartPage
from nauta.sync.attach import attach as attach_sync
from nauta.sync.join import JoinLinks
from nauta.sync.link import Link

log = logging.getLogger("nauta.window")

# In the account's directory: what waits for the server, see LocalState.
LOCAL_STATE = "local-only.json"

# Narrow layout (library switcher at the bottom) up to this width.
NARROW_SP = 700


class Window(Adw.ApplicationWindow):
    def __init__(self, app, connection, downloads=None, musicbrainz=None,
                 link=None):
        super().__init__(application=app, default_width=1000,
                         default_height=700, title=NAME)
        # Breakpoints need a minimum size (phosh-toolkit adaptive rules).
        self.set_size_request(360, 294)
        self.app_name = NAME
        self.app_icon = app.get_application_id()
        self.connection = connection
        # The download server for new music (docs/downloads.md).
        self.downloads = downloads or downloads_module.Downloads(
            watch=connection.watcher is not None, after=connection)
        self.covers = Covers(connection)
        # Artists' discographies (docs/discography.md).
        self.musicbrainz = musicbrainz or MusicBrainz()
        self.release_covers = ReleaseCovers(self.musicbrainz, self.covers)
        self.proxy = MediaProxy(connection.forward, tee=self._tee)
        # A song playing when the route changes (Wi-Fi gone) moves to the
        # new address (phosh-toolkit docs/shared-connection.md).
        self.proxy.follow(connection)
        self.player = Player(connection, self.proxy)
        self.player.connect("error", lambda p, message: self.toast(
            f"Can't play this song: {message}"))
        # Likes, the sleep timer and the queue kept across restarts
        # (docs/library.md, docs/playback.md).
        self.favourites = Favourites(connection)
        self.sleep_timer = SleepTimer(self.player)
        # Other devices and listening together (docs/connect.md).
        self.link = link or Link(connection, watch=connection.watcher is not None)
        self.follower = attach_sync(self, self.link)
        self.join_links = JoinLinks(self)
        # Music kept on the phone (docs/offline.md), once signed in.
        self.offline = None
        # nauta.local_music.LocalMusic: songs from folders on the phone.
        self.local = None
        # nauta.local_online.Online: the local songs in the server's pages.
        self.local_online = None
        # nauta.local_state.LocalState: likes, playlist entries and plays
        # of songs only on this phone.
        self.local_state = None
        # nauta.uploads.Uploads: songs only on this phone on their way to
        # the server (docs/uploads.md); None without a server.
        self.uploads = None
        # nauta.stored.Stored: the library as the phone holds it; pages
        # read it through `read` while offline.
        self.library = None
        self.reader = Reader(self)
        # nauta.outbox_sender.Sender: sends what was done while offline.
        self.sender = None
        self.queue_memory = None
        # Music goes on with the window closed and the screen off
        # (docs/playback.md): the app is held while something is loaded,
        # suspend is inhibited while it plays.
        self._held = False
        self._inhibiting = False
        self._inhibit = 0       # 0 when no session manager answers
        self.player.connect("state-changed", self._on_player_state)
        self.mpris = None
        try:
            from nauta.mpris import Mpris
            self.mpris = Mpris(self.player, self.covers, self.present,
                               self.quit_app)
        except GLib.Error as e:
            log.info("no media controls: %s", e.message)
        # While hidden: the notification that quits when swiped away.
        self.notice = None
        try:
            from nauta.background import BackgroundNotice
            self.notice = BackgroundNotice(lambda: self.present(),
                                           lambda: self.quit_app())
        except GLib.Error as e:
            log.info("no background notification: %s", e.message)
        self.connect("notify::visible", self._on_visible)
        self.connect("destroy", self._on_destroy)
        self.main = None
        self.nav = Adw.NavigationView()
        self.nav.connect("notify::visible-page", self._on_page)
        # The player bar stays below every page except Now Playing.
        self.bar = PlayerBar(self)
        toolbar = Adw.ToolbarView(content=self.nav)
        toolbar.add_bottom_bar(self.bar)
        self.toasts = Adw.ToastOverlay(child=toolbar)
        self.set_content(self.toasts)
        # Frees closed pages and dialogs (docs/closed-pages.md).
        self.closer = closing.Closer("nauta")
        self.closer.follow(self, self.nav)
        self._layout_focus = LayoutFocus(self.toasts)

        # Above it the four library views fit the header switcher
        # without cut labels, also with the Albums sort button (#70).
        breakpoint = Adw.Breakpoint.new(
            Adw.BreakpointCondition.parse(f"max-width: {NARROW_SP}sp"))
        breakpoint.connect("apply", lambda *_: self._set_wide(False))
        breakpoint.connect("unapply", lambda *_: self._set_wide(True))
        self.add_breakpoint(breakpoint)
        self._wide = True

        self.connect("notify::is-active", self._on_active)
        connection.connect("signed-out", self._on_signed_out)
        connection.connect("login-read", self._on_login_read)
        connection.connect("proxy-login", self._on_proxy_login)
        self.downloads.connect("proxy-login", self._on_downloads_proxy_login)
        self.downloads.connect("finished", lambda d, title: self.toast(
            f"Added to Library: “{title}”"))
        self.downloads.connect("failed", lambda d, title, message: self.toast(
            f"Can't add “{title}”: {message}"))
        self._not_saved = None      # the toast that says so
        for keeping in (connection, self.downloads, self.link):
            keeping.connect("not-saved", self._on_not_saved)
        self.connect("close-request", self._on_close)
        self._quiet_others()
        connection.connect("state-changed", self._on_route)
        self._on_route()
        if connection.signed_in:
            self._start_memory()
            self.show_library()
            connection.resolve()
            self.downloads.resolve()
        elif connection.serverless:
            self.show_library()
        else:
            self.show_setup()

    def _start_memory(self):
        """Set the queue of the last run (paused) and keep it from now on."""
        if self.queue_memory is None:
            self.queue_memory = QueueMemory(self.player)
            if self.player.song is None:
                self.queue_memory.restore()

    # --- pages ---------------------------------------------------------

    def show_setup(self):
        self._close_library()
        self.link.reconnect()
        self.closer.replace(self.nav, [SetupPage(self)])

    def show_add_server(self):
        """Used without a server: the setup page on top of the library
        (Preferences → Connect to a Server…)."""
        if self.nav.find_page("setup") is None:
            self.nav.push(SetupPage(self))
        else:       # Preferences were opened over it (Ctrl+,)
            self.nav.pop_to_tag("setup")

    def use_without_server(self):
        """The setup page's second choice: only the songs in the music
        folders (docs/local-music.md#without-a-server)."""
        self.connection.use_without_server()
        # Nothing here can end Offline Mode, and it would hide the music of
        # a server added later.
        self.set_offline_mode(False)
        self.show_library()

    def _close_library(self):
        """Signed out (also from the preferences), or a server is added to
        the use without one: the next account has its own downloads."""
        self._stop_offline()
        self._stop_sender()
        if self.main is not None:
            self.main.close()
        self.main = None

    def _tee(self, path, status, headers):
        """The play cache's hook; runs on the proxy's request thread."""
        offline = self.offline
        return offline.cache_sink(path, status, headers) if offline else None

    def _start_offline(self):
        if self.offline is None:
            self.offline = Offline(self.connection, self.favourites)
            self.offline.connect("problem", lambda o, message: self.toast(message))
            self.player.offline = self.offline
            self.local = LocalMusic(self.connection.account, self._own_files)
            self.offline.local = self.local
            self.local_state = LocalState(
                connection_root(self.connection) / LOCAL_STATE)
            if not self.connection.serverless \
                    and not hasattr(self.connection, "offline_root"):
                # A server was added to the use without one (not in the
                # demo, whose data is its own).
                self.local_state.adopt(without_server_root() / LOCAL_STATE)
            self.favourites.local = self.player.local_state = self.local_state
            state = self.local_state
            uploads = self.uploads = upload_ui.attach(self)
            self.local_online = local_pages.attach(
                self, self.local, pending=lambda: state.pending if uploads is None
                else state.pending | uploads.sent.ids,
                found=lambda found: GLib.idle_add(self._hand_over, state, found))
            self.library = Stored(
                self.offline.store, self.offline.extras,
                self.favourites.current, self.local)
            self.covers.stored = self.library
            self.offline.connect("changed", lambda o: self.library.invalidate())
            self.local.connect("changed", self._on_local_changed)
            self.local.connect("scanned", self._on_local_scanned)
            self.local.rescan()

    def _start_sender(self):
        if self.sender is None:
            self.sender = Sender(self.connection, Outbox(
                connection_root(self.connection) / "outbox.json"))
            self.sender.connect("problem", lambda s, message: self.toast(message))
            self.sender.connect("star-refused", lambda s, kind, item, liked, message:
                                self.toast(f"Can't save this: {message}"))
            self.sender.connect("playlists-changed", lambda s: self.playlists_changed())
            self.sender.connect("playlist-edited", lambda s, playlist_id: [
                page.edited() for page in self._playlist_pages(playlist_id)])
            self.sender.connect("playlist-saved", self._on_playlist_saved)
            self.favourites.attach(self.sender)
            self.player.sender = self.sender
        self.offline.sender = self.sender

    def _stop_sender(self):
        if self.sender is not None:
            self.favourites.detach()
            self.player.sender = None
            self.sender.close()
            self.sender = None

    def _own_files(self):
        """The paths of the songs Nauta downloaded into a folder: they
        are no local songs (docs/local-music.md)."""
        return frozenset(self.offline.store.own_files()
                         if self.offline is not None else ())

    def _hand_over(self, state, found):
        if state is self.local_state:
            hand_over(self, found)
            if self.uploads is not None:
                self.uploads.found(found)
        return GLib.SOURCE_REMOVE

    def _on_local_changed(self, local):
        """A scan found other songs: the phone's pages read them again,
        the server's pages show them too."""
        if self.library is not None:
            self.library.invalidate()
        if self.main is not None:
            self.main.phone_changed()
        if self.local_online is not None:
            local_pages.scanned(self)

    def _on_active(self, *_):
        """Back from another app (a file manager) with still no music and
        no server: look again for the songs the page asked for."""
        if self.is_active() and self.local is not None \
                and self.connection.serverless and not self.local.has_songs():
            self.local.rescan()

    def _on_local_scanned(self, local):
        if self.main is not None:
            self.main.phone_scanned()

    def _stop_offline(self):
        if self.uploads is not None:
            self.uploads.close()
            self.uploads = None
        if self.local is not None:
            self.local.close()
            self.local_online.close()
            self.local = self.local_online = self.local_state = None
            self.favourites.local = self.player.local_state = None
        if self.offline is not None:
            self.offline.close()
            self.offline = None
            self.library = self.covers.stored = None
            self.player.offline = None

    def show_library(self):
        self._close_library()
        self._quiet_others()
        self._start_memory()
        self._start_offline()
        self._start_sender()
        self.main = MainPage(self)
        self.main.set_wide(self._wide)
        self.closer.replace(self.nav, [self.main])
        # Looked up now: a sync may take songs out of the index before the
        # answer. Handed over after it (or without one, offline): it would
        # replace the likes handed over meanwhile.
        state, own = self.local_state, own_downloads(self)
        self.favourites.load(
            lambda found, error: hand_over_downloads(self, state, own))
        self.link.reconnect()
        make_waiting(self)

    def read(self, method, done, *args, only_downloaded=False):
        """Ask for library data from the server or the phone
        (nauta.reader)."""
        self.reader.read(method, done, *args, only_downloaded=only_downloaded)

    def _quiet_others(self):
        """MeTube and MusicBrainz are not asked in Offline Mode, nor
        without a server."""
        silent = self.connection.silent
        self.downloads.set_quiet(silent)
        self.musicbrainz.quiet = silent

    def set_offline_mode(self, on):
        """Offline Mode (docs/offline.md): no request at all, only
        downloads; kept across restarts."""
        account = self.connection.account
        if on == account.offline_mode:
            return
        account.offline_mode = on
        self.connection.keep()
        self.connection.set_quiet(on)
        self._quiet_others()
        self.link.reconnect()
        action = self.get_application().lookup_action("offline-mode")
        if action is not None:
            action.set_state(GLib.Variant.new_boolean(on))

    def refresh(self):
        """Refresh Library (main menu, F5): read the server, its lists
        for the local songs and the music folders again."""
        if self.main is None:
            return
        if self.local_online is not None:
            self.local_online.forget()
            self.local.rescan()
        self.main.refresh()
        page = self.nav.get_visible_page()
        if isinstance(page, LoadingPage):
            page.reload()

    def show_view(self, index):
        if self.main is not None:
            self.nav.pop_to_page(self.main)
            self.main.show_view(index)

    def show_album(self, album):
        self.nav.push(AlbumPage(self, album))

    def show_artist(self, artist):
        self.nav.push(ArtistPage(self, artist))

    def show_playlist(self, playlist):
        self.nav.push(PlaylistPage(self, playlist))

    def show_liked(self):
        self.nav.push(LikedPage(self))

    def show_smart(self):
        self.nav.push(SmartPage(self))

    def show_devices(self):
        from nauta.sync.devices import DevicesDialog
        if self.connection.signed_in:
            DevicesDialog(self).present(self)

    def show_sync_settings(self):
        from nauta.preferences import PreferencesDialog
        dialog = PreferencesDialog(self)
        dialog.set_visible_page(dialog.devices_page)
        dialog.present(self)

    def show_lyrics(self):
        if self.player.song is not None:
            self.nav.push(LyricsPage(self))

    def _playlist_pages(self, playlist_id):
        return [page for page in self.nav.get_navigation_stack()
                if isinstance(page, PlaylistPage)
                and page.playlist["id"] == playlist_id]

    def _on_playlist_saved(self, sender, playlist_id, ops):
        """The server took edits: what the pages and the phone hold gets
        them too, and is of an unknown time until it is read again."""
        for page in self._playlist_pages(playlist_id):
            page.edits_saved(ops)
        if self.offline is not None:
            self.offline.playlist_edited(playlist_id, ops)

    def playlists_changed(self):
        """Playlists were edited here or the outbox sent or dropped edits:
        open playlist pages show the server's new version and take its
        `changed` time as the base of later offline edits."""
        if self.main is not None:
            self.main.playlists_changed()
        for page in self.nav.get_navigation_stack():
            if isinstance(page, PlaylistPage):
                page.reload()
        if self.offline is not None:
            self.offline.sync((PLAYLIST,))

    def show_search(self, query=""):
        """The Search view of the main page, searching `query` if given."""
        if self.main is None:
            return
        self.nav.pop_to_page(self.main)
        self.main.show_search()
        if query:
            self.main.views["search"].search(query)

    def show_find_music(self, query=""):
        """Search for new music through MeTube, or set it up first."""
        if self.main is None:
            return
        from nauta.find import DownloadSetupPage, FindMusicPage
        visible = self.nav.get_visible_page()
        if isinstance(visible, FindMusicPage):
            if query:
                visible.search(query)
            visible.entry.grab_focus()
            return
        if self.downloads.configured:
            self.nav.push(FindMusicPage(self, query))
        else:
            self.nav.push(DownloadSetupPage(self, query))

    def show_now_playing(self):
        if self.player.song is not None and not self.now_playing_shown():
            self.nav.push(NowPlayingPage(self))

    def now_playing_shown(self):
        return isinstance(self.nav.get_visible_page(), NowPlayingPage)

    # --- events --------------------------------------------------------

    def toast(self, message, undo=None):
        """Show a toast; with `undo` it offers Undo, which calls undo()."""
        toast = Adw.Toast(title=GLib.markup_escape_text(message))
        if undo is not None:
            toast.set_button_label("Undo")
            toast.connect("button-clicked", lambda t: undo())
        self.toasts.add_toast(toast)
        return toast

    def _on_not_saved(self, _keeping, reason):
        """A change counts, but the next start won't know it
        (nauta.keeping). Said in the preferences when they are open: they
        cover the window's toasts. Only the last one shows: each would
        wait for the one before."""
        # Short: a toast is cut off at 360 px.
        toast = Adw.Toast(title=GLib.markup_escape_text(f"Not saved: {reason}"))
        if self._not_saved is not None:
            self._not_saved.dismiss()
        self._not_saved = toast
        over = [d for d in self.get_dialogs() if isinstance(d, Adw.PreferencesDialog)]
        # The last one is on top (Ctrl+, opens them a second time).
        (over[-1] if over else self.toasts).add_toast(toast)

    def _set_wide(self, wide):
        self._wide = wide
        self._layout_focus.hold()
        if self.main is not None:
            self.main.set_wide(wide)

    def _on_page(self, *_):
        self.bar.set_reveal_child(self.player.song is not None
                                  and self.main is not None
                                  and not self.now_playing_shown())

    def _on_proxy_login(self, connection, url):
        """The reverse proxy in front of the server wants its own login
        (again): show its page (docs/connection.md)."""
        if connection.signed_in:
            proxy_login.sign_in(self.nav, connection, connection.api.http,
                                connection.proxy_cookies,
                                connection_module.probe_through, url,
                                certificate_hosts_extra=connection.account.certificate_hosts,
                                on_basic=lambda: self.toast(
                                    "The proxy didn't accept its user name and "
                                    "password. Check Proxy Login in Preferences → "
                                    "Connection."))

    def _on_downloads_proxy_login(self, downloads, url):
        """The proxy in front of MeTube wants its login (again)."""
        if downloads.configured and self.main is not None:
            proxy_login.sign_in(self.nav, downloads, downloads.api.http,
                                downloads.proxy_cookies,
                                downloads_module.probe_through, url,
                                certificate_hosts_extra=downloads.account.certificate_hosts,
                                on_basic=lambda: self.toast(
                                    "MeTube's proxy didn't accept its user name "
                                    "and password. Check Proxy Login in "
                                    "Preferences → New Music."))

    def _on_route(self, *_):
        """Finding new music needs the network: off while offline. The
        phone's playlists that wait for the server are made there, and
        pages that missed the server's version after an edit read it."""
        app = self.get_application()
        for name in ("find-music", "find-music-for"):
            action = app.lookup_action(name) if app is not None else None
            if action is not None:
                action.set_enabled(self.connection.state != connection_module.OFFLINE)
        if self.connection.state not in (connection_module.CONNECTING,
                                         connection_module.OFFLINE):
            make_waiting(self)
            for page in self.nav.get_navigation_stack():
                if isinstance(page, PlaylistPage):
                    page.reconnected()

    def _on_login_read(self, connection):
        """The keyring has answered after the start, maybe only once its
        unlock prompt was (#244)."""
        if connection.signed_in:
            return
        # No password there. The queue is kept as it is for the next
        # sign-in: the keyring may only have stayed locked.
        if self.queue_memory is not None:
            self.queue_memory.close()
            self.queue_memory = None
        self.player.clear()
        self.sleep_timer.cancel()
        self.show_setup()

    def _on_signed_out(self, *_):
        self.player.clear()
        self.sleep_timer.cancel()
        self._stop_offline()
        secret = "API key" if self.connection.account.auth == connection_module.API_KEY \
            else "Password"
        self.toast(f"{secret} refused. Sign in again.")
        self.show_setup()

    def _on_close(self, *_):
        if self.player.media is not None and \
                self.connection.account.play_in_background:
            # Playing or paused: hide and keep the app; the media controls,
            # the notification and opening Nauta again bring the window
            # back. Swiping the notification away quits.
            if not self._held:
                self.get_application().hold()
                self._held = True
            self.set_visible(False)
            return True
        self._shut_down()
        return False

    def _on_visible(self, *_):
        if self.notice is None:
            return
        if self.get_visible():
            self.notice.withdraw()
        elif self._held:
            self.notice.show()

    def _on_player_state(self, player):
        app = self.get_application()
        if player.playing and not self._inhibiting and app is not None:
            self._inhibiting = True
            self._inhibit = app.inhibit(self, Gtk.ApplicationInhibitFlags.SUSPEND,
                                        "Playing music")
        elif not player.playing and self._inhibiting:
            self._release_inhibit()
        if player.media is None and player.remote is None and self._held \
                and not self.get_visible():
            # Hidden and nothing left to play: quit.
            self.quit_app()

    def _on_destroy(self, *_):
        self.join_links.close()
        self.link.close()
        self._stop_offline()
        self._stop_sender()
        self._close_controls()

    def _close_controls(self):
        if self.mpris is not None:
            self.mpris.close()
            self.mpris = None
        if self.notice is not None:
            self.notice.close()
            self.notice = None

    def quit_app(self):
        """Stop playing and quit (menu, media controls)."""
        self._shut_down()
        app = self.get_application()
        if self._held:
            self._held = False
            app.release()
        self.destroy()
        app.quit()

    def _release_inhibit(self):
        self._inhibiting = False
        if self._inhibit:
            self.get_application().uninhibit(self._inhibit)
            self._inhibit = 0

    def _shut_down(self):
        if self._inhibiting:
            self._release_inhibit()
        if self.queue_memory is not None:
            # Saved before the player is cleared, for the next start.
            self.queue_memory.close()
            self.queue_memory = None
        self.sleep_timer.close()
        self._stop_offline()
        self._stop_sender()
        self._close_controls()
        self.player.clear()
        self.proxy.stop()
