"""Upload to Server in the menus and in Preferences (docs/uploads.md):
offering the songs only on this phone, asking the server which of them it
lacks, and the way to the upload folder's settings."""

from gi.repository import Adw, GLib, Gtk
from phosh_toolkit import route, upload_form

from nauta import local_online, local_pages, text, upload_login
from nauta.offline_button import follow
from nauta.offline_list import DownloadedPage
from nauta.uploads import Uploads
from nauta.widgets import button_row


def attach(window):
    """The Uploads of the signed-in account; None without a server."""
    if window.connection.serverless:
        return None

    def scanned():
        """The server scanned its folder: its lists are read again, which
        finds the uploaded songs (Online.hand_over)."""
        if window.uploads is not uploads or window.main is None:
            return
        window.local_online.forget()
        window.main.server_changed()
        local_pages.scanned(window)
    uploads = Uploads(window.connection, window.offline, window.local,
                      window.offline.root, scanned)
    uploads.connect("problem", lambda u, message: window.toast(message))
    return uploads


def menu_item(window, songs):
    """(label, callback) that uploads those of `songs` that are only on
    this phone, or None when there are none."""
    if window.uploads is None:
        return None
    offered = window.uploads.offered(songs)
    if not offered:
        return None
    label = "Upload to Server" if len(offered) == len(songs) else \
        f"Upload {text.songs(len(offered))} to Server"
    return label, lambda: start(window, offered)


def start(window, songs, say=None, done=lambda: None):
    """Queue the local `songs` the server lacks. `say(toast)` shows what
    came of it (default: the window), then done()."""
    say = say or window.toasts.add_toast
    uploads, online = window.uploads, window.local_online
    if not uploads.configured:
        say(_set_up_toast(window))
        done()
        return
    api = window.connection.api

    def work():
        try:
            answer = online.absent(api, songs), None
        except Exception as error:  # noqa: BLE001 - shown to the user
            answer = [], error
        GLib.idle_add(answered, *answer, priority=GLib.PRIORITY_DEFAULT)

    def answered(missing, error):
        if window.uploads is uploads:       # still signed in
            say(Adw.Toast(title=GLib.markup_escape_text(
                _queue(uploads, missing) if error is None
                else f"Can't upload: {error}")))
            done()
        return GLib.SOURCE_REMOVE
    # One call for each album the server has a part of.
    local_online.in_thread(work)


def _queue(uploads, songs):
    """Queue the songs; what the toast says."""
    count = uploads.add(songs)
    if uploads.uploader.blocked is not None:
        uploads.resume_unpaused()       # the user asked: try again
    if not count:
        return "Already on the server"
    if not uploads.uploader.allowed:
        return f"{uploads.waiting_for} to upload {text.songs(count)}"
    return f"Uploading {text.songs(count)}"


def _set_up_toast(window):
    toast = Adw.Toast(title="No upload folder yet", button_label="Set Up",
                      timeout=10)

    def set_up(_toast):
        from nauta.preferences import PreferencesDialog
        dialog = PreferencesDialog(window)
        dialog.show_connection()
        dialog.present(window)
    toast.connect("button-clicked", set_up)
    return toast


# --- Preferences ---------------------------------------------------------------

def folder_form(window, account):
    """The upload folder on the Connection page."""
    return upload_form.UploadForm(
        account, upload_login.of(account), lambda: window.connection.api.http,
        description="A WebDAV folder on your server, inside Navidrome's music "
                    "folder. Songs only on this phone can be copied there.")


def valid(form):
    """Whether the form's address can be saved; else it says why."""
    try:
        form.values()
    except route.AddressError as error:
        form.message.show(str(error), form.address)
        return False
    return True


def upload_all_group(dialog, window):
    """Upload All Local-Only Songs and the state of the uploads, below the
    Music Folders."""
    uploads, local = window.uploads, window.local
    group = Adw.PreferencesGroup(
        title="Upload to Server",
        description="Copies songs only on this phone to your server, so they "
                    "are in the library on every device")
    group.set_up = button_row("Set Up Uploads…", "network-server-symbolic")
    group.set_up.connect("activated", lambda *_: dialog.show_connection())
    group.upload = button_row("Upload All Local-Only Songs", "send-to-symbolic")
    group.state = Adw.ActionRow(title="Uploads", activatable=True)
    group.state.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
    group.state.connect("activated", lambda *_: dialog.push_subpage(
        DownloadedPage(dialog, window)))
    group.asking = False
    for row in (group.set_up, group.upload, group.state):
        group.add(row)

    def update(widget):
        widget.set_up.set_visible(not uploads.configured)
        widget.upload.set_visible(uploads.configured)
        widget.upload.set_sensitive(local.has_songs() and not widget.asking)
        found = uploads.batches()
        done, total = sum(b.done for b in found), sum(b.total for b in found)
        widget.state.set_visible(bool(found))
        widget.state.set_subtitle(f"{done} of {text.songs(total)} on the server")

    # The group holds the row that calls this. Not Python's weakref
    # (nauta.widgets._add_actions).
    ref = group.weak_ref()

    def upload(*_):
        group = ref()
        songs = uploads.offered(list(local.songs.values()))
        group.asking = True
        update(group)

        def done():
            group.asking = False
            update(group)
        start(window, songs, dialog.add_toast, done)
    group.upload.connect("activated", upload)
    follow(uploads, group, update)
    update(group)
    return group
