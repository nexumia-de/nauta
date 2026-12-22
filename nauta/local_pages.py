"""The local songs in pages already shown (docs/local-music.md): the
server's lists come in the background, and a scan finds other files. The
main page and the open pages then merge again what they show, without
asking the server and without losing their place."""
from gi.repository import GLib
from phosh_toolkit import tasks
from phosh_toolkit.router import CONNECTING

from nauta.local_online import Online


def attach(window, local, **hand_over):
    """nauta.local_online.Online of `local` for the pages of `window`;
    `hand_over` are its `pending` and `found`."""
    def arrived():
        if window.local_online is online:
            merge(window)
            if window.main is not None:
                window.main.views["search"].merge_local(online.latest)
            for page in window.nav.get_navigation_stack():
                merge_page = getattr(page, "merge_local", None)
                if merge_page is not None:
                    merge_page(online.latest)
            if window.offline is not None and local.aliases:
                # The song rows look whether their song is a file now.
                window.offline.emit("changed")
        return GLib.SOURCE_REMOVE

    online = Online(local, quiet=lambda: window.connection.silent,
                    ready=lambda: GLib.idle_add(arrived, priority=GLib.PRIORITY_DEFAULT),
                    **hand_over)
    return online


def merge(window):
    """The lists of the main page take the local songs as they are now."""
    if window.main is not None and window.local_online.latest is not None:
        window.main.merge_local(window.local_online.latest)


def scanned(window):
    """A scan found other songs. The overlay is made again in a worker
    (and the server's lists read, if they were not needed before)."""
    online, conn = window.local_online, window.connection
    here = window.reader.phone() or conn.state == CONNECTING

    def done(overlay, error):
        if error is None and window.local_online is online:
            merge(window)
    tasks.run(online.overlay, done, None if here else conn.api)
