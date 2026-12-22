"""The Search view of the main page, so search sits in the bottom bar on
phones (issue #70): the entry at its top, the results ordered by what
people play (Songs, Artists, Albums) and a Find New Music row at the end
of every result list (docs/design.md, "Search")."""
from gi.repository import Adw, Gtk
from phosh_toolkit.router import CONNECTING, OFFLINE

from nauta import actions, text, widgets
from nauta.local_merge import from_phone, has_merged
from nauta.pages import keep_scroll

# Songs shown before "Show All".
TOP_SONGS = 5
NOT_OFFLINE = "Not available offline"


def _list():
    box = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
    box.add_css_class("boxed-list")
    return box


def album_subtitle(album):
    """"Harbour Lights · 2021"."""
    return " · ".join(str(part) for part in (album.get("artist"), album.get("year"))
                      if part)


class SearchView(Gtk.Box):
    """Start, loading, results, error or no results of one query; the
    same interface as library.View for MainPage."""

    def __init__(self, window):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.window = window
        # Without a server there is no library to add new music to.
        self.serverless = window.connection.serverless
        self.loaded = False
        # Show only what is on the phone (MainPage's Downloaded toggle).
        self.only_downloaded = False
        self.entry = Gtk.SearchEntry(placeholder_text="Artists, albums, songs",
                                     hexpand=True)
        self.entry.update_property([Gtk.AccessibleProperty.LABEL], ["Search"])
        self.entry.connect("search-changed", self._on_changed)
        self.append(Adw.Clamp(child=self.entry, maximum_size=500, margin_top=6,
                              margin_bottom=6, margin_start=12, margin_end=12))
        self.stack = Gtk.Stack(vexpand=True)
        self.stack.add_named(Adw.StatusPage(
            icon_name="system-search-symbolic", title="Search the Library",
            description="Find artists, albums and songs"), "start")
        self.stack.add_named(widgets.loading_page(), "loading")
        # Not in the library: look for it with MeTube (docs/downloads.md).
        self.find = Gtk.Button(label="Find New Music", halign=Gtk.Align.CENTER)
        self.find.add_css_class("pill")
        self.find.connect("clicked", lambda *_: self._find_music())
        self.stack.add_named(Adw.StatusPage(
            icon_name="system-search-symbolic", title="No Results",
            description="Not in your library yet",
            child=None if self.serverless else self.find), "empty")
        self.append(self.stack)
        self._query = ""
        self._searches = 0
        self._found = None      # the last answer
        self._offline = False
        self._find_row = None
        # Dropped by close() (MainPage.close, Sign Out).
        self._handler = window.connection.connect("state-changed", self._on_state)
        self._on_state()

    def close(self):
        self._searches += 1     # answers still on their way are dropped
        if self._handler is not None:
            self.window.connection.disconnect(self._handler)
            self._handler = None

    @property
    def phone(self):
        """Whether this view reads the phone, not the server."""
        return self.window.reader.phone(self.only_downloaded)

    def get_visible_child_name(self):
        return self.stack.get_visible_child_name()

    def search(self, query):
        self.entry.set_text(query)
        self.load()

    def _on_changed(self, entry):
        # search() and the reloads of MainPage search at once; the entry's
        # delayed signal for the same text would only search again.
        if entry.get_text().strip() != self._query or not self.loaded:
            self.load()

    def load(self):
        """Search the entry's text in the current source; every call ends
        the searches before it, also with an empty entry."""
        self.loaded = True
        query = self.entry.get_text().strip()
        self._query = query
        self._searches += 1
        if not query:
            self.stack.set_visible_child_name("start")
            return
        self.stack.set_visible_child_name("loading")
        self.window.read("search",
                         lambda r, e, q=query, n=self._searches: self._on_results(q, n, r, e),
                         query, only_downloaded=self.only_downloaded)

    def _find_music(self):
        self.window.show_find_music(self._query)

    def _on_state(self, *_):
        """Offline: new music can't be found."""
        state = self.window.connection.state
        if state != CONNECTING:
            self._offline = state == OFFLINE
        self.find.set_sensitive(not self._offline)
        self.find.set_tooltip_text(NOT_OFFLINE if self._offline else None)
        if self._find_row is not None:
            self._set_find_row()

    def _set_find_row(self):
        row = self._find_row
        row.set_sensitive(not self._offline)
        row.set_subtitle(NOT_OFFLINE if self._offline
                         else widgets.escape(f"Look for “{self._query}” to add to your library"))

    def _on_results(self, query, search, found, error):
        if search != self._searches:
            return   # an older search, or the same one from the other source
        for name in ("results", "error"):
            old = self.stack.get_child_by_name(name)
            if old is not None:
                self.stack.remove(old)
        self._find_row = None
        if error is not None:
            self.stack.add_named(widgets.error_page(
                "Can't Search", str(error), lambda: self.search(query)), "error")
            self.stack.set_visible_child_name("error")
            return
        self._found = found
        if not any(found.values()):
            self.stack.set_visible_child_name("empty")
            return
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=24)
        if found["song"]:
            body.append(self._songs(found["song"]))
        if found["artist"]:
            box = _list()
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
            box = _list()
            for album in found["album"]:
                row = widgets.nav_row(album.get("name"), album_subtitle(album),
                                      covers=self.window.covers,
                                      cover_id=album.get("coverArt"))
                row.connect("activated", lambda r, a=album: self.window.show_album(a))
                box.append(row)
            body.append(widgets.section("Albums", box))
        if not self.serverless:
            body.append(self._find_list())
        clamp = Adw.Clamp(child=body, maximum_size=900, margin_top=6,
                          margin_bottom=24, margin_start=12, margin_end=12)
        self.stack.add_named(Gtk.ScrolledWindow(
            child=clamp, hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True), "results")
        self.stack.set_visible_child_name("results")

    def _find_list(self):
        """Found the artist but not the album: one tap to add it to the
        library."""
        box = _list()
        self._find_row = Adw.ActionRow(title="Find New Music", activatable=True)
        self._find_row.set_subtitle_lines(1)
        self._find_row.add_prefix(Gtk.Image(icon_name="system-search-symbolic"))
        self._find_row.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
        self._find_row.connect("activated", lambda *_: self._find_music())
        self._set_find_row()
        box.append(self._find_row)
        return box

    def merge_local(self, overlay):
        """The server's lists came after these results did: add the
        local ones (`overlay`, nauta.local_merge)."""
        shown = self.get_visible_child_name()
        if not self.loaded or self.phone or shown in ("start", "error"):
            return
        if shown == "loading" or any(map(has_merged, self._found.values())):
            self.load()
            return
        if any(map(from_phone, self._found.values())):
            return
        found = overlay.search(self._found, self._query)
        if any(map(has_merged, found.values())):
            results = self.stack.get_child_by_name("results")
            place = results.get_vadjustment().get_value() if shown == "results" else 0
            self._on_results(self._query, self._searches, found, None)
            keep_scroll(self.stack.get_child_by_name("results"), place)

    def _songs(self, songs):
        """The first TOP_SONGS songs; Show All shows the rest in place.
        A tap plays all found songs from that one."""
        def song_list(shown):
            return widgets.song_list(
                shown, lambda i: self.window.player.play(songs, i),
                covers=self.window.covers, actions=actions.SongActions(self.window))
        if len(songs) <= TOP_SONGS:
            return widgets.section("Songs", song_list(songs))
        holder = Adw.Bin(child=song_list(songs[:TOP_SONGS]))
        more = Gtk.Button(label="Show All", valign=Gtk.Align.CENTER)
        more.add_css_class("flat")
        more.set_size_request(-1, 44)       # touch target
        more.update_property([Gtk.AccessibleProperty.LABEL],
                             [f"Show All {len(songs)} Songs"])

        def show_all(button):
            holder.set_child(song_list(songs))
            button.set_visible(False)
        more.connect("clicked", show_all)
        return widgets.section("Songs", holder, more)
