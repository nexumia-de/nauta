"""Music on the phone for offline listening (docs/offline.md): downloads
albums, playlists and Liked Songs through phosh_toolkit's download
engine, keeps the index (nauta.offline_store), follows changes on the
server and tells the pages what is there. The engine and the index know
no GTK widgets; this class joins them to the connection and the main
loop."""
import json
import logging
import os
from pathlib import Path

from gi.repository import Gio, GLib, GObject
from phosh_toolkit import download_network, download_storage, route
from phosh_toolkit.download_queue import DONE, FAILED, RUNNING, Job
from phosh_toolkit.downloads import Downloader
from phosh_toolkit.http import AUTH, SERVER, HttpError

from nauta import offline_sync, settings
from nauta.offline_fetch import Source
from nauta.offline_store import LIKED, LIKED_ID, Store, target_for

log = logging.getLogger("nauta.offline")

# Download states of a collection, for the Download button.
NONE, WORKING, WAITING, FAILING, FINISHED = (
    "none", "working", "waiting", "failed", "done")
# Seconds between two syncs while the app runs.
SYNC_EVERY = 6 * 60 * 60
# Songs are fetched this many at a time.
WORKERS = 2
# Pixels of the cover kept for a song: the size of the album page's
# cover at twice the scale.
COVER_SIZE = 400


def account_root(account):
    """The downloads directory of an account: another user or server
    has its own."""
    name = f"{account.user_name}@{account.remote_url or account.local_url}"
    return settings.data_dir() / "offline" / download_storage.file_name(name)[:16]


class Offline(GObject.Object):
    """Signals: "changed" when a song finished, a collection was added,
    removed or brought up to date, or the network condition moved;
    "problem" (message) for something the user should read once."""
    __gsignals__ = {
        "changed": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "problem": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
    }

    def __init__(self, connection, favourites=None, root=None):
        super().__init__()
        self.connection = connection
        self.root = Path(root or getattr(connection, "offline_root", None)
                         or account_root(connection.account))
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.store = Store(self.root)
        self._source = Source(connection, self._on_streaming)
        self.downloader = Downloader(
            self.root, self._source.open,
            notify=lambda job: GLib.idle_add(self._on_job, job),
            workers=WORKERS)
        self._syncing = False
        self._sync_again = False
        self._synced_once = False
        self._block_reported = False
        self._extras = []
        self._extras_busy = False
        self._handlers = []
        self._timer = 0
        if self.store.readable:
            # Not after a broken index: the files may still be wanted.
            for stray in self.store.stray_files():
                _unlink(stray)
        self._resume_queue()
        self.downloader.start()
        self._connect(connection, "state-changed", lambda *_: self.update_network())
        if connection.watcher is not None:
            self._connect(connection.watcher, "changed",
                          lambda *_: self.update_network())
        self._monitor = None
        if favourites is not None:
            self._connect(favourites, "saved", lambda f, item_id: self._liked_saved())
        self._timer = GLib.timeout_add_seconds(SYNC_EVERY, self._on_timer)
        self.update_network()

    def _connect(self, obj, signal, callback):
        self._handlers.append((obj, obj.connect(signal, callback)))

    def close(self):
        for obj, handler in self._handlers:
            obj.disconnect(handler)
        self._handlers = []
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0
        self.downloader.stop()

    # --- what is on the phone -----------------------------------------

    def downloaded(self, song_id):
        return self.store.is_done(song_id)

    def path(self, song_id):
        """The file of a downloaded song, or None."""
        return self.store.path(song_id)

    def uri(self, song_id):
        path = self.path(song_id)
        return Gio.File.new_for_path(str(path)).get_uri() if path else None

    def status(self, kind, item_id):
        """(state, songs on the phone, songs in the collection)."""
        if self.store.get(kind, item_id) is None:
            return NONE, 0, 0
        done, total = self.store.counts(kind, item_id)
        if done == total:
            return FINISHED, done, total
        mine = set(self.store.get(kind, item_id)["songs"])
        if any(job.state == FAILED and job.id in mine
               for job in self.downloader.jobs()):
            return FAILING, done, total
        if not self.downloader.allowed:
            return WAITING, done, total
        return WORKING, done, total

    # --- what the user asks for ---------------------------------------

    def download(self, kind, item_id, fresh):
        """Keep a collection on the phone; `fresh` is offline_sync.Fresh."""
        wanted, dropped = self.store.set_collection(
            kind, item_id, fresh.name, fresh.songs, fresh.changed, fresh.snapshot)
        self._discard(dropped)
        self._enqueue(wanted)
        self.emit("changed")

    def remove(self, kind, item_id):
        """Take a collection off the phone at once. Returns a Removal
        for undo() or finish_removal(); the files stay until then."""
        removal = self.store.remove_collection(kind, item_id)
        if removal is not None:
            for song_id in removal.dropped:
                self.downloader.cancel(song_id)
            self.emit("changed")
        return removal

    def undo(self, removal):
        self.store.restore(removal)
        self._resume_queue()
        self.emit("changed")

    def finish_removal(self, removal):
        """The user can no longer undo: delete the files nobody holds."""
        self._discard({i: e for i, e in removal.dropped.items()
                       if i not in self.store.songs})

    # --- keeping up to date -------------------------------------------

    def sync(self):
        """Compare every collection with the server and download what is
        new, delete what no collection holds any more."""
        if self._syncing:
            self._sync_again = True
            return
        if not self.store.collections or not self.connection.signed_in:
            return
        self._syncing = True
        self._sync_next(list(self.store.collections.values()))

    def _sync_next(self, records):
        if not records:
            self._syncing = False
            self.downloader.resume()
            self._resume_queue()
            self._queue_extras()
            if self._sync_again:
                self._sync_again = False
                self.sync()
            return
        record = records.pop(0)
        conn = self.connection
        done, total = self.store.counts(record["kind"], record["id"])

        def finished(fresh, error):
            if error is not None:
                log.info("sync %s: %s", record["kind"], error)
                if getattr(error, "kind", None) not in (SERVER,):
                    # No route, signed out: the rest would fail as well.
                    self._syncing = False
                    return
            elif fresh is not None:
                self._apply(record, fresh)
            self._sync_next(records)
        conn.call(lambda: offline_sync.fetch(conn.api, record, done == total),
                  finished)

    def _apply(self, record, fresh):
        if self.store.get(record["kind"], record["id"]) is None:
            return      # removed while the answer was on its way
        wanted, dropped = self.store.set_collection(
            record["kind"], record["id"], fresh.name, fresh.songs, fresh.changed,
            fresh.snapshot)
        self._discard(dropped)
        self._enqueue(wanted)
        self.emit("changed")

    def _liked_saved(self):
        """A song was liked or unliked: Liked Songs follow at once."""
        if self.store.get(LIKED, LIKED_ID) is not None:
            self.sync()

    def _on_timer(self):
        self.sync()
        return GLib.SOURCE_CONTINUE

    # --- network ------------------------------------------------------

    def update_network(self):
        """Downloads run on the networks the user allowed (Wi-Fi unless
        the account says otherwise)."""
        conn = self.connection
        kind = conn.state if conn.state in (route.LOCAL, route.REMOTE) else None
        available = conn.watcher.available if conn.watcher is not None else True
        policy = conn.account.download_on
        metered = policy not in (download_network.ANY, download_network.HOME) \
            and self._metered()
        allowed = download_network.allowed(policy, available, metered, kind)
        was = self.downloader.allowed
        self.downloader.set_allowed(allowed)
        if kind is not None and (not self._synced_once or allowed and not was):
            self._synced_once = True
            self.sync()
        self.emit("changed")

    def _metered(self):
        """Whether the network is metered. The monitor is first asked
        here, only when the user's choice depends on it: in the Flatpak
        that goes through the network portal, which may keep the start
        waiting where there is none (the demo, which allows any network)."""
        if self._monitor is None:
            self._monitor = Gio.NetworkMonitor.get_default()
            self._connect(self._monitor, "notify::network-metered",
                          lambda *_: self.update_network())
        return download_network.metered(self._monitor)

    # --- engine ---------------------------------------------------------

    def _enqueue(self, song_ids):
        for song_id in song_ids:
            entry = self.store.songs.get(song_id)
            if entry is None:
                continue
            size = entry["size"] or None
            try:
                self.downloader.add(Job(song_id, self.store.target(song_id),
                                        size=size))
            except ValueError as e:
                log.warning("download %s: %s", song_id, e)

    def _resume_queue(self):
        """Queue what the index wants and the queue does not have; drop
        queued jobs nobody wants."""
        for job in self.downloader.jobs():
            if job.id not in self.store.songs:
                self.downloader.cancel(job.id)
        self._enqueue(self.store.unfinished())

    def _discard(self, dropped):
        """Delete the files of songs no collection holds."""
        for song_id, entry in dropped.items():
            self.downloader.cancel(song_id)
            _unlink(self.root / target_for(song_id, entry["suffix"]))
            _unlink(self._lyrics_path(song_id))
        wanted = {e["cover"] for e in self.store.songs.values()}
        for entry in dropped.values():
            if entry["cover"] and entry["cover"] not in wanted:
                _unlink(self._cover_path(entry["cover"]))

    def _on_job(self, job):
        if job is not None and job.state == RUNNING:
            # Started or progress: no state shown changes, and every
            # song row listens to "changed".
            return GLib.SOURCE_REMOVE
        if job is not None and job.state == DONE:
            if self.store.finish(job.id):
                self._extras.append(job.id)
                self._pump_extras()
            else:
                _unlink(self.root / job.target)
        blocked = self.downloader.blocked
        if blocked is not None and not self._block_reported:
            self._block_reported = True
            self.emit("problem", "Downloads are paused: " + (
                "sign in again to go on." if blocked.kind == AUTH
                else str(blocked)))
        elif blocked is None:
            self._block_reported = False
        self.emit("changed")
        return GLib.SOURCE_REMOVE

    def _on_streaming(self):
        GLib.idle_add(self.emit, "problem",
                      "The server doesn't allow downloads. Songs are saved "
                      "through streaming instead.")

    # --- covers and lyrics ----------------------------------------------

    def _cover_path(self, cover_id):
        return self.root / "covers" / download_storage.file_name(cover_id, "png")

    def _lyrics_path(self, song_id):
        return self.root / "lyrics" / download_storage.file_name(song_id, "json")

    def _queue_extras(self):
        for song_id, entry in self.store.songs.items():
            if not entry["done"] or song_id in self._extras:
                continue
            if not self._lyrics_path(song_id).exists() or (
                    entry["cover"] and not self._cover_path(entry["cover"]).exists()):
                self._extras.append(song_id)
        self._pump_extras()

    def _pump_extras(self):
        """Save the cover and the lyrics of finished songs, one song at
        a time, so API calls of the pages are not held up."""
        conn = self.connection
        if self._extras_busy or not self._extras or \
                conn.state not in (route.LOCAL, route.REMOTE):
            return
        song_id = self._extras.pop(0)
        entry = self.store.songs.get(song_id)
        if entry is None:
            self._pump_extras()
            return
        self._extras_busy = True
        cover = self._cover_path(entry["cover"]) if entry["cover"] else None

        def work():
            if cover is not None and not cover.exists():
                _keep(cover, lambda: conn.api.cover(entry["cover"], COVER_SIZE))
            lyrics = self._lyrics_path(song_id)
            if not lyrics.exists():
                _keep(lyrics, lambda: json.dumps(conn.api.lyrics(song_id)).encode())

        def finished(result, error):
            self._extras_busy = False
            if error is not None:
                log.info("cover or lyrics of %s: %s", song_id, error)
            self._pump_extras()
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
