"""Drag a song row by its handle to another place (docs/library.md):
the other rows make room while the finger moves, the list scrolls near
the top or bottom edge, and on_moved(index, to) runs once when the
finger is lifted. Only the handle starts a drag, so the list still
scrolls and the row's swipe and menu keep working."""
from gi.repository import Graphene, Gtk

# Distance from the scrolled area's top or bottom edge, in pixels, where
# the list scrolls while a row is dragged.
EDGE = 56
# Scroll step per frame right at the edge; less further in.
SPEED = 18


class Reorder:
    """The drag handles of the rows of one Gtk.ListBox, `list`, which
    holds only song rows. on_moved(index, to) is called after the rows
    moved, by a drag or by move(); on_end(moved) after every drag."""

    def __init__(self, on_moved, on_end=None):
        self._list = lambda: None
        self.on_moved = on_moved
        self.on_end = on_end
        self.row = None         # the row being dragged
        self._gesture = None    # the handle's gesture that drags it
        self._start = 0         # its index when the drag began
        self._scroller = None
        self._point = None      # the finger in the scroller's coordinates
        self._tick = 0

    @property
    def list(self):
        return self._list()

    @list.setter
    def list(self, box):
        # Weakly: the handlers of its rows hold this object. The widget,
        # not its Python object, which may go while the list is shown
        # (PyGObject 3.56, #247).
        self._list = box.weak_ref()

    def handle(self, row):
        """The handle that drags `row`: a 44×44 px target."""
        image = Gtk.Image(icon_name="list-drag-handle-symbolic",
                          tooltip_text="Drag to Move")
        image.set_size_request(44, 44)
        image.set_cursor_from_name("grab")
        image.add_css_class("dimmed")
        image.update_property([Gtk.AccessibleProperty.LABEL], ["Drag to Move"])
        drag = Gtk.GestureDrag()
        ref = row.weak_ref()        # which holds the handle
        drag.connect("drag-begin", lambda g, x, y: self.begin(g, ref()))
        # Only the finger that started the drag moves the row; a second
        # finger on another handle does nothing.
        drag.connect("drag-update", lambda g, dx, dy: g is self._gesture
                     and self._on_update(g, g.get_widget(), dx, dy))
        drag.connect("drag-end", lambda g, dx, dy: g is self._gesture
                     and self.end())
        drag.connect("cancel", lambda g, sequence: g is self._gesture
                     and self.end(cancelled=True))
        image.add_controller(drag)
        return image

    def move(self, index, to):
        """Move the row at `index` to `to` (the menu's Move Up…)."""
        row = self.list.get_row_at_index(index)
        if row is None or not 0 <= to < self._count() or index == to:
            return
        self._place(row, to)
        self._moved(index, to)

    # --- the drag -------------------------------------------------------

    def begin(self, gesture, row):
        # Claimed at once: the scrolled window, the swipe, the long press
        # and the list's click give up this touch.
        if gesture is not None:
            gesture.set_state(Gtk.EventSequenceState.CLAIMED)
            if self.row is not None:
                return      # another finger drags already
        self.end(cancelled=True)
        self._gesture = gesture
        self.row = row
        self._start = row.get_index()
        self._scroller = self.list.get_ancestor(Gtk.ScrolledWindow)
        self._point = None
        row.add_css_class("nauta-dragging")
        # Rows move once per frame, after the last frame's layout, so
        # the rows' places are never stale.
        self._tick = self.list.add_tick_callback(lambda w, clock: self.step() or True)

    def point(self, widget, x, y):
        """The finger is at (x, y) of `widget`."""
        if self._scroller is None:
            return
        ok, point = widget.compute_point(self._scroller, Graphene.Point().init(x, y))
        if ok:
            self._point = point

    def step(self):
        """One frame: the dragged row goes where the finger is; near an
        edge the list scrolls."""
        if self.row is not None and self.row.get_parent() is not self.list:
            self.end(cancelled=True)    # the list was filled again
        if self.row is None or self._point is None:
            return
        ok, at = self._scroller.compute_point(self.list, self._point)
        if ok:
            self._place(self.row, self._index_at(at.y))
        height = self._scroller.get_height()
        y = self._point.y
        if y < EDGE:
            speed = -SPEED * (EDGE - max(y, 0)) / EDGE
        elif y > height - EDGE:
            speed = SPEED * (min(y, height) - (height - EDGE)) / EDGE
        else:
            return
        adjustment = self._scroller.get_vadjustment()
        adjustment.set_value(adjustment.get_value() + speed)

    def end(self, cancelled=False):
        """The finger is lifted: one on_moved() if the row moved, then
        on_end(moved)."""
        row, self.row = self.row, None
        self._gesture = None
        box, tick, self._tick = self.list, self._tick, 0
        if box is None:
            return      # the page was closed during the drag
        if tick:
            box.remove_tick_callback(tick)
        if row is None:
            return
        row.remove_css_class("nauta-dragging")
        moved = False
        # Not in the list any more: the list was filled again meanwhile.
        if row.get_parent() is self.list:
            to = row.get_index()
            if cancelled:
                self._place(row, self._start)
            elif to != self._start:
                self._moved(self._start, to)
                moved = True
        if self.on_end:
            self.on_end(moved)

    # --- helpers --------------------------------------------------------

    def _on_update(self, gesture, image, dx, dy):
        # The gesture reports points in the handle's coordinates of each
        # event, so start + offset is where the finger is now, also after
        # the row or the list moved.
        ok, x, y = gesture.get_start_point()
        if ok:
            self.point(image, x + dx, y + dy)

    def _count(self):
        n = 0
        while self.list.get_row_at_index(n) is not None:
            n += 1
        return n

    def _index_at(self, y):
        row = self.list.get_row_at_y(int(y))
        if row is not None:
            return row.get_index()
        return 0 if y < 0 else self._count() - 1

    def _place(self, row, to):
        """Put `row` at index `to` by moving its neighbours, so a dragged
        row stays in the list and keeps its touch."""
        while (at := row.get_index()) != to:
            other = self.list.get_row_at_index(at + 1 if to > at else at - 1)
            self.list.remove(other)
            self.list.insert(other, at)

    def _moved(self, index, to):
        # The rows' menus and swipe act on the row's current place.
        n = 0
        while (row := self.list.get_row_at_index(n)) is not None:
            row.index = n
            n += 1
        self.on_moved(index, to)
