"""The main page: Albums, Artists, Playlists and Search in a view stack, with the
view switcher in the header on wide windows and at the bottom on phones,
the Downloaded toggle and the offline banner (docs/offline.md)."""
from gi.repository import Adw, Gio, GLib, Gtk
from phosh_toolkit import route
from phosh_toolkit.router import CONNECTING, OFFLINE

from nauta import NAME
from nauta.library import SORTS, AlbumsView, ArtistsView, PlaylistsView
from nauta.search_view import SearchView

VIEWS = (("albums", "Albums", "media-optical-cd-audio-symbolic"),
         ("artists", "Artists", "system-users-symbolic"),
         ("playlists", "Playlists", "view-list-bullet-symbolic"),
         # In the bottom bar on phones, within the thumb's reach (issue #70).
         ("search", "Search", "system-search-symbolic"))


def route_label(conn):
    return {route.LOCAL: "Home network", route.REMOTE: "Remote",
            CONNECTING: "Connecting…", OFFLINE: "Offline"}.get(conn.state, "")



class MainPage(Adw.NavigationPage):
    def __init__(self, window):
        super().__init__(title=window.app_name, tag="main")
        self.window = window
        self.stack = Adw.ViewStack(vexpand=True)
        self.views = {}
        for name, title, icon, cls in zip(
                [v[0] for v in VIEWS], [v[1] for v in VIEWS],
                [v[2] for v in VIEWS], (AlbumsView, ArtistsView, PlaylistsView, SearchView)):
            view = cls(window)
            self.views[name] = view
            self.stack.add_titled_with_icon(view, name, title, icon)
        self.stack.connect("notify::visible-child", self._on_view)
        self.stack.connect("notify::visible-child", self._on_chosen)

        header = Adw.HeaderBar()
        self.switcher = Adw.ViewSwitcher(stack=self.stack,
                                         policy=Adw.ViewSwitcherPolicy.WIDE)
        self.title = Adw.WindowTitle(title=window.app_name)
        header.set_title_widget(self.title)
        # Only what is on the phone; always on while offline.
        self.downloaded = Gtk.ToggleButton(icon_name="folder-download-symbolic")
        self.downloaded.connect("toggled", self._on_downloaded)
        header.pack_start(self.downloaded)
        menu = Gio.Menu()
        menu.append("Offline Mode", "app.offline-mode")
        menu.append("Find New Music", "app.find-music")
        menu.append("Preferences", "app.preferences")
        menu.append("Report a Problem…", "app.report-problem")
        menu.append(f"About {NAME}", "app.about")
        # Closing the window keeps the music playing; this ends both.
        menu.append("Quit", "app.quit")
        header.pack_end(Gtk.MenuButton(icon_name="open-menu-symbolic",
                                       menu_model=menu, tooltip_text="Main Menu",
                                       primary=True))
        # The Albums view's order, shown with that view only.
        self.sort_action = Gio.SimpleAction.new_stateful(
            "album-sort", GLib.VariantType("s"),
            GLib.Variant("s", self.views["albums"].sort))
        self.sort_action.connect("change-state", self._on_sort)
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
        self.banner.connect("button-clicked", self._on_banner)
        self.bar = Adw.ViewSwitcherBar(stack=self.stack, reveal=True)

        toolbar = Adw.ToolbarView(content=self.stack)
        toolbar.add_top_bar(header)
        toolbar.add_top_bar(self.banner)
        toolbar.add_bottom_bar(self.bar)
        self.set_child(toolbar)
        self.header = header
        self._phone = False
        self._wanted = False        # the Downloaded toggle as the user left it
        self._syncing = False
        window.connection.connect("state-changed", self._on_state)
        if window.offline is not None:
            window.offline.connect("changed", lambda o: self._banner(window.connection))
        self._on_state(window.connection)
        self._on_view()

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
            self.stack.set_visible_child_name(VIEWS[index][0])

    def show_search(self):
        """The Search view with its entry focused (Ctrl+F)."""
        self.stack.set_visible_child_name("search")
        self.views["search"].entry.grab_focus()

    def _on_chosen(self, *_):
        # Typing is the Search view's only purpose.
        if self.stack.get_visible_child_name() == "search":
            self.views["search"].entry.grab_focus()

    def _on_view(self, *_):
        view = self.stack.get_visible_child()
        if view is not None and not view.loaded:
            view.load()
        self.sort_button.set_visible(view is self.views["albums"] and not view.phone)

    def _on_sort(self, action, value):
        action.set_state(value)
        self.views["albums"].set_sort(value.unpack())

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
        label = "Downloads only while offline" if offline else "Downloaded Only"
        self.downloaded.set_tooltip_text(label)
        self.downloaded.update_property([Gtk.AccessibleProperty.LABEL], [label])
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
