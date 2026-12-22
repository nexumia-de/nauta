"""Cover art: fetched through the connection, cached on disk and as
textures in memory (phosh_toolkit.images)."""
from phosh_toolkit import tasks
from phosh_toolkit.http import NETWORK, HttpError
from phosh_toolkit.images import ImageCache, file_name
from phosh_toolkit.router import OFFLINE

from nauta import settings
from nauta.local_library import is_local


class Covers:
    def __init__(self, connection):
        self.connection = connection
        # nauta.stored.Stored: the covers saved with downloaded songs,
        # for when the server can't be asked.
        self.stored = None
        self._cache = ImageCache(settings.cache_dir() / "covers", self._call)

    def _call(self, fn, done, *args):
        """Offline, the files are read in a worker without asking the
        connection for a route."""
        if self.connection.state == OFFLINE or getattr(fn, "local", False):
            tasks.run(fn, done, *args)
        else:
            self.connection.call(fn, done, *args)

    def _fetch(self, cover_id, size):
        if is_local(cover_id):
            # A picture of a file on the phone: the server has none.
            if self.stored is None:
                raise HttpError(NETWORK, "No cover")
            return self.stored.cover(cover_id, size)
        if self.connection.state == OFFLINE:
            if self.stored is None:
                raise HttpError(NETWORK, "Offline")
            return self.stored.cover(cover_id, size)
        return self.connection.api.cover(cover_id, size)

    def _name(self, cover_id, size):
        """The cache key. The phone keeps one size of each cover: kept
        apart, so the server's own size replaces it once online."""
        name = f"{cover_id}-{size}"
        return name + "-phone" if self.connection.state == OFFLINE else name

    def path(self, cover_id, size):
        """Where the cover's file is once loaded (for MPRIS): named after
        a hash of the key, as ImageCache stores it."""
        return self._cache.directory / file_name(self._name(cover_id, size))

    def load(self, cover_id, size, done):
        """done(texture or None) on the main loop. `size` in logical
        pixels; the server scales to twice that for HiDPI screens."""
        if not cover_id:
            done(None)
            return
        name = self._name(cover_id, size)
        def fetch():
            return self._fetch(cover_id, size * 2)
        fetch.local = is_local(cover_id)
        self._cache.load(name, fetch, done)
