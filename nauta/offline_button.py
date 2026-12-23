"""The Download switch in the header of an album, a playlist and Liked
Songs (docs/offline.md), the "downloaded" mark of song rows and the
filter toggle that shows only downloaded music."""
from gi.repository import Adw, Gtk
from phosh_toolkit.router import OFFLINE

from nauta.local_library import is_local
from nauta import offline as offline_module
from nauta import offline_sync, text
from nauta.offline_store import ALBUM, LIKED, LIKED_ID, PLAYLIST
from nauta.phone_playlists import is_phone

LABEL = "Download to This Phone"
ONLY_HERE = "Only on this phone"
# The filter has its own icon: the download arrow belongs to the Download
# action and the row mark (#128).
FILTER_LABEL = "Show Downloaded Only"


def filter_toggle():
    """The header toggle of the library, Liked Songs and Search that shows
    only what is on the phone. Always on (and insensitive) while offline,
    with the same label; the offline banner says why."""
    toggle = Gtk.ToggleButton(icon_name="drive-harddisk-symbolic",
                              tooltip_text=FILTER_LABEL)
    toggle.update_property([Gtk.AccessibleProperty.LABEL], [FILTER_LABEL])
    return toggle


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
            state = manager.status(kind, item_id)
            missing = manager.missing(kind, item_id) \
                if state[0] == offline_module.FULL else 0
            _show(widget, *state, manager.waiting_for, missing)
        follow(manager, button, update)
        update(button)
    return button


def _show(button, state, done, total, waiting_for="", missing=0):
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
    elif state == offline_module.FULL:
        icon = "dialog-warning-symbolic"
        label = (f"{space_text(missing)}, {done} of {total} songs downloaded. "
                 "Remove from This Phone")
    elif state == offline_module.PAUSE:
        label = f"Paused, {done} of {total} songs. Remove from This Phone"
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


def space_text(missing):
    """What a collection that does not fit says."""
    return "Waiting for space" + (f", {text.size(missing)} missing" if missing else "")


def space_note(window, kind, item_id):
    """A line under the buttons of a collection's page that says how
    much room a download lacks; hidden otherwise."""
    note = Gtk.Label(wrap=True, justify=Gtk.Justification.CENTER, visible=False)
    note.add_css_class("caption")
    note.add_css_class("warning")
    manager = window.offline
    if manager is None:
        return note

    def update(widget):
        full = manager.status(kind, item_id)[0] == offline_module.FULL
        widget.set_visible(full)
        if full:
            widget.set_label(space_text(manager.missing(kind, item_id)) + ".")
    follow(manager, note, update)
    update(note)
    return note


def follow(manager, widget, update, signal="changed"):
    """Run update(widget) on every `signal` of the manager while the
    widget lives. Through a weak reference: a handler holding the
    widget would keep it alive, and GTK sends "destroy" only when the
    last reference goes, so every song row ever shown would stay
    connected. The handler goes at the first signal after."""
    ref = widget.weak_ref()

    def changed(manager, *_):
        widget = ref()
        if widget is None:
            manager.disconnect(handler)
        else:
            update(widget)
    handler = manager.connect(signal, changed)


def album_button(window, album, songs):
    button = download_button(window, ALBUM, album["id"], lambda: offline_sync.album(
        {**album, "song": songs}))
    # An album of files on the phone is on the phone already.
    button.set_visible(not is_local(album["id"]))
    return button


def playlist_button(window, playlist, current):
    """`current()` gives the playlist as the server has it by then."""
    button = download_button(
        window, PLAYLIST, playlist["id"],
        lambda: offline_sync.playlist(current()))
    # A playlist of the phone is on the phone already.
    button.set_visible(not is_phone(playlist["id"]))
    return button


def liked_button(window, found):
    return download_button(window, LIKED, LIKED_ID, lambda: offline_sync.liked(found))


def phone_mark():
    """The "only on this phone" icon of a playlist's row."""
    image = Gtk.Image(icon_name="phone-symbolic", pixel_size=14,
                      valign=Gtk.Align.CENTER, tooltip_text=ONLY_HERE)
    image.add_css_class("dimmed")
    image.update_property([Gtk.AccessibleProperty.LABEL], [ONLY_HERE])
    return image


def mark(window, song_id):
    """A small "on this phone" icon for a song row that follows the
    state: downloaded, or a file in a music folder; None before
    sign-in."""
    manager = window.offline
    if manager is None:
        return None
    # A song only on this phone has its own mark: other devices don't
    # see it, not even in a shared playlist (docs/local-music.md).
    only_here = is_local(song_id)
    image = Gtk.Image(icon_name="phone-symbolic" if only_here
                      else "folder-download-symbolic", pixel_size=14,
                      valign=Gtk.Align.CENTER)
    image.add_css_class("dimmed")

    def update(widget):
        here = manager.downloaded(song_id)
        widget.set_visible(here or only_here)
        if only_here:
            label = ONLY_HERE
        elif here:
            label = "Downloaded" if manager.path(song_id) else "On this phone"
        if here or only_here:
            widget.set_tooltip_text(label)
            widget.update_property([Gtk.AccessibleProperty.LABEL], [label])
    follow(manager, image, update)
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
            and not manager.playable(song_id)
        widget.set_activatable(not missing)
        widget.set_tooltip_text("Not downloaded" if missing else None)
        if missing:
            widget.add_css_class("dimmed")
        else:
            widget.remove_css_class("dimmed")
    follow(manager, row, update)
    update(row)
