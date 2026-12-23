"""Frees closed pages and dialogs (docs/closed-pages.md, #180).

A button's handler that refers to its page keeps the page alive for good:
the button's parent widget holds the button too, and Python's cycle
collector follows a widget's handlers only while nobody but Python holds
it. Two things break these cycles:

- a page or dialog lets go of its content once it is closed (follow(),
  replace()), so GTK frees the content and the handlers with it;
- a widget inside a page whose own children call it (a song row, the
  queue) gives them weak handlers (weakly())."""
import weakref

from gi.repository import Adw, GLib, Gtk

# Milliseconds between two looks at a page that waits for an answer.
AGAIN = 500


def weakly(method):
    """A handler that calls the bound `method` while its object lives."""
    ref = weakref.WeakMethod(method)

    def call(*args):
        alive = ref()
        return alive(*args) if alive is not None else None
    return call


def closed(widget):
    """Whether `widget` let go of its content: a late answer has nothing
    to fill any more."""
    return getattr(widget, "_closed", False)


def follow(window, nav):
    """From now on free the pages popped off `nav` and the closed dialogs
    of `window`."""
    nav.connect("popped", lambda nav, page: when_out(page))
    dialogs = window.get_dialogs()

    def changed(dialogs, position, removed, added):
        for dialog in list(dialogs)[position:position + added]:
            dialog.connect("closed", when_out)
    dialogs.connect("items-changed", changed)
    return dialogs      # to be kept: the signal ends with the list


def replace(nav, pages):
    """nav.replace(), then free the pages that were on it."""
    old = [page for page in nav.get_navigation_stack() if page not in pages]
    nav.replace(pages)
    for page in old:
        when_out(page)


def when_out(widget):
    """Free `widget`, which is closing, once it has no parent: it is still
    drawn while it slides out. Not within the signal, and at default
    priority: an idle source never runs while something keeps drawing."""
    def look(*_):
        if widget.get_parent() is None and handlers:
            widget.disconnect(handlers.pop())
            GLib.idle_add(_free, widget, priority=GLib.PRIORITY_DEFAULT)
    if type(widget) not in (Adw.Dialog, Adw.AlertDialog) \
            and not type(widget).__module__.startswith("nauta."):
        return      # its late answers may not know closed()
    handlers = [widget.connect("notify::parent", look)]
    look()


def _free(widget):
    if widget.get_parent() is not None:
        return GLib.SOURCE_REMOVE       # shown again
    if getattr(widget, "waiting", False):
        # The answer still reads its fields (the address to save).
        if isinstance(widget, Adw.PreferencesDialog):
            # But nobody can sign in on the proxy's login page any more;
            # taken away, it answers.
            widget.pop_subpage()
        GLib.timeout_add(AGAIN, _free, widget)
        return GLib.SOURCE_REMOVE
    let_go(widget)
    return GLib.SOURCE_REMOVE


def let_go(widget):
    """Take the content out of a page or dialog that nobody sees."""
    if closed(widget):
        return
    widget._closed = True
    inner = _inside(widget)
    for controller in list(widget.observe_controllers()):
        widget.remove_controller(controller)
    if isinstance(widget, Adw.PreferencesDialog):
        for page in inner:
            # Not libadwaita's own page for its search results.
            if isinstance(page, Adw.PreferencesPage) \
                    and page.get_ancestor(Adw.ViewStack) is not None:
                widget.remove(page)
            elif type(page).__module__.startswith("nauta.") \
                    and isinstance(page, Adw.NavigationPage):
                widget.pop_subpage()
                let_go(page)
    elif isinstance(widget, Adw.AlertDialog):
        widget.set_extra_child(None)
    else:
        widget.set_child(None)
    for name, value in list(vars(widget).items()):
        parts = value.values() if isinstance(value, dict) else \
            value if isinstance(value, (list, tuple)) else (value,)
        if any(isinstance(part, Gtk.Widget) and part in inner for part in parts):
            delattr(widget, name)


def _inside(widget):
    """All widgets in `widget`."""
    found = [widget]
    for parent in found:        # grows
        child = parent.get_first_child()
        while child is not None:
            found.append(child)
            child = child.get_next_sibling()
    return found[1:]
