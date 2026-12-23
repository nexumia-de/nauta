"""The main page: Albums, Artists, Playlists and Search in a view stack, with the
view switcher in the header on wide windows and at the bottom on phones,
the Downloaded toggle and the offline banner (docs/offline.md)."""
from gi.repository import Adw, Gio, GLib, Gtk
from phosh_toolkit import route
from phosh_toolkit.router import CONNECTING, OFFLINE

from nauta import NAME, offline_button
from nauta.library import SORTS, AlbumsView, ArtistsView, PlaylistsView
from nauta.search_view import SearchView

VIEWS = (("albums", "Albums", "media-optical-cd-audio-symbolic"),
         ("artists", "Artists", "system-users-symbolic"),
         ("playlists", "Playlists", "view-list-bullet-symbolic"),
         # In the bottom bar on phones, within the thumb's reach (issue #70).
         ("search", "Search", "system-search-symbolic"))


def route_label(conn):
    if conn.serverless:
        return ""
    return {route.LOCAL: "Home network", route.REMOTE: "Remote",
            CONNECTING: "Connecting…", OFFLINE: "Offline"}.get(conn.state, "")



class MainPage(Adw.NavigationPage):
    def __init__(self, window):
        super().__init__(title=window.app_name, tag="main")
        self.window = window
        # Only the music folders: nothing here speaks of a server.
        self.serverless = window.connection.serverless
        # (object, handler id) of every handler, dropped by close().
        self._links = []
        self.stack = Adw.ViewStack(vexpand=True)
        self.views = {}
        for name, title, icon, cls in zip(
                [v[0] for v in VIEWS], [v[1] for v in VIEWS],
                [v[2] for v in VIEWS], (AlbumsView, ArtistsView, PlaylistsView, SearchView)):
            view = cls(window)
            self.views[name] = view
            self.stack.add_titled_with_icon(view, name, title, icon)
        self._listen(self.stack, "notify::visible-child", self._on_view)
        self._listen(self.stack, "notify::visible-child", self._on_chosen)

        header = Adw.HeaderBar()
        self.switcher = Adw.ViewSwitcher(stack=self.stack,
                                         policy=Adw.ViewSwitcherPolicy.WIDE)
        self.title = Adw.WindowTitle(title=window.app_name)
        header.set_title_widget(self.title)
        # Only what is on the phone; always on while offline.
        self.downloaded = offline_button.filter_toggle()
        self._listen(self.downloaded, "toggled", self._on_downloaded)
        self.downloaded.set_visible(not self.serverless)
        header.pack_start(self.downloaded)
        menu = Gio.Menu()
        menu.append("Refresh Library", "app.refresh")
        if not self.serverless:
            menu.append("Offline Mode", "app.offline-mode")
            menu.append("Find New Music", "app.find-music")
            menu.append("Devices and Listening Together", "app.devices")
        menu.append("Preferences", "app.preferences")
        menu.append("Report a Problem…", "app.report-problem")
        menu.append("What's New", "app.whats-new")
        menu.append(f"About {NAME}", "app.about")
        # Closing the window keeps the music playing; this ends both.
        menu.append("Quit", "app.quit")
        menu_button = Gtk.MenuButton(icon_name="open-menu-symbolic",
                                     menu_model=menu, tooltip_text="Main Menu",
                                     primary=True)
        menu_button.update_property([Gtk.AccessibleProperty.LABEL], ["Main Menu"])
        header.pack_end(menu_button)
        # The Albums view's order, shown with that view only.
        self.sort_action = Gio.SimpleAction.new_stateful(
            "album-sort", GLib.VariantType("s"),
            GLib.Variant("s", self.views["albums"].sort))
        self._listen(self.sort_action, "change-state", self._on_sort)
        group = Gio.SimpleActionGroup()
        group.add_action(self.sort_action)
        self.insert_action_group("library", group)
        sorts = Gio.Menu()
        for value, name in SORTS:
            sorts.append(name, f"library.album-sort::{value}")
        self.sort_button = Gtk.MenuButton(icon_name="view-sort-descending-symbolic",
                                          menu_model=sorts, tooltip_text="Sort Albums")
        self.sort_button.update_property([Gtk.AccessibleProperty.LABEL],
                                         ["Sort Albums"])
        header.pack_end(self.sort_button)
        self.banner = Adw.Banner(button_label="Try Again")
        self._listen(self.banner, "button-clicked", self._on_banner)
        # The download folder is gone (a card taken out): downloads wait.
        self.folder_banner = Adw.Banner(
            title="The download folder is not available · Downloads wait",
            button_label="Try Again")
        self._listen(self.folder_banner, "button-clicked", self._on_folder_banner)
        self.bar = Adw.ViewSwitcherBar(stack=self.stack, reveal=True)

        toolbar = Adw.ToolbarView(content=self.stack)
        toolbar.add_top_bar(header)
        toolbar.add_top_bar(self.banner)
        toolbar.add_top_bar(self.folder_banner)
        toolbar.add_bottom_bar(self.bar)
        self.set_child(toolbar)
        self.header = header
        self._phone = False
        self._wanted = False        # the Downloaded toggle as the user left it
        self._syncing = False
        self._listen(window.connection, "state-changed", self._on_state)
        if window.offline is not None:
            self._listen(window.offline, "changed",
                         lambda o: self._banner(window.connection))
        self._on_state(window.connection)
        self._on_view()

    def _listen(self, obj, signal, handler):
        self._links.append((obj, obj.connect(signal, handler)))

    def close(self):
        """Stop listening to the connection and the offline library: a
        page nobody sees (after Sign Out) must not reload and be kept alive."""
        for obj, handler in self._links:
            obj.disconnect(handler)
        self._links = []
        self.views["search"].close()

    @property
    def only_downloaded(self):
        return self.downloaded.get_active()

    def _on_downloaded(self, button):
        if self._syncing:
            return
        self._wanted = button.get_active()
        for view in self.views.values():
            view.only_downloaded = self._wanted
            if view.loaded:
                view.load()
        self._on_view()

    def _on_folder_banner(self, banner):
        if self.window.offline is not None:
            self.window.offline.retry_folder()

    def _on_banner(self, banner):
        connection = self.window.connection
        if connection.quiet:
            self.window.set_offline_mode(False)
        else:
            connection.resolve()

    def set_wide(self, wide):
        """Switcher in the header on wide windows, at the bottom on phones."""
        self.header.set_title_widget(self.switcher if wide else self.title)
        self.bar.set_reveal(not wide)

    def show_view(self, index):
        if 0 <= index < len(VIEWS):
            self.stack.set_visible_child(self.views[VIEWS[index][0]])

    def show_search(self):
        """The Search view with its entry focused (Ctrl+F)."""
        self.stack.set_visible_child_name("search")
        self.views["search"].entry.grab_focus()

    def _on_chosen(self, *_):
        # Typing is the Search view's only purpose; back to results already
        # found, the on-screen keyboard would cover them (Ctrl+F still
        # focuses the entry).
        view = self.views["search"]
        if self.stack.get_visible_child() is view and not view.entry.get_text():
            view.entry.grab_focus()

    def _on_view(self, *_):
        view = self.stack.get_visible_child()
        if view is not None and not view.loaded:
            view.load()
        self.sort_button.set_visible(view is self.views["albums"] and not view.phone)

    def _on_sort(self, action, value):
        action.set_state(value)
        self.views["albums"].set_sort(value.unpack())

    def phone_changed(self):
        """The songs on the phone changed (a scan of the music folders
        found others): the views of the phone and the search read them
        again; the server's pages get them by merge_local()."""
        for view in self.views.values():
            if view.loaded and (view.phone or view is self.views["search"]):
                view.load()

    def merge_local(self, overlay):
        """The local songs in the server's pages changed
        (nauta.local_pages): the lists take them in place."""
        for name in ("albums", "artists"):
            self.views[name].merge_local(overlay)

    def server_changed(self):
        """The server has other music (it scanned an upload): the lists of
        its albums and artists read it again."""
        for name in ("albums", "artists"):
            view = self.views[name]
            if view.loaded and not view.phone:
                view.load()

    def refresh(self):
        """Refresh Library: every view reads its source again."""
        for view in self.views.values():
            if view.loaded:
                view.load()

    def phone_scanned(self):
        """A scan of the music folders is over, or one began for another
        folder. Without a server and without songs, the views say which."""
        if self.serverless and not self.window.local.has_songs():
            self.phone_changed()

    def playlists_changed(self):
        """Load the playlists again (one was made, changed or deleted)."""
        view = self.views["playlists"]
        if view.loaded:
            view.load()

    def _on_state(self, conn, *_):
        self.title.set_subtitle(route_label(conn))
        # While a route is searched for, the views and the toggle stay
        # with the source they show.
        offline = self._phone if conn.state == CONNECTING else conn.state == OFFLINE
        self._banner(conn)
        # Offline, the views show the phone and the toggle says so.
        self._syncing = True
        self.downloaded.set_sensitive(not offline)
        self.downloaded.set_active(True if offline else self._wanted)
        self._syncing = False
        if conn.state == CONNECTING:
            return
        if offline != self._phone:
            # The source changed: server pages and phone pages differ.
            self._phone = offline
            for view in self.views.values():
                view.only_downloaded = self.downloaded.get_active()
                if view.loaded:
                    view.load()
            self._on_view()
        elif not offline:
            for view in self.views.values():
                if view.loaded and view.get_visible_child_name() == "error":
                    view.load()

    def _banner(self, conn):
        if self.serverless:
            return
        manager = self.window.offline
        self.folder_banner.set_revealed(
            manager is not None and manager.folder_problem() is not None)
        offline = conn.state == OFFLINE
        downloads = self.window.reader.has_downloads()
        if offline and conn.quiet:
            self.banner.set_title("Offline Mode · Playing downloads" if downloads
                                  else "Offline Mode is on")
            self.banner.set_button_label("Go Online")
        elif offline:
            self.banner.set_title("Offline · Playing downloads" if downloads
                                  else str(conn.error or "Can't reach the server"))
            self.banner.set_button_label("Try Again")
        self.banner.set_revealed(offline)
