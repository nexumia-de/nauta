"""The uploads in the list of downloads and uploads (docs/uploads.md):
one row per album with its progress, pause, retry and reason."""
from nauta import text, uploads
from nauta.transfer_row import group, icon_button, transfer_row


def status_text(manager, batch):
    """What the uploads of one album are doing."""
    count = f"{batch.done} of {batch.total} songs"
    if batch.state == uploads.SENT:
        return f"{text.songs(batch.total)} uploaded, waiting for the server's scan"
    if batch.state == uploads.FAILING:
        return f"{batch.reason or 'Some songs can’t be uploaded'} ({count})"
    if batch.state == uploads.PAUSE:
        return f"Paused, {count}"
    if batch.state == uploads.WAITING:
        return f"{manager.waiting_for}, {count}"
    if batch.reason:
        return f"Trying again soon: {batch.reason} ({count})"
    return f"Uploading, {count}"


def upload_group(dialog, manager, batches):
    """(the group, {folder: progress bar}) for `batches`; `dialog` shows
    the toasts."""
    rows, bars = [], {}
    for batch in sorted(batches, key=lambda b: b.name.lower()):
        row = _row(dialog, manager, batch)
        rows.append(row)
        if batch.state != uploads.SENT:
            bars[batch.folder] = row.bar
    return group("Uploads", rows), bars


def show_progress(manager, bars):
    """Move the bars on without building the list again: a button must
    not go away under the finger."""
    for batch in manager.batches():
        if batch.folder in bars:
            bars[batch.folder].set_fraction(batch.fraction)


def _row(dialog, manager, batch):
    buttons = []
    if batch.state == uploads.FAILING or batch.reason:
        buttons.append(icon_button("view-refresh-symbolic", "Try Again",
                                   lambda *_: manager.retry(batch)))
    elif batch.state == uploads.PAUSE:
        buttons.append(icon_button("media-playback-start-symbolic", "Resume",
                                   lambda *_: manager.retry(batch)))
    elif batch.state != uploads.SENT:
        buttons.append(icon_button("media-playback-pause-symbolic", "Pause",
                                   lambda *_: manager.pause(batch)))
    sent = batch.state == uploads.SENT
    buttons.append(icon_button(
        "window-close-symbolic", "Remove from This List" if sent else "Cancel Upload",
        lambda *_: _cancel(dialog, manager, batch)))
    return transfer_row(batch.name, status_text(manager, batch), buttons,
                        None if sent else batch.fraction)


def _cancel(dialog, manager, batch):
    from nauta.offline_preferences import undoable
    cancelled = manager.cancel(batch)
    undoable(dialog, "Removed from the list" if batch.state == uploads.SENT
             else "Upload canceled",
             lambda: manager.undo(cancelled), lambda: None)
