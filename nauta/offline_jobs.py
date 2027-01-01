"""The jobs of the download engine for the songs the index wants
(docs/offline.md): what to ask the server for, in which format, and the
files to delete when a song goes. A mixin of `nauta.offline.Offline`,
which holds the engine (`downloader`), the index (`store`), the request
source and the connection."""
import logging
import os
import threading
from pathlib import Path

from gi.repository import GLib
from phosh_toolkit import download_storage
from phosh_toolkit.download_fetch import EXISTS
from phosh_toolkit.download_queue import FAILED, Job

from nauta import offline_quality
from nauta.offline_names import DEPTH
from nauta.offline_requality import forget_place
from nauta.offline_store import entry_targets

log = logging.getLogger("nauta.offline")


class Jobs:
    def _enqueue(self, song_ids):
        names = self.store.names() if self.store.folder else None
        jobs, outdated, changed = [], [], False
        for song_id in song_ids:
            entry = self.store.songs.get(song_id)
            if entry is None:
                continue
            quality = offline_quality.lookup(entry.get("quality"))
            if quality.converted:
                if not entry.get("ext"):
                    if not self._format_known(song_id, quality):
                        # A job for the quality before would only fetch
                        # a file that is thrown away.
                        outdated.append(song_id)
                        continue
                    self.store.plan(song_id, self._codec)
                    changed = True
                size, resumable = None, False
                codec = "opus" if entry["ext"] == "opus" else "mp3"
                self._source.formats[song_id] = (codec, quality.bitrate)
            else:
                size, resumable = entry["size"] or None, True
                self._source.formats.pop(song_id, None)
            changed = self.store.place(song_id, names) or changed
            job = Job(song_id, self.store.job_target(song_id), size=size,
                      estimate=quality.estimate(entry.get("duration")) or None,
                      resumable=resumable)
            queued = self.downloader.get(song_id)
            if queued is not None and (queued.target, queued.size) != \
                    (job.target, job.size):
                # The server replaced the file while the old one waited,
                # or the quality changed.
                outdated.append(song_id)
            jobs.append(job)
        # Before the new jobs come: the queue takes no id twice.
        self.downloader.cancel_many(outdated)
        if changed:
            # Once for all songs: it writes the whole index (#199). After
            # a restart a file at its name is only known by its place.
            self.store.save()
        self._add(jobs)
        self._unlink_stale()

    def _add(self, jobs):
        """Queue `jobs` with one write of the queue file. The engine
        queues none of them when it refuses one target (a symbolic link
        that leads out of the user's folder): then the others go alone."""
        try:
            self.downloader.add_many(jobs)
        except ValueError:
            self.downloader.add_many([job for job in jobs if self._accepted(job)])

    def _accepted(self, job):
        try:
            download_storage.resolve(self.downloader.root, job.target)
        except ValueError as e:
            log.warning("download %s: %s", job.id, e)
            return False
        return True

    def renamed_for_exists(self, song_id):
        """A file appeared at the name of a song that went to the user's
        folder, after the name was chosen: the engine never replaces it
        (kind `exists`). The song gets the next free name and is queued
        again; the finished part is dropped rather than kept for
        `resume()`, which would wait for the user to remove their file.
        A stale notice (the song was queued again, finished or left the
        index meanwhile) does nothing, as for `failed_for_space`."""
        current = self.downloader.get(song_id)
        entry = self.store.songs.get(song_id)
        if current is None or current.state != FAILED \
                or current.error != EXISTS:
            return
        if entry is None or entry["done"]:
            self.downloader.cancel(song_id)
            return
        log.info("download %s: its name is taken, choosing another", song_id)
        self.downloader.cancel(song_id)
        forget_place(entry)
        self._enqueue([song_id])

    def _format_known(self, song_id, quality):
        """Whether the server has said what it converts to; if not, ask
        it once (on a thread) and queue again when it answered."""
        if self._codec is not None:
            return True
        if not self._probing and self.downloader.allowed:
            self._probing = True
            threading.Thread(
                target=self._probe, args=(song_id, quality.bitrate),
                daemon=True, name="download-format").start()
        return False

    def _probe(self, song_id, bitrate):
        try:
            codec = self._source.probe(song_id, bitrate)
        except Exception as e:      # the next sync asks again
            log.info("download format: %s", e)
            codec = None
        GLib.idle_add(self._probed, codec, priority=GLib.PRIORITY_DEFAULT)

    def _probed(self, codec):
        self._probing = False
        if self._closed:
            return GLib.SOURCE_REMOVE
        if codec is None:
            # Ask again later, with growing pauses.
            wait = min(30 * 2 ** self._probe_failures, 600)
            self._probe_failures += 1
            GLib.timeout_add_seconds(wait, self._probe_again)
        else:
            self._probe_failures = 0
            self._codec = codec
            self._resume_queue()
        return GLib.SOURCE_REMOVE

    def _probe_again(self):
        if not self._closed:
            self._resume_queue()
        return GLib.SOURCE_REMOVE

    def _resume_queue(self):
        """Queue what the index wants and the queue does not have; drop
        queued jobs nobody wants (also those of songs that are complete
        again: Download Again was undone)."""
        unwanted = []
        for job in self.downloader.jobs():
            entry = self.store.songs.get(job.id)
            if entry is None or entry["done"]:
                unwanted.append(job.id)
        self.downloader.cancel_many(unwanted)
        self._enqueue(self.store.unfinished())

    def _discard(self, dropped):
        """Delete the files of songs no collection holds."""
        self.downloader.cancel_many(dropped)
        for song_id, entry in dropped.items():
            self._source.formats.pop(song_id, None)
            for target in entry_targets(song_id, entry):
                remove(self.root, target)
        self.extras.discard(dropped)
        # There may be room for the index now. Once closed (a toast with
        # Undo outlives its account), the index is the next manager's.
        if not self._closed:
            self._save_again()

    def _save_again(self):
        """Save the index if that failed before (a full disk), and then
        delete the files and the records that waited for it, also when
        another change was saved first."""
        if self.store.unsaved:
            self.store.save()
        self._drop_taken()
        self._unlink_stale()

    def _unlink_stale(self):
        """Delete the files the index has left behind."""
        for target in self.store.take_stale():
            remove(self.root, target)


def remove(root, target):
    """Delete a song file the app wrote. In a folder of the user's (an
    absolute target) the album and artist folders that became empty
    go too, never the folder itself and never a folder that holds
    anything else (rmdir refuses)."""
    path = Path(root) / target
    unlink(path)
    if Path(target).is_absolute():
        for parent in list(path.parents)[:DEPTH]:
            try:
                parent.rmdir()
            except OSError:
                break


def unlink(path):
    """Delete a file that may be gone."""
    try:
        os.unlink(path)
    except OSError:
        pass
