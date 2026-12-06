"""The Download switch in the header of an album, a playlist and Liked
Songs (docs/offline.md), and the "downloaded" mark of song rows."""
from gi.repository import Adw, Gtk
from phosh_toolkit.router import OFFLINE

from nauta import offline as offline_module
from nauta import offline_sync
from nauta.offline_store import ALBUM, LIKED, LIKED_ID, PLAYLIST

LABEL = "Download to This Phone"


def download_button(window, kind, item_id, fresh):
    """A button that keeps the collection on the phone, or takes it off
    again at once with an Undo toast. `fresh()` gives the collection as
    the page shows it (offline_sync.Fresh). The icon shows the state:
    nothing downloaded, working (a spinner), waiting for a network that
    is allowed, failed, downloaded."""
    button = Gtk.Button(valign=Gtk.Align.CENTER)
    button.set_size_request(44, 44)
    button.add_css_class("flat")
    button.add_css_class("circular")

    def clicked(*_):
        manager = window.offline
        if manager is None:
            return
        if manager.status(kind, item_id)[0] == offline_module.NONE:
            if window.connection.state == OFFLINE:
                window.toast("Go online to download")
                return
            manager.download(kind, item_id, fresh())
            window.toast("Downloading to this phone")
            return
        removal = manager.remove(kind, item_id)
        if removal is None:
            return
        undone = []
        toast = Adw.Toast(title="Removed from this phone", button_label="Undo")
        toast.connect("button-clicked", lambda t: (
            undone.append(True), manager.undo(removal)))
        toast.connect("dismissed", lambda t: not undone and manager.finish_removal(removal))
        window.toasts.add_toast(toast)

    button.connect("clicked", clicked)
    manager = window.offline
    if manager is None:
        button.set_sensitive(False)
        _show(button, offline_module.NONE, 0, 0)
    else:
        def update(widget):
            _show(widget, *manager.status(kind, item_id), manager.waiting_for)
        _follow(manager, button, update)
        update(button)
    return button


def _show(button, state, done, total, waiting_for=""):
    button.remove_css_class("accent")
    icon, label = "folder-download-symbolic", LABEL
    if state == offline_module.FINISHED:
        icon, label = "object-select-symbolic", "Downloaded. Remove from This Phone"
        button.add_css_class("accent")
    elif state == offline_module.WORKING:
        label = f"Downloading, {done} of {total} songs. Cancel"
    elif state == offline_module.WAITING:
        label = (f"{waiting_for}, {done} of {total} songs downloaded. "
                 "Remove from This Phone")
    elif state == offline_module.FAILING:
        icon = "dialog-warning-symbolic"
        label = (f"Some songs can't be downloaded ({done} of {total}). "
                 "Remove from This Phone")
    if state == offline_module.WORKING:
        if not isinstance(button.get_child(), Gtk.Spinner):
            button.set_child(Gtk.Spinner(spinning=True))
    else:
        button.set_icon_name(icon)
    button.set_tooltip_text(label)
    button.update_property([Gtk.AccessibleProperty.LABEL], [label])


def _follow(manager, widget, update):
    """Run update(widget) on every "changed" of the manager while the
    widget lives. Through a weak reference: a handler holding the
    widget would keep it alive, and GTK sends "destroy" only when the
    last reference goes, so every song row ever shown would stay
    connected. The handler goes at the first "changed" after."""
    ref = widget.weak_ref()

    def changed(manager):
        widget = ref()
        if widget is None:
            manager.disconnect(handler)
        else:
            update(widget)
    handler = manager.connect("changed", changed)


def album_button(window, album, songs):
    return download_button(window, ALBUM, album["id"], lambda: offline_sync.album(
        {**album, "song": songs}))


def playlist_button(window, playlist, songs):
    return download_button(window, PLAYLIST, playlist["id"],
                           lambda: offline_sync.playlist({**playlist, "entry": songs}))


def liked_button(window, found):
    return download_button(window, LIKED, LIKED_ID, lambda: offline_sync.liked(found))


def mark(window, song_id):
    """A small "downloaded" icon for a song row that follows the
    state; None before sign-in."""
    manager = window.offline
    if manager is None:
        return None
    image = Gtk.Image(icon_name="folder-download-symbolic", pixel_size=14,
                      valign=Gtk.Align.CENTER, tooltip_text="Downloaded")
    image.add_css_class("dimmed")
    image.update_property([Gtk.AccessibleProperty.LABEL], ["Downloaded"])

    def update(widget):
        widget.set_visible(manager.downloaded(song_id))
    _follow(manager, image, update)
    update(image)
    return image


def availability(window, row, song_id):
    """Grey out a song row while offline when the song is not on the
    phone: it can't be started (docs/offline.md)."""
    manager = window.offline
    if manager is None:
        return

    def update(widget):
        missing = window.connection.state == OFFLINE \
            and not manager.downloaded(song_id)
        widget.set_activatable(not missing)
        widget.set_tooltip_text("Not downloaded" if missing else None)
        if missing:
            widget.add_css_class("dimmed")
            widget.add_css_class("dim-label")
        else:
            widget.remove_css_class("dimmed")
            widget.remove_css_class("dim-label")
    _follow(manager, row, update)
    update(row)
