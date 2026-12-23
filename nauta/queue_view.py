"""The queue on Now Playing (docs/playback.md): what comes next, with
each song's menu (remove, move), the handle that drags a song to
another place (nauta.reorder) and the swipe that removes it; "Clear"
empties what comes next, with Undo in its toast."""
from gi.repository import Gtk, Pango
from phosh_toolkit.widgets import weakly

from nauta import actions, reorder, widgets


class QueueView(Gtk.Box):
    def __init__(self, window):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=12,
                         margin_top=24)
        self.window = window
        self.player = player = window.player
        head = Gtk.Box(spacing=6)
        self.title = Gtk.Label(label="Next Up", xalign=0, hexpand=True,
                               ellipsize=Pango.EllipsizeMode.END)
        self.title.add_css_class("title-4")
        head.append(self.title)
        self.clear = Gtk.Button(label="Clear", valign=Gtk.Align.CENTER,
                                tooltip_text="Remove the songs that come next")
        self.clear.add_css_class("flat")
        self.clear.connect("clicked", weakly(self._clear))
        head.append(self.clear)
        self.append(head)
        self.list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.list.add_css_class("boxed-list")
        self.list.connect("row-activated", lambda b, row: player.play_index(
            player.index + 1 + row.get_index()))
        self.append(self.list)
        # The rows hold these: weakly, or the view would hold itself.
        move, remove = weakly(self._move), weakly(self._remove)
        self.actions = actions.SongActions(
            window,
            extras=[("Remove from Queue", remove),
                    ("Move to Top", lambda i: move(i, 0)),
                    ("Move Up", lambda i: move(i, i - 1)),
                    ("Move Down", lambda i: move(i, i + 1)),
                    ("Move to Bottom",
                     lambda i: move(i, len(player.upcoming) - 1))],
            swipe=("list-remove-symbolic", "Remove from Queue",
                   lambda song, i: remove(i)),
            show_queue=False)
        self.reorder = reorder.Reorder(move)
        self.reorder.list = self.list
        self.fill()

    def fill(self):
        """Rebuild the rows from the player's queue."""
        while (row := self.list.get_row_at_index(0)) is not None:
            self.list.remove(row)
        upcoming = self.player.upcoming
        for i, song in enumerate(upcoming):
            self.list.append(widgets.song_row(
                song, str(i + 1), covers=self.window.covers, actions=self.actions,
                index=i, reorder=self.reorder))
        self.set_visible(bool(upcoming))

    def _clear(self, *_):
        removed = self.player.clear_upcoming()
        if removed:
            # Undo puts them back after the song that plays then.
            self.window.toast("Cleared Next Up",
                              undo=lambda: self.player.play_next(removed))

    def _queue_index(self, i):
        return self.player.index + 1 + i

    def _remove(self, i):
        self.player.remove(self._queue_index(i))

    def _move(self, i, to):
        """Move song i of Next Up to place `to` (menu or drag); the rows
        are filled again from the player."""
        if 0 <= to < len(self.player.upcoming):
            self.player.move(self._queue_index(i), self._queue_index(to))
