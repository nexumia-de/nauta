"""The cover and the lyrics saved with every downloaded song
(docs/offline.md), so Now Playing looks the same without the server.
Fetched one song at a time through the account's connection once the
song's file is complete, so API calls of the pages are not held up."""
import json
import logging
import os

from phosh_toolkit import download_storage, route
from phosh_toolkit.http import SERVER, HttpError

log = logging.getLogger("nauta.offline")

# Pixels of the cover kept for a song: the size of the album page's
# cover at twice the scale.
COVER_SIZE = 400


class Extras:
    """Covers below root/covers (one per cover id, shared by an album's
    songs), lyrics below root/lyrics (one per song)."""

    def __init__(self, connection, store):
        self.connection = connection
        self.store = store
        self.root = store.root
        self.closed = False
        self._waiting = []
        self._busy = False

    def cover_path(self, cover_id):
        return self.root / "covers" / download_storage.file_name(cover_id, "png")

    def lyrics_path(self, song_id):
        return self.root / "lyrics" / download_storage.file_name(song_id, "json")

    def add(self, song_id):
        """A song's file is complete: fetch what goes with it."""
        self._waiting.append(song_id)
        self._pump()

    def add_missing(self):
        """Fetch what finished songs still lack (after a break)."""
        for song_id, entry in self.store.songs.items():
            if not entry["done"] or song_id in self._waiting:
                continue
            if not self.lyrics_path(song_id).exists() or (
                    entry["cover"] and not self.cover_path(entry["cover"]).exists()):
                self._waiting.append(song_id)
        self._pump()

    def discard(self, dropped):
        """Delete the lyrics of dropped songs ({id: index entry}) and
        the covers no song left holds."""
        for song_id in dropped:
            _unlink(self.lyrics_path(song_id))
        wanted = {e["cover"] for e in self.store.songs.values()}
        for entry in dropped.values():
            if entry["cover"] and entry["cover"] not in wanted:
                _unlink(self.cover_path(entry["cover"]))

    def _pump(self):
        conn = self.connection
        if self.closed or self._busy or not self._waiting or \
                conn.state not in (route.LOCAL, route.REMOTE):
            return
        song_id = self._waiting.pop(0)
        entry = self.store.songs.get(song_id)
        if entry is None:
            self._pump()
            return
        self._busy = True
        cover = self.cover_path(entry["cover"]) if entry["cover"] else None
        lyrics = self.lyrics_path(song_id)

        def work():
            if cover is not None and not cover.exists():
                _keep(cover, lambda: conn.api.cover(entry["cover"], COVER_SIZE))
            if not lyrics.exists():
                _keep(lyrics, lambda: json.dumps(conn.api.lyrics(song_id)).encode())

        def finished(result, error):
            self._busy = False
            if error is not None:
                log.info("cover or lyrics of %s: %s", song_id, error)
            self._pump()
        conn.call(work, finished)


def _keep(path, fetch):
    """Write what fetch() returns to `path`. A server that has none
    (an error answer) leaves an empty file, so it is not asked again;
    a network error is raised."""
    try:
        data = fetch()
    except HttpError as e:
        if e.kind != SERVER:
            raise
        data = b""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_bytes(data)
    os.replace(temporary, path)


def _unlink(path):
    try:
        os.unlink(path)
    except OSError:
        pass
