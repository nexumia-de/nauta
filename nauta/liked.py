"""Liked Songs: the songs, albums and artists the user liked (starred),
from getStarred2 (docs/library.md)."""
from gi.repository import Adw, Gtk
from phosh_toolkit.router import CONNECTING, OFFLINE

from nauta import actions, offline_button, text, widgets
from nauta.offline_store import LIKED, LIKED_ID
from nauta.pages import LoadingPage, header, page


class LikedPage(LoadingPage):
    def __init__(self, window):
        # Only what is on the phone; always while offline.
        self.only_downloaded = False
        self._wanted = False
        self._syncing = False
        self._offline = window.connection.state == OFFLINE
        super().__init__(window, "Liked Songs")
        self._handler = window.favourites.connect("saved", self._on_changed)
        self._route = window.connection.connect("state-changed", self._on_state)
        self.downloaded = offline_button.filter_toggle()
        self.downloaded.connect("toggled", self._on_downloaded)
        # Without a server everything is on the phone.
        self.downloaded.set_visible(not window.connection.serverless)
        self.header_bar.pack_end(self.downloaded)
        # "hidden" comes while the page is still in the view.
        self.connect("notify::parent", self._on_parent)
        self.connect("shown", self._on_shown)
        self._stale = False
        self._on_state()

    def _on_downloaded(self, button):
        if not self._syncing:
            self._wanted = button.get_active()
            self.only_downloaded = self._wanted
            self.reload()

    def _on_state(self, *_):
        state = self.window.connection.state
        # While a route is searched for, the page and the toggle stay
        # with the source they show.
        offline = self._offline if state == CONNECTING else state == OFFLINE
        self._syncing = True
        self.downloaded.set_sensitive(not offline)
        self.downloaded.set_active(True if offline else self._wanted)
        self._syncing = False
        self.only_downloaded = self.downloaded.get_active()
        if offline != self._offline:
            self._offline = offline
            self.reload()

    def fetch(self):
        if self.window.reader.phone(self.only_downloaded):
            self.window.read("starred", self.latest(self.loaded), only_downloaded=True)
        else:
            self.window.favourites.load(self.latest(self._from_server))

    def _from_server(self, found, error):
        """Favourites asks the server itself, not nauta.local_online: note
        here which of the songs are files, so they play from them."""
        online = self.window.local_online
        if error is None and online is not None and online.latest is not None:
            online.latest.starred(found)
        self.loaded(found, error)

    def merged(self, overlay):
        # The songs that are a file are noted; the list stays as it is.
        overlay.starred({"song": self.songs})

    def build(self, found):
        window = self.window
        self._stale = False
        self.songs = songs = list(found["song"]) + self._local_likes(found["song"])
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=24)
        total = sum(s.get("duration") or 0 for s in songs)
        body.append(header(window, None, "Liked Songs", None,
                           f"{text.songs(len(songs))} · {text.total(total)}", songs,
                           start=None if self.window.reader.phone(self.only_downloaded)
                           else offline_button.liked_button(window, found),
                           icon="starred-symbolic",
                           note=offline_button.space_note(window, LIKED, LIKED_ID)))
        if songs:
            self.song_actions = actions.SongActions(window)
            self.list = widgets.song_list(
                songs, lambda i: window.player.play(songs, i), covers=window.covers,
                actions=self.song_actions)
            body.append(self.list)
        if found["album"]:
            body.append(widgets.section("Albums", widgets.album_box(
                window.covers, found["album"], window.show_album)))
        if found["artist"]:
            box = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
            box.add_css_class("boxed-list")
            for artist in found["artist"]:
                row = widgets.nav_row(artist.get("name"),
                                      text.albums(artist.get("albumCount")),
                                      covers=window.covers,
                                      cover_id=artist.get("coverArt"),
                                      icon="avatar-default-symbolic")
                row.connect("activated", lambda r, a=artist: window.show_artist(a))
                box.append(row)
            body.append(widgets.section("Artists", box))
        if not (songs or found["album"] or found["artist"]):
            body.append(Adw.StatusPage(
                icon_name="non-starred-symbolic", title="Nothing Liked Yet",
                description="Like songs with the star in Now Playing or in "
                            "a song's menu" if window.connection.serverless
                else "Like songs, albums and artists with the star "
                     "or in a song's menu"))
        return page(body)

    def _local_likes(self, shown):
        """The liked songs only on this phone, as the music folders have
        them now (docs/local-music.md#hand-over)."""
        state, local = self.window.local_state, self.window.local
        if state is None:
            return []
        ids = {s["id"] for s in shown}
        files = local.songs if local is not None else {}
        return [files.get(s["id"], s) for s in state.liked_songs()
                if s["id"] not in ids]

    def _on_changed(self, favourites, item_id):
        # Reload when visible, else when shown again.
        if self.window.nav.get_visible_page() is self:
            self.reload()
        else:
            self._stale = True

    def _on_shown(self, *_):
        if self._stale:
            self.reload()

    def _on_parent(self, *_):
        if self.get_parent() is None and self._handler:
            self.window.favourites.disconnect(self._handler)
            self.window.connection.disconnect(self._route)
            self._handler = 0
