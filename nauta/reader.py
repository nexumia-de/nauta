"""Where a page reads the library from (docs/offline.md): the server, or
the phone (nauta.stored) while offline or when the page shows only what
is downloaded. Both answer the calls of nauta.api.Subsonic."""
from phosh_toolkit import tasks
from phosh_toolkit.http import NETWORK
from phosh_toolkit.router import OFFLINE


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
        if self.phone(only_downloaded):
            tasks.run(getattr(stored, method), done, *args)
            return

        def answered(result, error):
            if error is not None and getattr(error, "kind", None) == NETWORK \
                    and hasattr(stored, method) and self.has_downloads():
                tasks.run(getattr(stored, method), done, *args)
            else:
                done(result, error)
        conn.call(getattr(conn.api, method), answered, *args)
