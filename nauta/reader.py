"""Where a page reads the library from (docs/offline.md): the server, or
the phone (nauta.stored) while offline or when the page shows only what
is downloaded. Both answer the calls of nauta.api.Subsonic."""
import functools

from phosh_toolkit import tasks
from phosh_toolkit.http import NETWORK
from phosh_toolkit.router import OFFLINE

from nauta.local_library import is_local


class Reader:
    def __init__(self, window):
        self.window = window

    @property
    def stored(self):
        return self.window.library

    def phone(self, only_downloaded=False):
        """Whether a page reads the phone now."""
        return self.stored is not None and (
            only_downloaded or self.window.connection.state == OFFLINE)

    def has_downloads(self):
        offline = self.window.offline
        local = self.window.local
        return (local is not None and local.has_songs()) or (
            offline is not None and any(
                entry["done"] for entry in offline.store.songs.values()))

    def read(self, method, done, *args, only_downloaded=False):
        """done(result, error) of `method` (a name of nauta.api.Subsonic)
        from the phone, or from the server. A server that can't be
        reached gives way to the phone when it holds downloads, so a page
        opened a moment before the connection was lost still shows."""
        conn = self.window.connection
        stored = self.stored
        # A file on the phone is not on the server: its pages (album,
        # artist, lyrics) are read from the phone, online too.
        if args and is_local(args[0]) and stored is not None:
            only_downloaded = True
        if self.phone(only_downloaded):
            tasks.run(getattr(stored, method), done, *args)
            return

        def answered(result, error):
            if error is not None and getattr(error, "kind", None) == NETWORK \
                    and hasattr(stored, method) and self.has_downloads():
                tasks.run(getattr(stored, method), done, *args)
            else:
                done(result, error)
        # The server's answer with the songs of the music folders.
        online = self.window.local_online
        call = getattr(conn.api, method) if online is None else \
            functools.partial(online.answer, conn.api, method)
        conn.call(call, answered, *args)
