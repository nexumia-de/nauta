"""Smart downloads (docs/smart-downloads.md): the songs played recently and
often, kept on the phone as one automatic collection of the offline
index, and given up first when the user's own downloads need the room.
Joins nauta.offline.Offline, the play history and the server; which
songs is nauta.smart_select's job. No GTK widgets."""
import json
import logging
import os

from gi.repository import GLib

from nauta import offline_sync, smart_select
from nauta.offline_entries import entry_bytes
from nauta.offline_store import SMART, SMART_ID, key
from nauta.play_history import DAY_MS, History, now_ms

log = logging.getLogger("nauta.offline")

NAME = "Smart Downloads"
# Choices of Preferences → Offline → Songs to Keep.
SIZES = (50, 100, 200, 500)
# Seconds between two refreshes while the app runs.
REFRESH_EVERY = 12 * 60 * 60
# The server is asked at most this often (ms).
FULL_EVERY = DAY_MS
# Albums asked of each of getAlbumList2's `frequent` and `recent`.
ALBUMS = 20


def fetch(api):
    """What the server knows of the user's listening: the played songs of
    the albums played most often and most recently, and Liked Songs.
    Blocking; raises HttpError."""
    ids = []
    for kind in ("frequent", "recent"):
        for album in api.albums(kind, size=ALBUMS):
            if album.get("id") and album["id"] not in ids:
                ids.append(album["id"])
    albums = [api.album(album_id) for album_id in ids]
    return {"fetched": now_ms(), "server": smart_select.played_songs(albums),
            "liked": [smart_select.trim(s) for s in api.starred()["song"]
                      if not s.get("isVideo")]}


class Smart:
    """`offline` is the account's nauta.offline.Offline."""

    def __init__(self, offline):
        self.offline = offline
        self.history = History(offline.root / "history.json")
        self._file = offline.root / "smart.json"
        self._server = self._load()
        # The server is being asked (a full refresh).
        self.fetching = False
        self.closed = False
        self._timer = GLib.timeout_add_seconds(REFRESH_EVERY, self._on_timer)

    @property
    def account(self):
        return self.offline.connection.account

    def close(self):
        self.closed = True
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0

    def songs(self):
        """The songs kept now, best first (the automatic playlist)."""
        snapshot = self.offline.store.snapshot(key(SMART, SMART_ID)) or {}
        return snapshot.get("song") or []

    # --- choosing ---------------------------------------------------------

    def refresh(self, full=False):
        """Choose the songs again from the history and, at most once a
        day (or with `full`), what the server says; switched off: let go
        of them."""
        if self.closed:
            return
        offline = self.offline
        if not self.account.smart_downloads:
            removal = offline.remove(SMART, SMART_ID)
            if removal is not None:
                offline.finish_removal(removal)
            return
        due = full or now_ms() - self._server.get("fetched", 0) >= FULL_EVERY
        # Never on a network the downloads may not use.
        if due and offline.downloader.allowed and offline.connection.signed_in \
                and not self.fetching:
            self.fetching = True
            conn = offline.connection
            conn.call(lambda: fetch(conn.api), self._fetched)
        self._choose()

    def _fetched(self, found, error):
        self.fetching = False
        if self.closed:
            return
        if error is not None:
            log.info("smart downloads: %s", error)
            return
        self._server = found
        self._save()
        self._choose()

    def _choose(self):
        if self.closed or not self.account.smart_downloads:
            return
        store = self.offline.store
        songs = smart_select.select(
            self.history.songs, self._server.get("server") or [],
            self._server.get("liked") or [], self._covered(),
            self.account.smart_songs, now_ms())
        record = store.get(SMART, SMART_ID)
        if record is not None and record["songs"] == [s["id"] for s in songs]:
            return
        self._keep(songs)

    def _covered(self):
        """Song ids the user's own downloads hold."""
        return {i for c in self.offline.store.collections.values()
                if c["kind"] != SMART for i in c["songs"]}

    def _keep(self, songs):
        self.offline.download(SMART, SMART_ID, offline_sync.Fresh(
            NAME, songs, "", {"song": songs}))

    def played(self, song, at=None):
        self.history.play(song, at)

    # --- room ---------------------------------------------------------------

    def make_room(self, job):
        """A download failed for lack of room. A smart download is simply
        left out; for one of the user's own, smart downloads are removed,
        the least recently played first, if that makes it fit and the
        user allows it. Returns whether something was removed."""
        store = self.offline.store
        record = store.get(SMART, SMART_ID)
        if record is None:
            return False
        covered = self._covered()
        if job.id not in covered:
            if job.id in record["songs"]:
                self._drop({job.id})
            return False
        if not self.account.free_up_space:
            return False
        only = [i for i in record["songs"] if i not in covered]
        need = max(job.missing, 1)
        if sum(entry_bytes(store.songs[i]) for i in only) < need:
            return False        # removing them all would not do
        drop, freed = set(), 0
        for song_id in smart_select.least_wanted(
                only, lambda i: bool(store.songs[i]["done"]),
                self.history.last_played):
            if freed >= need:
                break
            drop.add(song_id)
            freed += entry_bytes(store.songs[song_id])
        log.info("smart downloads: %d songs make room", len(drop))
        self._drop(drop)
        self.offline.retry_space()
        return True

    def _drop(self, song_ids):
        self._keep([s for s in self.songs() if s["id"] not in song_ids])

    # --- disk -----------------------------------------------------------------

    def _load(self):
        try:
            data = json.loads(self._file.read_text())
            if isinstance(data, dict):
                return data
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as e:
            log.warning("smart downloads: %s", e)
        return {}

    def _save(self):
        try:
            temporary = self._file.with_suffix(".tmp")
            temporary.write_text(json.dumps(self._server, separators=(",", ":")))
            os.replace(temporary, self._file)
        except OSError as e:
            log.warning("smart downloads: %s", e)

    def _on_timer(self):
        self.refresh()
        return GLib.SOURCE_CONTINUE
