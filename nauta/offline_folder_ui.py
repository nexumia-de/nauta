"""Preferences → Offline → Download Folder (docs/offline.md): the folder
row and Move Downloads with its progress."""
import weakref

from gi.repository import Adw, Gtk
from phosh_toolkit.folder_row import FolderRow

from nauta import text


def folder_group(dialog, window, manager):
    """The group with the folder row; the row is `group.row`."""
    account = window.connection.account
    group = Adw.PreferencesGroup(
        title="Download Folder",
        description="Where music kept on the phone is saved, for example on "
                    "the memory card, named by artist, album and song.")
    row = FolderRow(title="Folder", path=account.download_folder or None,
                    placeholder="In the App", choose_title="Choose Download Folder")

    # Weakly: the row is not freed yet (nexumia-de/phosh-toolkit#199).
    ref = weakref.ref(dialog)

    def changed(row):
        account.download_folder = row.path or ""
        window.connection.save()
        moved, dialog = manager.apply_folder(), ref()
        if moved and dialog is not None:
            offer_move(dialog, manager)
    row.connect("changed", changed)
    group.add(row)
    group.row = row
    return group


def offer_move(dialog, manager):
    """Songs that are finished stay where they are; offer to move them."""
    count = len(manager.movable())
    if not count:
        return
    toast = Adw.Toast(
        title=f"{text.songs(count)} stay in the old place",
        button_label="Move Downloads", timeout=10)
    toast.connect("button-clicked", lambda t: move(dialog, manager, count))
    dialog.add_toast(toast)


def move(dialog, manager, total):
    """Move the songs with a dialog that shows the progress."""
    bar = Gtk.ProgressBar(margin_top=6)
    sheet = Adw.AlertDialog(
        heading="Moving Downloads",
        body="Keep the folder available until this is done. Songs are "
             "copied first, so every one stays playable.")
    sheet.set_extra_child(bar)
    sheet.add_response("stop", "Stop")
    sheet.set_close_response("stop")
    state = {"stop": None}

    def progress(done, count):
        bar.set_fraction(done / max(1, count))

    def finished(result):
        sheet.force_close()
        if result.failed:
            message = f"{text.songs(result.moved)} moved, {result.failed} could not be"
        elif result.stopped:
            message = f"{text.songs(result.moved)} moved, the rest stays"
        else:
            message = f"{text.songs(result.moved)} moved"
        dialog.add_toast(Adw.Toast(title=message))

    state["stop"] = manager.move_downloads(progress, finished)
    sheet.connect("response", lambda s, response: state["stop"]())
    sheet.present(dialog)
