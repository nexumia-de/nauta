"""What the user manages of the downloads (docs/offline.md): quality,
space limit, what the collections take, pause, retry, remove all. A mixin
of `nauta.offline.Offline`, which holds the engine, the index and the
connection used here."""
import shutil

from phosh_toolkit import download_storage
from phosh_toolkit.download_fetch import SPACE
from phosh_toolkit.download_queue import FAILED, PAUSED, RUNNING

from nauta import offline_quality, settings
from nauta.offline_store import LIKED, PLAYLIST, SMART, SMART_ID

# Download states of a collection, for the Download button: waiting for
# a network, for room (FULL), paused by the user, or failing.
NONE, WORKING, WAITING, FAILING, FINISHED, FULL, PAUSE = (
    "none", "working", "waiting", "failed", "done", "full", "paused")


class Manage:
    @property
    def quality(self):
        return offline_quality.lookup(self.connection.account.download_quality)

    # --- space limit ----------------------------------------------------

    def apply_limit(self):
        """The account's space limit is in force from now on; songs that
        waited for space may fit."""
        self.downloader.limit = offline_quality.limit_bytes(
            self.connection.account.download_limit)
        self.retry_space()

    def retry_space(self):
        """Queue the songs that waited for space again (the limit was
        raised, files were removed); those that still do not fit fail
        at once. A song downloading now may have measured the room
        before it grew: if it fails for space, it gets one more try
        (retry_measured_early)."""
        jobs = self.downloader.jobs()
        waited = [job.id for job in jobs
                  if job.state == FAILED and job.error == SPACE]
        self._measured_early &= {job.id for job in jobs}
        self._measured_early |= {job.id for job in jobs if job.state == RUNNING}
        # Their next run measures the room as it is now.
        self._measured_early -= set(waited)
        self.downloader.resume_many(waited)
        self.emit("changed")

    def failed_for_space(self, song_id):
        """The engine said a song failed for space. The notice reaches
        the main loop later and may be out of date: when the song was
        queued again meanwhile (retry_space) or left the queue, nothing
        is done; a new run that fails sends a new notice (#96). Otherwise
        the song gets one more try if it measured the room early, or
        smart downloads make room for it, with what is missing now."""
        current = self.downloader.get(song_id)
        if current is None or current.state != FAILED \
                or current.error != SPACE:
            return
        if not self.retry_measured_early(current) \
                and not self.free_cache(current):
            self.smart.make_room(current)

    def free_cache(self, job):
        """A download lacks room on the disk: songs of the play cache go
        first, the least recently played first (never a download), when
        the user allows it. Returns whether room was made."""
        account = self.connection.account
        need = job.missing or job.size or job.estimate or 1
        short = download_storage.free(self.downloader.root) \
            - self.downloader.reserve < need
        if not (account.free_up_space and short and self.cache.total()):
            return False
        if not self.cache.free(need):
            return False
        self.retry_space()
        return True

    def retry_measured_early(self, job):
        """A song waits for space (the engine's current job): queue it
        again if it was downloading when the room last grew. Returns
        whether it did."""
        if job.id not in self._measured_early:
            return False
        self._measured_early.discard(job.id)
        self.downloader.resume(job.id)
        return True

    def missing(self, kind, item_id):
        """Bytes of room a collection still lacks for its unfinished
        songs (an estimate for converted ones)."""
        need = self.store.needed(kind, item_id, offline_quality.lookup)
        room = download_storage.room(
            self.downloader.used(), download_storage.free(self.downloader.root),
            self.downloader.limit)
        return max(0, need - room)

    # --- storage ----------------------------------------------------------

    def storage(self):
        """Bytes: what the downloads of this account take on disk, what
        the cache takes, what is free and the disk's size."""
        folder = self.downloader.root
        usage = shutil.disk_usage(folder if folder.is_dir() else self.root)
        smart = self.store.freed_by(SMART, SMART_ID)
        own = download_storage.used(self.root) + self.store.external_bytes()
        plays = self.cache.total()
        return {"downloads": max(0, own - smart),
                "smart": smart, "plays": plays,
                "cache": max(0, download_storage.used(settings.cache_dir()) - plays),
                "free": usage.free, "total": usage.total}

    # --- quality ----------------------------------------------------------

    def apply_quality(self):
        """The account's download quality is in force from now on for
        songs not yet downloaded. Returns how many finished songs are in
        another quality (Download Again)."""
        self.store.retarget_unfinished(self.quality.key)
        self._resume_queue()
        return self.store.other_quality(self.quality.key)

    def download_again(self):
        """Download every song in the quality chosen now. The old files
        stay and play until their new ones are complete and the user can
        no longer undo it (finish_again). Returns a Change, or None."""
        change = self.store.requalify(self.quality.key)
        if change is not None:
            self._again = change
            self._resume_queue()
            self.emit("changed")
        return change

    def undo_again(self, change):
        self.store.revert(change)
        self._again = None
        self._unlink_stale()
        self._resume_queue()
        self.emit("changed")

    def finish_again(self, change):
        if self._again is not change:
            # A newer Download Again holds the old files for its Undo;
            # its own toast releases them.
            return
        self._again = None
        self.store.release_old()
        self._unlink_stale()
        self.emit("changed")

    # --- what is there ------------------------------------------------------

    def own_collections(self):
        """The collection records the user downloaded: not the smart
        downloads, which have their own switch."""
        return [record for record in self.store.collections.values()
                if record["kind"] != SMART]

    def remove_all(self):
        """Take every collection the user downloaded off the phone at
        once. Returns the removals for undo_all() or finish_all(); the
        files stay until then."""
        removals = [self.remove(record["kind"], record["id"])
                    for record in self.own_collections()]
        return [r for r in removals if r is not None]

    def undo_all(self, removals):
        for removal in reversed(removals):
            self.store.restore(removal)
        self._resume_queue()
        self.emit("changed")
        # What the user edits may have changed since; no sync read it.
        kinds = {r.record["kind"] for r in removals} & {PLAYLIST, LIKED}
        if kinds:
            self.sync(kinds)

    def finish_all(self, removals):
        for removal in removals:
            self.finish_removal(removal)

    def collections(self):
        """One dict per downloaded collection for the lists: kind, id,
        name, songs, done, bytes (what removing it frees), state, the
        reason of a failure, bytes missing."""
        found = []
        for record in self.own_collections():
            kind, item_id = record["kind"], record["id"]
            state, done, total = self.status(kind, item_id)
            found.append({
                "kind": kind, "id": item_id, "name": record["name"],
                "state": state, "done": done, "songs": total,
                "bytes": self.store.freed_by(kind, item_id),
                "reason": self.reason(kind, item_id),
                "missing": self.missing(kind, item_id) if state == FULL else 0})
        return found

    def reason(self, kind, item_id):
        """Why a song of the collection failed, in the server's or the
        engine's words; "" if none did."""
        mine = set(self.store.get(kind, item_id)["songs"])
        for job in self.downloader.jobs():
            if job.id in mine and job.state == FAILED and job.error != SPACE:
                return job.message
        return ""

    def pause_collection(self, kind, item_id):
        self.downloader.pause_many(self._jobs_of(kind, item_id))
        self.emit("changed")

    def resume_collection(self, kind, item_id):
        """Run the paused, failed and waiting songs again, which also
        clears `blocked`. Only these: resume() without an id would also
        run what other collections paused."""
        self.downloader.resume_many(self._jobs_of(kind, item_id))
        self.emit("changed")

    def retry_unpaused(self):
        """Run the failed and waiting songs again at once and clear
        `blocked`, but leave the songs the user paused."""
        ids = [job.id for job in self.downloader.jobs() if job.state != PAUSED]
        # As in Uploads.resume_unpaused(): an empty list leaves `blocked`.
        self.downloader.resume_many(ids or [""])

    def _jobs_of(self, kind, item_id):
        """The ids of the collection's songs that are in the queue."""
        mine = set(self.store.get(kind, item_id)["songs"])
        return [job.id for job in self.downloader.jobs() if job.id in mine]
