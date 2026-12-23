"""The folder the user chose for downloads (docs/offline.md): the
engine that works in it, whether it is there, and the free space of its
disk. A mixin of `nauta.offline.Offline`, which holds the engine
(`downloader`), the index (`store`) and the account."""
import logging
import os
from pathlib import Path

from gi.repository import GLib
from phosh_toolkit import download_fetch, download_storage
from phosh_toolkit.downloads import FOLDER, Downloader

from nauta.offline_finished import FolderQueue
from nauta.offline_places import where

log = logging.getLogger("nauta.offline")

# Seconds between two looks at whether the folders are there.
CHECK_EVERY = 10


class Folder:
    def _make_downloader(self, workers):
        """The engine for the folder the index says; its queue is kept
        in the app's directory in either case."""
        folder = self.store.folder
        return Downloader(
            Path(folder) if folder else self.root, self._source.open,
            # Default priority for every hand-off to the main loop: an idle
            # source never runs while slow frames keep the window
            # redrawing (phosh-toolkit docs/downloads.md, #98).
            notify=lambda job: GLib.idle_add(
                self._on_job, job, priority=GLib.PRIORITY_DEFAULT),
            workers=workers, state_dir=self.root, external=bool(folder),
            used=self._used if folder else None,
            queue=FolderQueue(self.root / "queue.json", self.finished, folder)
            if folder else None)

    def _used(self):
        """What the downloads take, counted by the engine against the
        space limit: the app's own directory (index, covers, lyrics,
        songs kept there) and the songs and unfinished files in the
        user's folder, but never the user's other files."""
        parts = 0
        for job in self.downloader.jobs():
            try:
                parts += download_fetch.part_path(
                    self.downloader.root / job.target).lstat().st_size
            except OSError:
                pass
        return download_storage.used(self.root) + self.store.external_bytes() + parts

    def apply_folder(self):
        """The account's download folder is in force from now on, for
        songs not finished yet; finished songs stay where they are
        (move_downloads() moves them). Returns whether it changed."""
        folder = self.connection.account.download_folder or None
        if folder == self.store.folder:
            return False
        old = self.downloader
        allowed = old.allowed
        # What the old engine started is cancelled with its part files.
        old.cancel_all()
        old.stop()
        # Before the songs still to come are placed in the new folder.
        self._take_finished()
        self.store.folder = folder
        self.downloader = self._make_downloader(old.workers)
        self.downloader.limit = old.limit
        self.downloader.set_allowed(allowed)
        self._block_reported = False
        self.check_folders()
        self._resume_queue()
        self.downloader.start()
        self.emit("changed")
        return True

    # --- is it there ----------------------------------------------------

    def check_folders(self):
        """Look at the folders the songs are in and the one for new
        downloads: a card that was taken out makes its songs count as not
        downloaded until it is back."""
        store = self.store
        folders = {where(e) for e in list(store.songs.values())}
        folders |= {where(e["old"]) for e in list(store.songs.values())
                    if e.get("old")}
        gone = {d for d in folders if d and not os.path.isdir(d)}
        problem = download_storage.root_problem(store.folder) \
            if store.folder else None
        if gone == store.unavailable and problem == self._folder_problem:
            return
        back = self._folder_problem is not None and problem is None
        store.unavailable, self._folder_problem = gone, problem
        if back:
            # The card is back: the waiting downloads go on.
            self.retry_unpaused()
        self.emit("changed")

    def _on_check(self):
        if not self._closed:
            self.check_folders()
        return GLib.SOURCE_CONTINUE

    def folder_problem(self):
        """Why downloads wait for their folder (the card is out, the
        folder is read-only), or None."""
        blocked = self.downloader.blocked
        if blocked is not None and getattr(blocked, "kind", None) == FOLDER:
            return str(blocked)
        return self._folder_problem

    def retry_folder(self):
        """Look again now and let the waiting downloads go on."""
        self.check_folders()
        self.retry_unpaused()
        self.emit("changed")
