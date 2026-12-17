"""Preferences → Offline (docs/offline.md): quality, networks and space
limit of the downloads, smart downloads (nauta.smart_preferences), what
they take, Remove All Downloads, and the toasts that offer Undo."""
from gi.repository import Adw, GLib, Gtk
from phosh_toolkit import download_network

from nauta import offline_quality, text
from nauta.offline_button import follow
from nauta.offline_folder_ui import folder_group
from nauta.offline_list import DownloadedPage
from nauta.play_cache_ui import cache_group
from nauta.smart_preferences import smart_group

# Seconds between two readings of the disk while downloads change.
REFRESH = 1


def undoable(dialog, message, undo, finish):
    """A toast with Undo: `undo()` when the user taps it, else
    `finish()` when it is gone (also when the dialog closes)."""
    state = {"over": False}

    def end(undone):
        if not state["over"]:
            state["over"] = True
            (undo if undone else finish)()

    toast = Adw.Toast(title=GLib.markup_escape_text(message), button_label="Undo")
    toast.connect("button-clicked", lambda t: end(True))
    toast.connect("dismissed", lambda t: end(False))
    dialog.connect("closed", lambda d: end(False))
    dialog.add_toast(toast)


def remove_with_undo(dialog, manager, removal):
    """The toast after taking one collection off the phone."""
    undoable(dialog, "Removed from this phone",
             lambda: manager.undo(removal), lambda: manager.finish_removal(removal))


def offline_page(dialog, window, first=None):
    """The page for `dialog` (nauta.preferences.PreferencesDialog), with
    the group `first` (Offline Mode) on top."""
    page = Adw.PreferencesPage(title="Offline", icon_name="drive-harddisk-symbolic")
    if first is not None:
        page.add(first)
    manager = window.offline
    if manager is None:
        return page
    connection = window.connection
    account = connection.account

    def save():
        connection.save()

    # --- quality --------------------------------------------------------
    quality = Adw.PreferencesGroup(
        title="Download Quality",
        description="For music kept on the phone, apart from the streaming "
                    "quality. Opus is a compact format that the phone "
                    "decodes with little power. The server converts it.")
    row = Adw.ComboRow(title="Quality", model=Gtk.StringList.new(
        [q.name for q in offline_quality.QUALITIES]))
    keys = [q.key for q in offline_quality.QUALITIES]
    current = offline_quality.lookup(account.download_quality)
    row.set_selected(keys.index(current.key))
    row.set_subtitle(current.hint)
    quality.add(row)
    page.quality_row = row

    def on_quality(row, pspec):
        chosen = offline_quality.QUALITIES[row.get_selected()]
        row.set_subtitle(chosen.hint)
        if chosen.key == account.download_quality:
            return
        account.download_quality = chosen.key
        save()
        other = manager.apply_quality()
        if other:
            offer_again(dialog, manager, other)
    row.connect("notify::selected", on_quality)
    page.add(quality)

    page.folder = folder_group(dialog, window, manager)
    page.add(page.folder)

    # --- networks -----------------------------------------------------------
    network = Adw.PreferencesGroup(title="Network")
    mobile = Adw.SwitchRow(
        title="Download Using Mobile Data",
        subtitle="When off, downloads wait for a network that is not "
                 "metered.",
        active=account.download_on == download_network.ANY)
    home = Adw.SwitchRow(
        title="Only at Home",
        subtitle="Download only through the local address, where the "
                 "connection is fastest.",
        active=account.download_on == download_network.HOME)
    mobile.set_sensitive(not home.get_active())

    def on_network(*_):
        if home.get_active():
            account.download_on = download_network.HOME
        elif mobile.get_active():
            account.download_on = download_network.ANY
        else:
            account.download_on = download_network.WIFI
        mobile.set_sensitive(not home.get_active())
        save()
        manager.update_network()
    for switch in (mobile, home):
        switch.connect("notify::active", on_network)
        network.add(switch)
    page.mobile_row, page.home_row = mobile, home
    page.add(network)

    page.smart = smart_group(window)
    page.add(page.smart)

    page.cache = cache_group(dialog, window, manager)
    page.add(page.cache)

    # --- space ----------------------------------------------------------------
    space = Adw.PreferencesGroup(
        title="Storage",
        description="Downloads never leave less than 500 MB of the disk free")
    limit = Adw.ComboRow(
        title="Space Limit",
        model=Gtk.StringList.new([offline_quality.limit_name(g)
                                  for g in offline_quality.LIMITS]))
    gigabytes = account.download_limit
    limit.set_selected(offline_quality.LIMITS.index(gigabytes)
                       if gigabytes in offline_quality.LIMITS else 0)

    def on_limit(row, pspec):
        account.download_limit = offline_quality.LIMITS[row.get_selected()]
        save()
        manager.apply_limit()
    limit.connect("notify::selected", on_limit)
    space.add(limit)
    page.limit_row = limit
    rows = {}
    for name, title, opens in (("downloads", "Downloads", True),
                               ("smart", "Smart Downloads", False),
                               ("plays", "Play Cache", False),
                               ("cache", "Other Cache", False),
                               ("free", "Free Space", False)):
        rows[name] = bar_row(title, opens)
        space.add(rows[name])
    rows["downloads"].connect("activated", lambda *_: dialog.push_subpage(
        DownloadedPage(dialog, window)))
    page.storage_rows = rows
    page.add(space)

    # --- remove all -----------------------------------------------------------
    actions = Adw.PreferencesGroup()
    remove = Gtk.Button(label="Remove All Downloads", halign=Gtk.Align.CENTER)
    remove.add_css_class("pill")
    remove.add_css_class("destructive-action")
    remove.connect("clicked", lambda *_: remove_all(dialog, manager))
    actions.add(remove)
    page.remove_button = remove
    page.add(actions)

    page.refresh_pending = False

    def refresh(widget):
        widget.remove_button.set_sensitive(bool(manager.own_collections()))
        if widget.refresh_pending:
            return
        widget.refresh_pending = True
        GLib.timeout_add_seconds(REFRESH, read_disk, widget.weak_ref())

    def read_disk(ref):
        widget = ref()
        if widget is not None:
            widget.refresh_pending = False
            show_storage(widget.storage_rows, manager.storage())
        return GLib.SOURCE_REMOVE
    follow(manager, page, refresh)
    show_storage(rows, manager.storage())
    remove.set_sensitive(bool(manager.own_collections()))
    return page


def bar_row(title, opens):
    """A row with a size in its subtitle and a bar for its share of the
    disk; `opens` for the row that leads to the list."""
    row = Adw.ActionRow(title=title, activatable=opens)
    bar = Gtk.ProgressBar(valign=Gtk.Align.CENTER)
    bar.set_size_request(90, -1)
    row.add_suffix(bar)
    arrow = Gtk.Image(icon_name="go-next-symbolic", opacity=1 if opens else 0)
    row.add_suffix(arrow)
    row.bar = bar
    return row


def show_storage(rows, numbers):
    total = max(numbers["total"], 1)
    for name in ("downloads", "smart", "plays", "cache", "free"):
        rows[name].set_subtitle(text.size(numbers[name]))
        rows[name].bar.set_fraction(min(1.0, numbers[name] / total))


def remove_all(dialog, manager):
    removals = manager.remove_all()
    if removals:
        undoable(dialog, "Removed all downloads",
                 lambda: manager.undo_all(removals),
                 lambda: manager.finish_all(removals))


def offer_again(dialog, manager, count):
    """After a change of quality: offer to download the finished songs
    again in the new one."""
    toast = Adw.Toast(
        title=f"{text.songs(count)} on the phone in another quality",
        button_label="Download Again", timeout=10)

    def again(toast):
        change = manager.download_again()
        if change is not None:
            undoable(dialog, "Downloading again",
                     lambda: manager.undo_again(change),
                     lambda: manager.finish_again(change))
    toast.connect("button-clicked", again)
    dialog.add_toast(toast)
