"""Keeps the lists in place when the layout changes between narrow and
wide, as when the phone is rotated (docs/design.md)."""
from gi.repository import GLib, Gtk

# Frames until libadwaita shows the content again and has moved the focus.
FRAMES = 3


class LayoutFocus:
    """AdwBreakpointBin hides the window's content for one frame when a
    breakpoint applies. GTK then gives the lost focus to the next widget
    in the tab order; when that is in a list, the list scrolls to it, away
    from where the user was (#168). So nothing in the content takes the
    focus until it is shown again. Only a text field gets it back, for the
    on-screen keyboard to stay."""

    def __init__(self, content):
        self.content = content
        self._tick = 0
        self._text = None

    def hold(self):
        """The breakpoint applies or unapplies now."""
        content = self.content
        if not content.get_root().get_mapped():
            return      # the first layout: nothing is hidden
        if self._tick:
            content.remove_tick_callback(self._tick)
        else:
            focus = content.get_root().get_focus()
            self._text = focus if isinstance(focus, Gtk.Text) and \
                focus.is_ancestor(content) else None
            content.set_can_focus(False)
        self._left = FRAMES
        self._tick = content.add_tick_callback(self._on_frame)

    def _on_frame(self, content, _clock):
        self._left -= 1
        if self._left:
            return GLib.SOURCE_CONTINUE
        self._tick = 0
        root = content.get_root()
        focus = root.get_focus()
        if focus is not None and focus.is_ancestor(content):
            root.set_focus(None)
        content.set_can_focus(True)
        text, self._text = self._text, None
        if text is not None and text.get_mapped():
            text.grab_focus_without_selecting()
        return GLib.SOURCE_REMOVE
