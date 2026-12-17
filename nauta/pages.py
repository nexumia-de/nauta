"""Pages pushed onto the navigation view: an album, a playlist and
search. Every one closes with the swipe back. The artist page is in
artist.py, Liked Songs in liked.py."""
from gi.repository import Adw, Gtk, Pango
from phosh_toolkit.router import CONNECTING, OFFLINE

from nauta import (actions, favourites, offline_button, playlist_edit, reorder,
                   text, widgets)
from nauta.local_state import ENTRY
from nauta.offline_store import ALBUM, PLAYLIST

COVER = 200


def page(child):
    """A scrolled, clamped page body."""
    clamp = Adw.Clamp(child=child, maximum_size=900, margin_top=12,
                      margin_bottom=24, margin_start=12, margin_end=12)
    return Gtk.ScrolledWindow(child=clamp, hscrollbar_policy=Gtk.PolicyType.NEVER,
                              vexpand=True)


def keep_scroll(scrolled, value):
    """Scroll a new page body to `value` once its size is known."""
    adjustment = scrolled.get_vadjustment()

    def changed(adjustment):
        if adjustment.get_page_size() > 0:
            adjustment.disconnect(handler)
            adjustment.set_value(value)
    handler = adjustment.connect("changed", changed)


def label(value, css=(), wrap=True):
    label = Gtk.Label(label=value, wrap=wrap, xalign=0.5,
                      justify=Gtk.Justification.CENTER,
                      wrap_mode=Pango.WrapMode.WORD_CHAR)
    if isinstance(css, str):
        raise TypeError("css takes a tuple of class names, not a string")
    for name in css:
        label.add_css_class(name)
    return label


class LoadingPage(Adw.NavigationPage):
    """A page that loads its content through the connection."""

    def __init__(self, window, title):
        # No tag: AdwNavigationView refuses to push a page whose tag is
        # already on the stack, and these pages repeat (artist, album,
        # artist again; issue #85).
        super().__init__(title=title)
        self.window = window
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        view = Adw.ToolbarView(content=self.stack)
        self.header_bar = Adw.HeaderBar()
        view.add_top_bar(self.header_bar)
        self.set_child(view)
        self.reload()

    def reload(self):
        self._fetch_id = getattr(self, "_fetch_id", 0) + 1
        for child in list(self.stack):
            self.stack.remove(child)
        self.stack.add_named(widgets.loading_page(), "loading")
        self.stack.set_visible_child_name("loading")
        self.fetch()

    def latest(self, callback):
        """`callback` for an answer of this fetch: dropped once a reload
        asked again (the source may have changed between server and
        phone, and the older answer may come last)."""
        fetch_id = self._fetch_id

        def answer(*args):
            if fetch_id == self._fetch_id:
                callback(*args)
        return answer

    def loaded(self, result, error):
        # An answer to an earlier fetch may come after a reload.
        for name in ("content", "error"):
            old = self.stack.get_child_by_name(name)
            if old is not None:
                self.stack.remove(old)
        if error is not None:
            self.stack.add_named(widgets.error_page(
                "Can't Load This", str(error), self.reload), "error")
            self.stack.set_visible_child_name("error")
            return
        self.stack.add_named(self.build(result), "content")
        self.stack.set_visible_child_name("content")


def header(window, cover_id, title, subtitle_widget, details, songs,
           start=None, end=None, icon="folder-music-symbolic", note=None,
           covers=None):
    """Cover, title, artist, details and Play / Shuffle buttons, with
    `start` and `end` widgets in a row below them (like and download
    buttons, "⋮" menu) and a `note` under that (a download that waits for
    space). `covers` loads the cover (default: the music server's)."""
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    cover = widgets.Cover(size=COVER, icon=icon)
    cover.set_halign(Gtk.Align.CENTER)
    cover.show(covers or window.covers, cover_id, COVER)
    box.append(cover)
    title_label = label(title, ("title-2",))
    title_label.set_margin_top(12)
    box.append(title_label)
    if subtitle_widget is not None:
        box.append(subtitle_widget)
    if details:
        box.append(label(details, ("caption", "dimmed")))
    # Equal pills whose labels ellipsize rather than widen the page past
    # a 360 px phone screen (#66).
    buttons = Gtk.Box(spacing=8, halign=Gtk.Align.CENTER, margin_top=12,
                      homogeneous=True)
    play = Gtk.Button(child=Adw.ButtonContent(icon_name="media-playback-start-symbolic",
                                              label="Play", can_shrink=True))
    play.add_css_class("pill")
    play.add_css_class("suggested-action")
    play.connect("clicked", lambda *_: window.player.play(songs))
    shuffle = Gtk.Button(child=Adw.ButtonContent(
        icon_name="media-playlist-shuffle-symbolic", label="Shuffle", can_shrink=True))
    shuffle.add_css_class("pill")
    shuffle.connect("clicked", lambda *_: window.player.play(songs, shuffle=True))
    for button in (play, shuffle):
        button.set_sensitive(bool(songs))
        buttons.append(button)
    box.append(buttons)
    # Like, download and the menu in a row of their own: next to Play and
    # Shuffle they do not fit a 360 px screen.
    if start is not None or end is not None:
        more = Gtk.Box(spacing=8, halign=Gtk.Align.CENTER)
        for widget in (start, end):
            if widget is not None:
                more.append(widget)
        box.append(more)
    if note is not None:
        box.append(note)
    box.play_button, box.shuffle_button = play, shuffle
    return box


class AlbumPage(LoadingPage):
    def __init__(self, window, album):
        self.album = album
        super().__init__(window, album.get("name") or "Album")

    def fetch(self):
        self.window.read("album", self.latest(self.loaded), self.album["id"])

    def build(self, album):
        self.album = album
        self.set_title(album.get("name") or "Album")
        songs = album.get("song") or []
        artist = widgets.artist_link(
            album.get("artist") or "Unknown Artist",
            (lambda: self.window.show_artist(
                {"id": album["artistId"], "name": album.get("artist")}))
            if album.get("artistId") else None)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        window = self.window
        self.menu = actions.menu_button(lambda: actions.collection_menu(
            window, songs, favourites.ALBUM, album))
        self.like = actions.like_button(window, favourites.ALBUM, album)
        self.download = offline_button.album_button(window, album, songs)
        start = Gtk.Box(spacing=8)
        start.append(self.like)
        start.append(self.download)
        self.header = header(window, album.get("coverArt"), album.get("name") or "",
                             artist, text.album_details(album), songs,
                             start, self.menu,
                             note=offline_button.space_note(window, ALBUM, album["id"]))
        body.append(self.header)
        self.song_actions = actions.SongActions(window, album_id=album.get("id"))
        if songs:
            self.list = widgets.song_list(
                songs, lambda i: window.player.play(songs, i), with_album=False,
                actions=self.song_actions, artist=album.get("artist"))
            body.append(self.list)
        return page(body)


class PlaylistPage(LoadingPage):
    def __init__(self, window, playlist):
        self.playlist = playlist
        # The playlist as the server last answered, without waiting edits.
        self.server_playlist = None
        self._scroll = 0.0      # where the songs were scrolled to
        self.reorder = None
        self._held = None       # a version that came during a drag
        # Only the answer to the latest fetch is shown.
        self._fetches = 0
        super().__init__(window, playlist.get("name") or "Playlist")

    def reload(self):
        """After an edit the songs stay on screen until the new version
        is there, which keeps the place they were scrolled to."""
        content = self.stack.get_child_by_name("content")
        if content is None:
            super().reload()
            return
        self._scroll = content.get_vadjustment().get_value()
        self._fetch_id += 1
        self.fetch()

    def loaded(self, result, error):
        if self.reorder is not None and self.reorder.row is not None:
            # Not under the finger: shown when the drag ends.
            self._held = (result, error)
            return
        if error is not None:
            self._scroll = 0.0
        super().loaded(result, error)

    def _drag_ended(self, moved):
        held, self._held = self._held, None
        # After a move, the save fetches a newer version anyway.
        if held is not None and not moved:
            self.loaded(*held)

    def fetch(self):
        self._fetches += 1
        if self.window.sender.offline and self.server_playlist is not None:
            # The server can't be asked: what it last said, with the edits.
            self.loaded(self._with_waiting_edits(self.server_playlist), None)
            return
        fetch = self._fetches
        self.window.read("playlist",
                         lambda playlist, error: self._fetched(fetch, playlist, error),
                         self.playlist["id"])

    def _fetched(self, fetch, playlist, error):
        if fetch != self._fetches:
            return
        if error is None:
            self.server_playlist = playlist
            playlist = self._with_waiting_edits(playlist)
        self.loaded(playlist, error)

    def _with_waiting_edits(self, playlist):
        """The playlist with the edits that wait to be sent."""
        outbox = self.window.sender.outbox
        if not outbox.holds_playlist(playlist["id"]):
            return playlist
        name, songs = outbox.edited(playlist, playlist.get("entry") or [])
        return {**playlist, "name": name, "entry": songs, "songCount": len(songs)}

    def build(self, playlist):
        self.playlist = playlist
        self.set_title(playlist.get("name") or "Playlist")
        window = self.window
        # A copy: a move changes it in place, so the header's Play and
        # the menus play the order shown.
        server = list(playlist.get("entry") or [])
        # With the songs only on this phone in their place
        # (docs/local-music.md#hand-over).
        state = window.local_state
        self.songs = songs = server if state is None else \
            state.merged(playlist["id"], server)
        duration = (playlist.get("duration") or 0) + sum(
            s.get("duration") or 0 for s in songs if ENTRY in s)
        details = f"{text.songs(len(songs))} · {text.total(duration)}"
        only_here = len(songs) - len(server)
        if only_here:
            details = f"{details}\n{text.songs(only_here)} only on this phone"
        if playlist.get("comment"):
            details = f"{playlist['comment']}\n{details}"
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        self.editable = playlist_edit.editable(window, playlist)
        extras = []
        if self.editable:
            extras = [("Rename…", lambda: playlist_edit.rename_playlist(
                          window, playlist)),
                      ("Delete Playlist…", lambda: playlist_edit.delete_playlist(
                          window, playlist, self._deleted))]
        self.menu = actions.menu_button(lambda: actions.collection_menu(
            window, songs, extras=extras))
        self.download = offline_button.playlist_button(window, playlist, server)
        body.append(header(window, playlist.get("coverArt"),
                           playlist.get("name") or "", None, details, songs,
                           start=self.download, end=self.menu,
                           note=offline_button.space_note(
                               window, PLAYLIST, playlist["id"])))
        self.reorder = None
        if songs:
            song_extras = []
            if self.editable:
                song_extras = [("Remove from Playlist", self._remove),
                               ("Move to Top", lambda i: self._move(i, 0)),
                               ("Move Up", lambda i: self._move(i, i - 1)),
                               ("Move Down", lambda i: self._move(i, i + 1)),
                               ("Move to Bottom",
                                lambda i: self._move(i, len(self.songs) - 1))]
                self.reorder = reorder.Reorder(self._moved, self._drag_ended)
            self.song_actions = actions.SongActions(window, song_extras)
            self.list = widgets.song_list(
                songs, lambda i: window.player.play(self.songs, i),
                covers=window.covers,
                actions=self.song_actions, reorder=self.reorder)
            body.append(self.list)
        else:
            body.append(Adw.StatusPage(
                icon_name="view-list-bullet-symbolic", title="No Songs",
                description="Add songs with “Add to Playlist…” in a song's menu"))
        scrolled = page(body)
        if self._scroll:
            keep_scroll(scrolled, self._scroll)
            self._scroll = 0.0
        return scrolled

    def _deleted(self):
        if self.get_parent() is not None:
            self.window.nav.pop_to_page(self.window.main)

    def _remove(self, index):
        song = self.songs[index]
        if ENTRY in song:
            self._remove_local(song)
            return
        # The server counts only its own songs.
        index -= sum(ENTRY in s for s in self.songs[:index])
        playlist_edit.remove_song(self.window, self.playlist, index, song)

    def _remove_local(self, song):
        state, playlist_id = self.window.local_state, self.playlist["id"]
        n, entry = state.remove(playlist_id, song[ENTRY])

        def undo():
            state.insert(playlist_id, n, entry)
            self.window.playlists_changed()
        self.window.toast(f"Removed “{song.get('title')}”", undo=undo)
        self.window.playlists_changed()

    def _move(self, index, to):
        """The menu's Move Up…: the row moves at once, then it is saved."""
        self.reorder.move(index, to)

    def _moved(self, index, to):
        """A row was moved (dragged or from its menu): save the order once;
        the page then shows the server's order, also after an error."""
        self.songs.insert(to, self.songs.pop(index))
        songs = list(self.songs)
        if any(ENTRY in s for s in songs):
            # The local entries keep their place on the phone.
            songs = self.window.local_state.set_order(self.playlist["id"], songs)
        playlist_edit.save_order(self.window, self.playlist, songs, self.reload)


class SearchPage(Adw.NavigationPage):
    def __init__(self, window):
        super().__init__(title="Search")
        self.window = window
        self.entry = Gtk.SearchEntry(placeholder_text="Artists, albums, songs",
                                     hexpand=True)
        self.entry.connect("search-changed", self._on_changed)
        header = Adw.HeaderBar(title_widget=Adw.Clamp(child=self.entry,
                                                      maximum_size=500))
        # Only what is on the phone; always on while offline.
        self.downloaded = Gtk.ToggleButton(icon_name="folder-download-symbolic")
        self.downloaded.connect("toggled", self._on_downloaded)
        header.pack_end(self.downloaded)
        self.stack = Gtk.Stack()
        self.stack.add_named(Adw.StatusPage(
            icon_name="system-search-symbolic", title="Search the Library",
            description="Find artists, albums and songs"), "start")
        self.stack.add_named(widgets.loading_page(), "loading")
        # Not in the library: look for it with MeTube (docs/downloads.md).
        self.find = find = Gtk.Button(label="Find New Music", halign=Gtk.Align.CENTER)
        find.add_css_class("pill")
        find.connect("clicked", lambda *_: window.show_find_music(self._query))
        self.stack.add_named(Adw.StatusPage(
            icon_name="system-search-symbolic", title="No Results",
            description="Not in your library yet", child=find), "empty")
        view = Adw.ToolbarView(content=self.stack)
        view.add_top_bar(header)
        self.set_child(view)
        self._query = ""
        self._searches = 0
        self._wanted = False        # the toggle as the user left it
        self._syncing = False
        self._offline = False
        self._handler = window.connection.connect("state-changed", self._on_state)
        self.connect("hidden", self._on_hidden)
        self._on_state()
        self.connect("shown", lambda *_: self.entry.grab_focus())

    def _on_hidden(self, *_):
        if self.get_parent() is None and self._handler:
            self.window.connection.disconnect(self._handler)
            self._handler = 0

    @property
    def only_downloaded(self):
        return self.downloaded.get_active()

    def _on_downloaded(self, button):
        if not self._syncing:
            self._wanted = button.get_active()
            self._on_changed(self.entry)

    def _on_state(self, *_):
        """Offline: only the phone is searched, and new music can't be
        found."""
        state = self.window.connection.state
        # While a route is searched for, the page and the toggle stay
        # with the source they show.
        offline = self._offline if state == CONNECTING else state == OFFLINE
        self._syncing = True
        self.downloaded.set_sensitive(not offline)
        self.downloaded.set_active(True if offline else self._wanted)
        self._syncing = False
        label = "On this phone only while offline" if offline else "On This Phone"
        self.downloaded.set_tooltip_text(label)
        self.downloaded.update_property([Gtk.AccessibleProperty.LABEL], [label])
        self.find.set_sensitive(not offline)
        self.find.set_tooltip_text("Not available offline" if offline else None)
        if offline != self._offline:
            self._offline = offline
            self._on_changed(self.entry)

    def search(self, query):
        self.entry.set_text(query)
        self._on_changed(self.entry)

    def _on_changed(self, entry):
        query = entry.get_text().strip()
        self._query = query
        # Every change ends the searches before it, also an empty entry.
        self._searches += 1
        if not query:
            self.stack.set_visible_child_name("start")
            return
        self.stack.set_visible_child_name("loading")
        self.window.read("search",
                         lambda r, e, q=query, n=self._searches: self._on_results(q, n, r, e),
                         query, only_downloaded=self.only_downloaded)

    def _on_results(self, query, search, found, error):
        if search != self._searches:
            return   # an older search, or the same one from the other source
        old = self.stack.get_child_by_name("results")
        if old is not None:
            self.stack.remove(old)
        if error is not None:
            self.stack.add_named(widgets.error_page(
                "Can't Search", str(error), lambda: self.search(query)), "results")
            self.stack.set_visible_child_name("results")
            return
        if not any(found.values()):
            self.stack.set_visible_child_name("empty")
            return
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=24)
        if found["artist"]:
            box = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
            box.add_css_class("boxed-list")
            for artist in found["artist"]:
                row = widgets.nav_row(artist.get("name"),
                                      text.albums(artist.get("albumCount")),
                                      covers=self.window.covers,
                                      cover_id=artist.get("coverArt"),
                                      icon="avatar-default-symbolic")
                row.connect("activated", lambda r, a=artist: self.window.show_artist(a))
                box.append(row)
            body.append(widgets.section("Artists", box))
        if found["album"]:
            body.append(widgets.section("Albums", widgets.album_box(
                self.window.covers, found["album"], self.window.show_album)))
        if found["song"]:
            songs = found["song"]
            body.append(widgets.section("Songs", widgets.song_list(
                songs, lambda i: self.window.player.play(songs, i),
                covers=self.window.covers,
                actions=actions.SongActions(self.window))))
        self.stack.add_named(page(body), "results")
        self.stack.set_visible_child_name("results")

