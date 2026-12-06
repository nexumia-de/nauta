"""Preferences → Offline → Smart Downloads (docs/smart-downloads.md): the
switch, how many songs to keep, and whether they make room for the
user's own downloads."""
from gi.repository import Adw, Gtk

from nauta import smart, text


def smart_group(window):
    """The group for the Offline page; `window.offline` is not None."""
    manager = window.offline
    connection = window.connection
    account = connection.account
    group = Adw.PreferencesGroup()
    switch = Adw.SwitchRow(
        title="Smart Downloads",
        subtitle="Keep what you play recently and often on the phone, "
                 "chosen by the app, on the networks allowed above.",
        active=account.smart_downloads)
    sizes = Adw.ComboRow(title="Songs to Keep", model=Gtk.StringList.new(
        [text.songs(n) for n in smart.SIZES]))
    sizes.set_selected(smart.SIZES.index(account.smart_songs)
                       if account.smart_songs in smart.SIZES
                       else smart.SIZES.index(200))
    sizes.set_sensitive(account.smart_downloads)
    free = Adw.SwitchRow(
        title="Free Up Space Automatically",
        subtitle="When a download needs room, remove smart downloads first, "
                 "the least recently played first. Music you downloaded "
                 "yourself is never removed.",
        active=account.free_up_space)

    def on_switch(row, pspec):
        if row.get_active() == account.smart_downloads:
            return
        account.smart_downloads = row.get_active()
        sizes.set_sensitive(row.get_active())
        connection.save()
        manager.smart.refresh(full=row.get_active())
        window.playlists_changed()

    def on_size(row, pspec):
        count = smart.SIZES[row.get_selected()]
        if count == account.smart_songs:
            return
        account.smart_songs = count
        connection.save()
        manager.smart.refresh()

    def on_free(row, pspec):
        account.free_up_space = row.get_active()
        connection.save()
        if row.get_active():
            manager.retry_space()     # what waited for room may get it now

    switch.connect("notify::active", on_switch)
    sizes.connect("notify::selected", on_size)
    free.connect("notify::active", on_free)
    for row in (switch, sizes, free):
        group.add(row)
    group.switch_row, group.size_row, group.free_row = switch, sizes, free
    return group
