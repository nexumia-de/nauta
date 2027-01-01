"""Songs that got their name in the user's download folder and that the
index does not know as finished yet (docs/offline.md): the app may be
closed or killed before the main loop hears of them. The record is
written before the job leaves the queue file, so the next start tells
the app's file from one the user put at that name. No GTK."""
import json
import logging
import os
import stat
import threading
from pathlib import Path

from phosh_toolkit.download_queue import Job, Queue

from nauta.offline_jobs import remove
from nauta.offline_places import where

log = logging.getLogger("nauta.offline")

VERSION = 1


class Finished:
    """The record, one small file: song id -> folder, target, size and
    resumable (of the job) and bytes (of the file). It is empty but for
    the moments between a song's last byte and the index. Used by the
    engine's workers and the main loop."""

    def __init__(self, path):
        self.path = Path(path)
        self._lock = threading.Lock()
        self._songs = {}
        # Jobs whose song the index has, but not on the disk yet: their
        # records go after the next save that works (main loop only).
        self.taken = []
        try:
            data = json.loads(self.path.read_text())
            if data["version"] == VERSION:
                self._songs = {
                    str(i): {"folder": str(s["folder"]), "target": str(s["target"]),
                             "size": s["size"], "resumable": bool(s["resumable"]),
                             "bytes": int(s["bytes"])}
                    for i, s in data["songs"].items()}
        except FileNotFoundError:
            pass
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            log.warning("finished songs: %s", e)

    def add(self, job, folder):
        try:
            size = (Path(folder) / job.target).lstat().st_size
        except OSError:
            return
        with self._lock:
            self._songs[job.id] = {
                "folder": str(folder), "target": job.target, "size": job.size,
                "resumable": job.resumable, "bytes": size}
            self._save()

    def drop(self, song_id, target):
        """The index knows what became of this file."""
        with self._lock:
            song = self._songs.get(song_id)
            if song is not None and song["target"] == target:
                del self._songs[song_id]
                self._save()

    def songs(self):
        """[(the finished job, its folder)]"""
        with self._lock:
            return [(Job(i, s["target"], size=s["size"], resumable=s["resumable"],
                         done=s["bytes"]), s["folder"])
                    for i, s in self._songs.items()]

    def _save(self):
        try:
            if not self._songs:
                self.path.unlink(missing_ok=True)
                return
            temporary = self.path.with_suffix(".tmp")
            with open(temporary, "w") as f:
                json.dump({"version": VERSION, "songs": self._songs}, f)
                f.flush()
                os.fsync(f.fileno())
            os.replace(temporary, self.path)
        except OSError as e:        # a full disk must not end a worker
            log.warning("finished songs not saved: %s", e)


class FolderQueue(Queue):
    """The engine's queue for the user's folder. The engine takes a job
    out with remove() when its file is complete (a cancelled one with
    remove_many() or clear()); `published` says the file is its own."""

    def __init__(self, path, finished, folder):
        super().__init__(path)
        self._finished = finished
        self._folder = folder

    def remove(self, job_id):
        job = self.get(job_id)
        if job is not None and job.published:
            self._finished.add(job, self._folder)
        return super().remove(job_id)


class TakeFinished:
    """A mixin of `nauta.offline.Offline`, which holds the record
    (`finished`), the index (`store`) and `_again`."""

    def _take_finished(self):
        """Hand the recorded songs to the index; call it while no engine
        works in their folder."""
        for job, folder in self.finished.songs():
            self._take(job, folder)
            self._drop_finished(job)

    def _drop_finished(self, job):
        """The index has the song; its record goes as soon as the disk
        says so as well."""
        self.finished.taken.append(job)
        self._drop_taken()

    def _drop_taken(self):
        if not self.store.unsaved:
            taken, self.finished.taken = self.finished.taken, []
            for job in taken:
                self.finished.drop(job.id, job.target)

    def _take(self, job, folder):
        entry, path = self.store.songs.get(job.id), Path(folder) / job.target
        placed = entry is not None and where(entry) == folder \
            and entry.get("path") == job.target
        if placed and entry["done"]:
            return      # closed right after the index was written
        # With the folder away (a card taken out) the record is believed,
        # as the index is for every other song in it.
        if os.path.isdir(folder) and not _is_file(path, job.done):
            return      # deleted or replaced by the user meanwhile
        if placed and fits(job, entry):
            log.info("download %s: finished before the app was closed", job.id)
            self.store.finish(job.id, job.done, keep_old=self._again is not None)
        elif self.store.readable and str(path) not in self.store.own_files():
            # Nobody wants it any more. Not after a broken index: it may
            # still be wanted.
            remove(self.root, str(path))


def fits(job, entry):
    """Whether the finished job was for the file the server has now (a
    conversion has no length to tell)."""
    return job.size == ((entry["size"] or None) if job.resumable else None)


def _is_file(path, size):
    try:
        found = path.lstat()
    except OSError:
        return False
    return stat.S_ISREG(found.st_mode) and found.st_size == size
