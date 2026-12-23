"""A QR code on screen (nauta/qr.py makes it)."""
from gi.repository import Gdk, Graphene, Gsk, Gtk

from nauta import qr

# Pixels of a module, and the light margin in modules that cameras need.
MODULE = 6
MARGIN = 4
RADIUS = 12


def _colour(text):
    colour = Gdk.RGBA()
    colour.parse(text)
    return colour


class QrView(Gtk.Widget):
    """Dark on light in the dark style too: not every camera app reads
    an inverted code."""

    def __init__(self, text, label):
        super().__init__(accessible_role=Gtk.AccessibleRole.IMG,
                         halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        self.update_property([Gtk.AccessibleProperty.LABEL], [label])
        self.text = text
        self.modules = qr.encode(text)
        self.side = (len(self.modules) + 2 * MARGIN) * MODULE

    def do_measure(self, orientation, for_size):
        return self.side, self.side, -1, -1

    def do_snapshot(self, snapshot):
        card = Gsk.RoundedRect()
        card.init_from_rect(Graphene.Rect().init(0, 0, self.side, self.side), RADIUS)
        snapshot.push_rounded_clip(card)
        snapshot.append_color(_colour("white"), card.bounds)
        dark = _colour("black")
        for y, row in enumerate(self.modules):
            for x, module in enumerate(row):
                if module:
                    snapshot.append_color(dark, Graphene.Rect().init(
                        (x + MARGIN) * MODULE, (y + MARGIN) * MODULE, MODULE, MODULE))
        snapshot.pop()
