"""Music on the phone for offline listening (docs/offline.md): downloads
albums, playlists and Liked Songs through phosh_toolkit's download
engine, keeps the index (nauta.offline_store), follows changes on the
server and tells the pages what is there. The engine and the index know
no GTK widgets; this class joins them to the connection and the main
loop."""
import logging
from pathlib import Path

from gi.repository import Gio, GLib, GObject
from phosh_toolkit import download_network, download_storage, route
from phosh_toolkit.download_fetch import EXISTS, SPACE
from phosh_toolkit.download_queue import DONE, FAILED, PAUSED, RUNNING
from phosh_toolkit.http import AUTH

from nauta import offline_quality, settings
from nauta.offline_extras import Extras
from nauta.offline_fetch import Source
from nauta.local_library import is_local
from nauta.offline_finished import Finished, TakeFinished, fits
from nauta.offline_folder import CHECK_EVERY, Folder
from nauta.offline_jobs import Jobs, unlink
from nauta.offline_move import Move
from nauta.offline_manage import (FAILING, FINISHED, FULL, NONE, PAUSE, WAITING,  # noqa: F401
                                  WORKING, Manage)
from nauta.offline_store import LIKED, LIKED_ID, PLAYLIST, Store
from nauta.offline_updates import Updates
from nauta.play_cache import PlayCache
from nauta.smart import Smart

log = logging.getLogger("nauta.offline")

# Seconds between two syncs while the app runs.
SYNC_EVERY = 6 * 60 * 60
# Songs are fetched this many at a time.
WORKERS = 2


def without_server_root():
    return settings.data_dir() / "offline" / "without-server"


def account_root(account):
    """The downloads directory of an account: another user or server
    has its own, and so has the use without a server."""
    if account.without_server:
        return without_server_root()
    name = f"{account.user_name}@{account.remote_url or account.local_url}"
    return settings.data_dir() / "offline" / download_storage.file_name(name)[:16]


def connection_root(connection):
    """The directory of the signed-in account; the demo sets its own."""
    return Path(getattr(connection, "offline_root", None)
                or account_root(connection.account))


class Offline(Manage, Jobs, Folder, TakeFinished, Move, GObject.Object):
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
        self.root = Path(root or connection_root(connection))
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        # Without a server nothing is downloaded: a folder chosen for an
        # earlier account is left alone.
        self.store = Store(self.root, None if connection.serverless
                           else connection.account.download_folder or None)
        self._source = Source(connection, self._on_streaming)
        self._folder_problem = None
        self.finished = Finished(self.root / "finished.json")
        self.downloader = self._make_downloader(WORKERS)
        self._change_pending = False
        # Songs that were downloading when the room last grew, see Manage.
        self._measured_early = set()
        # The change of quality the user may still undo, see Manage.
        self._again = None
        # "opus" or "mp3" once the server was asked what it converts to.
        self._codec = None
        self._probing = False
        self._probe_failures = 0
        # What WAITING waits for, for the Download button.
        self.waiting_for = "Waiting for Wi-Fi"
        self._synced_once = False
        self._block_reported = False
        self._unsaved_reported = False
        self._closed = False
        # nauta.local_music.LocalMusic, set by the window: songs from
        # folders on the phone.
        self.local = None
        # nauta.outbox_sender.Sender, set by the window: the user's edits.
        self.sender = None
        self.cache = PlayCache(
            self.root.parent / "plays" if hasattr(connection, "offline_root")
            else settings.cache_dir() / "plays" / self.root.name,
            lambda: connection.account.play_cache_mb * 1000 * 1000,
            self.store.is_done, self._cache_changed)
        self.extras = Extras(connection, self.store)
        self.updates = Updates(connection, self.store, self._apply,
                               self._synced)
        self._handlers = []
        self._timer = 0
        self._checker = 0
        self.downloader.limit = offline_quality.limit_bytes(
            connection.account.download_limit)
        self.check_folders()
        self._take_finished()
        if self.store.readable:
            # Not after a broken index: the files may still be wanted.
            for stray in self.store.stray_files():
                unlink(stray)
        # A change of quality can't be undone after a restart.
        self.store.release_old()
        self._unlink_stale()
        self._resume_queue()
        self.downloader.start()
        self.smart = Smart(self)
        self._connect(connection, "state-changed", lambda *_: self.update_network())
        if connection.watcher is not None:
            self._connect(connection.watcher, "changed",
                          lambda *_: self.update_network())
        self._monitor = None
        if favourites is not None:
            self._connect(favourites, "saved", lambda f, item_id: self._liked_saved())
        self._timer = GLib.timeout_add_seconds(SYNC_EVERY, self._on_timer)
        self._checker = GLib.timeout_add_seconds(CHECK_EVERY, self._on_check)
        self.update_network()
        if not self._synced_once:
            # No route yet: choose from the history, ask the server later.
            self.smart.refresh()

    def _connect(self, obj, signal, callback):
        self._handlers.append((obj, obj.connect(signal, callback)))

    def close(self):
        # Answers still on their way find a closed manager and stop:
        # the connection may be another account's by then.
        self._closed = True
        self.extras.closed = True
        self.updates.closed = True
        for obj, handler in self._handlers:
            obj.disconnect(handler)
        self._handlers = []
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0
        if self._checker:
            GLib.source_remove(self._checker)
            self._checker = 0
        self.smart.close()
        self.downloader.stop()
        self._save_again()

    # --- what is on the phone -----------------------------------------

    def downloaded(self, song_id):
        """On the phone: downloaded, or a file in a music folder."""
        if is_local(song_id):
            return self.local is not None and self.local.path(song_id) is not None
        return self.store.is_done(song_id) or self._file(song_id) is not None

    def _file(self, song_id):
        """The file in a music folder a server's song is, or None."""
        return self.local.path(song_id) if self.local is not None else None

    def path(self, song_id):
        """The file of a downloaded song, or None."""
        return self.store.path(song_id)

    def uri(self, song_id, bitrate=None):
        """The file:// URI of a downloaded or cached song, or None.
        `bitrate` is what streaming would ask for now: a cached song of
        a lower quality is not used (None: any, offline)."""
        if is_local(song_id):
            path = self.local.path(song_id) if self.local is not None else None
            return Gio.File.new_for_path(str(path)).get_uri() if path else None
        path = self.path(song_id) or self._file(song_id) or \
            self.cache.path(song_id, bitrate)
        return Gio.File.new_for_path(str(path)).get_uri() if path else None

    def playable(self, song_id):
        """Whether the song plays from the phone: downloaded or cached."""
        return self.downloaded(song_id) or (
            not is_local(song_id) and self.cache.has(song_id))

    def cache_sink(self, path, status, headers):
        """The media proxy's tee hook (runs on its request thread)."""
        return None if self._closed else self.cache.sink(path, status, headers)

    def _cache_changed(self):
        GLib.idle_add(self._emit_changed, priority=GLib.PRIORITY_DEFAULT)

    def status(self, kind, item_id):
        """(state, songs on the phone, songs in the collection)."""
        if self.store.get(kind, item_id) is None:
            return NONE, 0, 0
        done, total = self.store.counts(kind, item_id)
        if done == total:
            return FINISHED, done, total
        mine = set(self.store.get(kind, item_id)["songs"])
        jobs = [job for job in self.downloader.jobs() if job.id in mine]
        failed = [job for job in jobs if job.state == FAILED]
        if self.downloader.blocked is not None or any(
                job.error != SPACE for job in failed) or self.folder_problem():
            return FAILING, done, total
        if failed:
            return FULL, done, total
        if jobs and all(job.state == PAUSED for job in jobs):
            return PAUSE, done, total
        if not self.downloader.allowed:
            return WAITING, done, total
        return WORKING, done, total

    # --- what the user asks for ---------------------------------------

    def download(self, kind, item_id, fresh):
        """Keep a collection on the phone; `fresh` is offline_sync.Fresh."""
        wanted, dropped = self.store.set_collection(
            kind, item_id, fresh.name, fresh.songs, fresh.changed, fresh.snapshot,
            self.quality.key)
        self._discard(dropped)
        self._enqueue(wanted)
        self.emit("changed")

    def remove(self, kind, item_id):
        """Take a collection off the phone at once. Returns a Removal
        for undo() or finish_removal(); the files stay until then."""
        removal = self.store.remove_collection(kind, item_id)
        if removal is not None:
            self.downloader.cancel_many(removal.dropped)
            self.emit("changed")
        return removal

    def undo(self, removal):
        self.undo_all([removal])

    def finish_removal(self, removal):
        """The user can no longer undo: delete the files nobody holds."""
        self._discard({i: e for i, e in removal.dropped.items()
                       if i not in self.store.songs})
        self.retry_space()

    # --- keeping up to date -------------------------------------------

    def sync(self, kinds=None):
        """Compare the collections (of these kinds, all without) with
        the server and download what is new, delete what no collection
        holds any more."""
        if not self._closed:
            self.updates.sync(kinds)

    def playlist_edited(self, playlist_id, ops):
        """The server took edits of the user's own of this playlist: the
        phone's copy shows them at once, also one that Undo may still
        bring back (docs/outbox.md)."""
        self.updates.outdate(PLAYLIST, playlist_id)
        if self.store.edit_playlist(playlist_id, ops):
            self.emit("changed")

    def _synced(self):
        self._resume_queue()
        self.retry_unpaused()
        self.extras.add_missing()

    def _apply(self, record, fresh):
        if self._closed or self.store.get(record["kind"], record["id"]) is None:
            return      # removed while the answer was on its way
        if self._wait_for_edit(record):
            return
        wanted, dropped = self.store.set_collection(
            record["kind"], record["id"], fresh.name, fresh.songs, fresh.changed,
            fresh.snapshot, self.quality.key)
        self._discard(dropped)
        self._enqueue(wanted)
        self.emit("changed")

    def _wait_for_edit(self, record):
        """Whether an edit of the playlist is on its way: the version just
        read may have it, and playlist_edited() would apply it twice. Read
        again once the edit is answered; offline, when the server is back."""
        sender, item_id = self.sender, record["id"]
        if record["kind"] != PLAYLIST or sender is None \
                or not sender.on_its_way(item_id):
            return False
        if not sender.offline:
            sender.when_settled(item_id, lambda: self.sync((PLAYLIST,)))
        return True

    def played(self, song, at=None):
        """The player counted a song as played (smart downloads). A local
        song is not on the server to download."""
        if not is_local(song["id"]):
            self.smart.played(song, at)

    def _liked_saved(self):
        """A song was liked or unliked: Liked Songs follow at once."""
        if self.store.get(LIKED, LIKED_ID) is not None:
            self.sync((LIKED,))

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
        if kind is None or not available:
            self.waiting_for = "Waiting for the server"
        elif policy == download_network.HOME:
            self.waiting_for = "Waiting for the home network"
        else:
            self.waiting_for = "Waiting for Wi-Fi"
        was = self.downloader.allowed
        self.downloader.set_allowed(allowed)
        if kind is not None and (not self._synced_once or allowed and not was):
            self._synced_once = True
            self.sync()
            self.smart.refresh()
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

    def _on_job(self, job):
        if self._closed:
            return GLib.SOURCE_REMOVE
        if job is not None and job.state == RUNNING:
            # Started or progress: no state shown changes, and every
            # song row listens to "changed".
            return GLib.SOURCE_REMOVE
        if job is not None and job.state == DONE:
            entry = self.store.songs.get(job.id)
            if entry is None or job.target != self.store.job_target(job.id):
                # Nobody wants it, or the server replaced the song with
                # another format while this file finished.
                unlink(self.downloader.root / job.target)
            elif fits(job, entry) and self.store.finish(
                    job.id, job.done, keep_old=self._again is not None):
                self.extras.add(job.id)
                self._unlink_stale()
                # Not kept twice.
                self.cache.forget(job.id)
            self._drop_finished(job)
        elif job is not None and job.state == FAILED and job.error == SPACE:
            self.failed_for_space(job.id)
        elif job is not None and job.state == FAILED and job.error == EXISTS:
            self.renamed_for_exists(job.id)
        blocked = self.downloader.blocked
        if blocked is not None and not self._block_reported:
            self._block_reported = True
            self.emit("problem", "Downloads are paused: " + (
                "sign in again to go on." if blocked.kind == AUTH
                else str(blocked)))
        elif blocked is None:
            self._block_reported = False
        # One "changed" for a burst of jobs (a whole collection queued):
        # every song row and Download button listens to it.
        if not self._change_pending:
            self._change_pending = True
            GLib.idle_add(self._emit_changed, priority=GLib.PRIORITY_DEFAULT)
        return GLib.SOURCE_REMOVE

    def _emit_changed(self):
        self._change_pending = False
        if not self._closed:
            self.emit("changed")
        return GLib.SOURCE_REMOVE

    def _on_streaming(self):
        GLib.idle_add(self.emit, "problem",
                      "The server doesn't allow downloads. Songs are saved "
                      "through streaming instead.",
                      priority=GLib.PRIORITY_DEFAULT)
