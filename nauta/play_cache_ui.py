"""Preferences → Offline → Play Cache (docs/offline.md#play-cache-82):
the size of the cache of streamed songs and Clear Cache."""
from gi.repository import Adw, Gtk

from nauta import play_cache


def cache_group(dialog, window, manager):
    """The group; its rows are `group.size_row` and `group.clear_button`."""
    account = window.connection.account
    group = Adw.PreferencesGroup(
        title="Play Cache",
        description="Songs you stream are kept for a while, so playing them "
                    "again costs no data and works offline. Downloads are "
                    "never kept twice.")
    row = Adw.ComboRow(title="Size", model=Gtk.StringList.new(
        [play_cache.size_name(mb) for mb in play_cache.SIZES]))
    megabytes = account.play_cache_mb
    row.set_selected(play_cache.SIZES.index(megabytes)
                     if megabytes in play_cache.SIZES else 3)

    def on_size(row, pspec):
        account.play_cache_mb = play_cache.SIZES[row.get_selected()]
        window.connection.save()
        manager.cache.apply_limit()
    row.connect("notify::selected", on_size)
    group.add(row)
    clear = Gtk.Button(label="Clear Cache", halign=Gtk.Align.CENTER,
                       margin_top=12)
    clear.add_css_class("pill")
    clear.connect("clicked", lambda *_: clear_cache(dialog, manager))
    group.add(clear)
    group.size_row, group.clear_button = row, clear
    return group


def clear_cache(dialog, manager):
    freed = manager.cache.clear()
    dialog.add_toast(Adw.Toast(title="Play cache cleared" if freed else
                               "The play cache is empty"))
