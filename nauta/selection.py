"""Several songs of a list handled together (docs/library.md#selection):
"Select Songs" in a song's menu opens the list again as a page with check
buttons, the count in the header and the actions in a bottom bar. A page
of its own, so back and the swipe back leave the selection, and the list
below stays as it is while it loads again."""
from gi.repository import Adw, Gio, GLib, Gtk, Pango

from nauta import actions, playlist_edit
from nauta.pages import page


def _bar_button(icon, caption, tooltip, callback):
    """An icon with its caption below: a touch screen shows no tooltip."""
    content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3,
                      valign=Gtk.Align.CENTER)
    content.append(Gtk.Image(icon_name=icon))
    label = Gtk.Label(label=caption, ellipsize=Pango.EllipsizeMode.END)
    label.add_css_class("caption")
    content.append(label)
    button = Gtk.Button(child=content, tooltip_text=tooltip)
    button.set_size_request(-1, 48)
    button.add_css_class("flat")
    button.update_property([Gtk.AccessibleProperty.LABEL], [tooltip])
    button.connect("clicked", lambda b: callback())
    return button


class SelectionPage(Adw.NavigationPage):
    """The songs of the list of `song_actions` (nauta.actions.SongActions)
    as they are now; the one at `index` is selected and scrolled to."""

    def __init__(self, song_actions, index=None):
        super().__init__(title="Select Songs")
        self.actions, self.window = song_actions, song_actions.window
        # A copy: the playlist page changes its list in place. Songs are
        # known by their place, a playlist may have one twice.
        self.songs = list(song_actions.songs)
        self.selected = set()
        self.list = song_actions.rows(self.songs, self.toggle)
        self.list.set_valign(Gtk.Align.START)
        view = Adw.ToolbarView(content=page(self.list))
        header = Adw.HeaderBar()
        # An icon: a label beside the window buttons leaves the count no
        # room at 360 px.
        self.all = Gtk.ToggleButton(icon_name="edit-select-all-symbolic")
        self.all.connect("clicked", lambda b: self.toggle_all())
        header.pack_end(self.all)
        view.add_top_bar(header)
        self.play_next = _bar_button(
            "media-playlist-consecutive-symbolic", "Play Next", "Play Next",
            lambda: self._finish(song_actions.play_next))
        self.queue = _bar_button(
            "list-add-symbolic", "Queue", "Add to Queue",
            lambda: self._finish(song_actions.add_to_queue))
        self.playlist = _bar_button(
            "view-list-bullet-symbolic", "Playlist", "Add to Playlist…",
            self._add_to_playlist)
        self.more = _bar_button(
            "view-more-symbolic", "More", "More", lambda: actions.popup(
                self.more, *self.more_menu(), position=Gtk.PositionType.TOP))
        self.buttons = (self.play_next, self.queue, self.playlist, self.more)
        bar = Gtk.Box(homogeneous=True, spacing=6, margin_start=6, margin_end=6)
        for button in self.buttons:
            bar.append(button)
        view.add_bottom_bar(Adw.Clamp(child=bar, maximum_size=600))
        self.set_child(view)
        # Before the list, which has a Ctrl+A of its own that takes the key
        # and does nothing here while a song has the focus.
        keys = Gtk.ShortcutController(
            propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.add_shortcut(Gtk.Shortcut.new(
            Gtk.ShortcutTrigger.parse_string("<Control>a"),
            Gtk.CallbackAction.new(lambda *_: self.select_all() or True)))
        self.add_controller(keys)
        self._start = None if index is None else self.list.get_row_at_index(index)
        if index is not None:
            self.toggle(index)
        else:
            self._update()
        self.connect("map", self._on_map)

    def _on_map(self, *_):
        """Focus the first selected row, which scrolls to it; once its
        place is known."""
        row, self._start = self._start, None
        if row is not None:
            GLib.idle_add(lambda: row.grab_focus() and False)

    # --- what is selected ----------------------------------------------

    def toggle(self, index):
        self.selected ^= {index}
        self._show(index)
        self._update()

    def select_all(self):
        self._select(set(range(len(self.songs))))

    def toggle_all(self):
        if len(self.selected) == len(self.songs):
            self._select(set())
        else:
            self.select_all()

    def _select(self, wanted):
        changed, self.selected = self.selected ^ wanted, wanted
        for index in changed:
            self._show(index)
        self._update()

    def _show(self, index):
        row, on = self.list.get_row_at_index(index), index in self.selected
        row.check.set_active(on)
        row.update_state([Gtk.AccessibleState.SELECTED], [int(on)])

    def _update(self):
        count = len(self.selected)
        self.set_title(f"{count} Selected" if count else "Select Songs")
        everything = count == len(self.songs)
        label = "Select None" if everything else "Select All"
        self.all.set_active(everything)
        self.all.set_tooltip_text(label)
        self.all.update_property([Gtk.AccessibleProperty.LABEL], [label])
        for button in self.buttons:
            button.set_sensitive(count > 0)

    @property
    def chosen(self):
        """The selected songs in the order of the list."""
        return [self.songs[i] for i in sorted(self.selected)]

    # --- what is done with them ----------------------------------------

    def _finish(self, act):
        """Leave the selection, then act(songs): the list below is the
        visible page again and loads what changed."""
        songs = self.chosen
        self._leave()
        act(songs)

    def _leave(self):
        if self.window.nav.get_visible_page() is self:
            self.window.nav.pop()

    def _add_to_playlist(self):
        # Closing the dialog without a choice keeps the selection.
        playlist_edit.choose_playlist(self.window, self.chosen, self._leave)

    def more_menu(self):
        """(Gio.Menu, action group) of what does not fit the bar."""
        window, songs, helper = self.window, self.chosen, self.actions
        menu, mine, callbacks = Gio.Menu(), Gio.Menu(), {}
        liked = [window.favourites.liked(s) for s in songs]
        # Both when some are liked and some are not.
        for name, label, wanted in (("like", "Add to Liked Songs", True),
                                    ("unlike", "Remove from Liked Songs", False)):
            if (not wanted) in liked:
                mine.append(label, f"item.{name}")
                callbacks[name] = lambda w=wanted: self._finish(
                    lambda songs: helper.like_songs(songs, w))
        actions.add_upload(window, songs, mine, callbacks)
        if "upload" in callbacks:
            upload = callbacks["upload"]
            callbacks["upload"] = lambda: self._finish(lambda songs: upload())
        menu.append_section(None, mine)
        if helper.remove is not None:
            remove = Gio.Menu()
            remove.append("Remove from Playlist", "item.remove")
            indexes = sorted(self.selected)
            callbacks["remove"] = lambda: self._finish(
                lambda songs: helper.remove(self.songs, indexes))
            menu.append_section(None, remove)
        return menu, actions.action_group(callbacks, window, ("upload",))
