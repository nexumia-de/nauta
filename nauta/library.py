"""The views of the main page: Albums, Artists and Playlists, each
loaded on first show from the server or the phone (docs/offline.md)."""
from gi.repository import Adw, Gio, GLib, Gtk

from nauta import playlist_edit, smart_page, text, widgets
from nauta.local_merge import MAX_ALBUMS, MERGED, from_phone
from nauta.offline_button import follow

# Albums are loaded in pages of this size, up to MAX_ALBUMS.
PAGE = 100

# Orders of the Albums view: (getAlbumList2 type, name in the menu).
SORTS = (("newest", "Recently Added"),
         ("recent", "Recently Played"),
         ("frequent", "Most Played"),
         ("alphabeticalByName", "Name"),
         ("alphabeticalByArtist", "Artist"),
         ("starred", "Liked"),
         ("random", "Random"))

NOTHING_DOWNLOADED = ("Nothing Downloaded", "Download albums and playlists with "
                      "the button on their page, and they play without the "
                      "server")


def _status(icon, text):
    return Adw.StatusPage(icon_name=icon, title=text[0], description=text[1])


def nothing_on_phone(window, icon):
    """What an empty view of the phone says: how to get music on it."""
    if not window.connection.serverless:
        return _status(icon, NOTHING_DOWNLOADED)
    if window.local.scanning:
        return _status(icon, ("Looking for Music", "Reading the songs in your "
                              "music folders"))
    page = _status(icon, ("No Music Yet", "Copy songs to the Music folder of this "
                          "phone, or add the folder they are in"))
    button = Gtk.Button(label="Music Folders", halign=Gtk.Align.CENTER,
                        action_name="app.preferences")
    button.add_css_class("pill")
    page.set_child(button)
    return page


class View(Gtk.Stack):
    """Loading, error or content of one view; loaded on first show."""

    def __init__(self, window):
        super().__init__(transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.window = window
        self.loaded = False
        self._generation = 0
        # The answers are still coming, or the view is scrolled and not
        # on screen, and the local songs changed meanwhile (merge_local).
        self._reading = False
        self._merge_due = False
        self.connect("map", self._on_map)
        # Show only what is on the phone (MainPage's Downloaded toggle).
        self.only_downloaded = False

    @property
    def phone(self):
        """Whether this view reads the phone, not the server."""
        return self.window.reader.phone(self.only_downloaded)

    def read(self, method, done, *args):
        """Ask the server or the phone; the answer is dropped when the
        view loaded again meanwhile (its source may have changed, and the
        older answer may come last)."""
        generation = self._generation
        self.window.read(method,
                         lambda r, e: generation == self._generation and done(r, e),
                         *args, only_downloaded=self.only_downloaded)

    def load(self):
        self._generation += 1
        self.loaded = True
        for child in list(self):
            self.remove(child)
        self.add_named(widgets.loading_page(), "loading")
        self.set_visible_child_name("loading")
        self._reading, self._merge_due = True, False
        self.fetch()

    def finished(self):
        """The last answer is shown."""
        self._reading = False
        if self._merge_due:
            self._merge_due = False
            online = self.window.local_online
            if online is not None and online.latest is not None:
                self.merge_local(online.latest)

    def _on_map(self, _view):
        """Shown again: do the merge that waited for it, once the focus
        is set too and before the next frame is drawn."""
        def shown():
            if not self._reading:
                self.finished()
            return GLib.SOURCE_REMOVE
        if self._merge_due:
            GLib.idle_add(shown, priority=GLib.PRIORITY_DEFAULT)

    @property
    def _scrolled(self):
        content = self.get_child_by_name("content")
        return isinstance(content, Gtk.ScrolledWindow) and \
            content.get_vadjustment().get_value() != 0

    def merge_local(self, overlay):
        """The local songs or the server's lists changed (`overlay`,
        nauta.local_merge): the server's items stay, the local ones
        between them are chosen again (nauta.local_pages)."""
        if not self.loaded or self.phone:
            return
        if self._reading or (self._scrolled and not self.get_mapped()):
            # When a tab is shown, GTK focuses a card of its grid and
            # scrolls there: to the top, if items came in above
            # meanwhile (#164).
            self._merge_due = True
        elif self.get_visible_child_name() == "content" and \
                not from_phone(entry.data for entry in getattr(self, "store", ())):
            self.merge(overlay)

    def merge(self, overlay):
        """Views whose server page gets no local items: nothing."""

    def update(self, wanted):
        """Show `wanted`, the server's items with other local ones."""
        if bool(wanted) != bool(len(self.store)):
            self.load()     # a list instead of the empty page, or back
            return
        top = not self._scrolled
        widgets.update_store(self.store, wanted)
        if top and wanted:
            # Else the first item stays the first one seen, with new
            # ones above it.
            self.list.scroll_to(0, Gtk.ListScrollFlags.NONE, None)

    def failed(self, title, error):
        self._reading = False
        self.add_named(widgets.error_page(title, str(error), self.load), "error")
        self.set_visible_child_name("error")

    def show_content(self, child):
        self.add_named(child, "content")
        self.set_visible_child_name("content")


class AlbumsView(View):
    @property
    def sort(self):
        sort = self.window.connection.account.album_sort
        return sort if sort in dict(SORTS) else SORTS[0][0]

    def set_sort(self, sort):
        """Change and keep the order, and load again."""
        account = self.window.connection.account
        if sort == account.album_sort or sort not in dict(SORTS):
            return
        account.album_sort = sort
        self.window.connection.save()
        self.load()

    def fetch(self):
        self.store = Gio.ListStore.new(widgets.Entry)
        self._offset = 0
        self._next_page()

    def _next_page(self):
        self.read("albums", self._on_page, self.sort, PAGE, self._offset)

    def _on_page(self, albums, error):
        if error is not None:
            if self._offset == 0:
                self.failed("Can't Load Albums", error)
            else:
                self.finished()
            return
        for album in albums:
            self.store.append(widgets.Entry(album))
        if self._offset == 0:
            if not albums:
                empty = {"starred": ("No Liked Albums", "Like albums with the star "
                                     "on their page"),
                         "recent": ("Nothing Played Yet", "")}.get(
                    self.sort, ("No Albums", "The server's library is empty"))
                icon = "media-optical-cd-audio-symbolic"
                self.show_content(nothing_on_phone(self.window, icon)
                                  if self.phone else _status(icon, empty))
                self.finished()
                return
            self.list = widgets.AlbumGrid(self.window.covers, self.store,
                                          self.window.show_album)
            self.show_content(Gtk.ScrolledWindow(
                child=self.list, hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True))
        # The local albums merged into the server's pages are not counted:
        # the next page starts after the server's albums.
        count = sum(1 for album in albums if not album.get(MERGED))
        self._offset += count
        # Random answers different albums on every page: one page only.
        # The phone answers by name whatever the order.
        if count == PAGE and self._offset < MAX_ALBUMS and \
                (self.sort != "random" or self.phone):
            self._next_page()
        else:
            self.finished()

    def merge(self, overlay):
        server = [e.data for e in self.store if not e.data.get(MERGED)]
        self.update(overlay.albums(server, self.sort, len(server) + 1, 0))


class ArtistsView(View):
    def fetch(self):
        self.store = Gio.ListStore.new(widgets.Entry)
        self.read("artists", self._on_artists)

    def merge(self, overlay):
        self.update(overlay.artists(
            [e.data for e in self.store if not e.data.get(MERGED)]))

    def _on_artists(self, artists, error):
        if error is not None:
            self.failed("Can't Load Artists", error)
            return
        if not artists:
            self.show_content(nothing_on_phone(self.window, "system-users-symbolic")
                              if self.phone else Adw.StatusPage(
                icon_name="system-users-symbolic", title="No Artists"))
            self.finished()
            return
        store = self.store
        for artist in artists:
            store.append(widgets.Entry(artist))
        factory = Gtk.SignalListItemFactory()
        factory.connect("setup", self._setup)
        factory.connect("bind", self._bind)
        view = self.list = Gtk.ListView(
            model=Gtk.NoSelection(model=store), factory=factory,
            single_click_activate=True)
        view.add_css_class("navigation-sidebar")
        view.connect("activate", lambda v, pos: self.window.show_artist(
            store.get_item(pos).data))
        clamp = Adw.ClampScrollable(child=view, maximum_size=800)
        self.show_content(Gtk.ScrolledWindow(
            child=clamp, hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True))
        self.finished()

    def _setup(self, factory, item):
        box = Gtk.Box(spacing=12, margin_top=6, margin_bottom=6)
        box.cover = widgets.Cover(size=48, icon="avatar-default-symbolic")
        box.append(box.cover)
        labels = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,
                         valign=Gtk.Align.CENTER, hexpand=True)
        box.name = Gtk.Label(xalign=0, ellipsize=3, max_width_chars=1)
        box.count = Gtk.Label(xalign=0, ellipsize=3, max_width_chars=1)
        box.count.add_css_class("caption")
        box.count.add_css_class("dimmed")
        labels.append(box.name)
        labels.append(box.count)
        box.append(labels)
        item.set_child(box)

    def _bind(self, factory, item):
        artist = item.get_item().data
        box = item.get_child()
        box.name.set_label(artist.get("name") or "")
        box.count.set_label(text.albums(artist.get("albumCount")))
        box.cover.show(self.window.covers, artist.get("coverArt"), 48,
                       "avatar-default-symbolic")


class PlaylistsView(View):
    def fetch(self):
        self.read("playlists", self._on_playlists)

    def _on_playlists(self, playlists, error):
        if error is not None:
            self.failed("Can't Load Playlists", error)
            return
        window = self.window
        serverless = window.connection.serverless
        top = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        top.add_css_class("boxed-list")
        liked = widgets.nav_row(
            "Liked Songs", "Songs you liked" if serverless
            else "Songs, albums and artists you liked", icon="starred-symbolic")
        liked.connect("activated", lambda r: window.show_liked())
        top.append(liked)
        self.top = top
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=24)
        content.append(top)
        if window.offline is not None and not serverless \
                and window.connection.account.smart_downloads:
            smart = widgets.nav_row(
                smart_page.NAME, smart_page.subtitle(len(window.offline.smart.songs())),
                icon=smart_page.ICON)
            smart.connect("activated", lambda r: window.show_smart())
            # The count follows the choice (a refresh, a song left out).
            follow(window.offline, smart, lambda row: row.set_subtitle(
                smart_page.subtitle(len(window.offline.smart.songs()))))
            top.append(smart)
            self.smart_row = smart
        new = widgets.button_row("New Playlist…", "list-add-symbolic")
        new.connect("activated", lambda r: playlist_edit.new_playlist(
            window, done=window.show_playlist))
        top.append(new)
        if window.local_state is not None:
            playlists = playlists + window.local_state.phone_playlists()
        if not playlists:
            content.append(
                _status("view-list-bullet-symbolic", NOTHING_DOWNLOADED)
                if self.phone and not serverless else Adw.StatusPage(
                    icon_name="view-list-bullet-symbolic", title="No Playlists",
                    description="Make one here, or add songs to a new playlist "
                                "from a song's menu"))
            self._show(content)
            return
        box = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        box.add_css_class("boxed-list")
        content.append(box)
        for playlist in playlists:
            row = playlist_edit.playlist_row(
                window, playlist, f"{text.songs(playlist.get('songCount'))} · "
                                  f"{text.total(playlist.get('duration'))}")
            row.connect("activated", lambda r, p=playlist: self.window.show_playlist(p))
            box.append(row)
        self._show(content)

    def _show(self, content):
        page = Adw.Clamp(child=content, maximum_size=800, margin_top=12,
                         margin_bottom=24, margin_start=12, margin_end=12)
        self.show_content(Gtk.ScrolledWindow(
            child=page, hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True))
