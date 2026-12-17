"""Move Downloads (docs/offline.md): the songs that are finished go to
the folder chosen now, one at a time. A mixin of `nauta.offline.Offline`.

The order keeps every song playable: the copy is written under a hidden
name and renamed, the index is changed on the main loop, and only then
the old file is deleted. A stop, a lost card or a crash leaves songs
either at the old or at the new place, never in neither."""
import logging
import os
import shutil
import threading
from pathlib import Path

from gi.repository import GLib
from phosh_toolkit import download_publish

PUBLISH_TRIES = 20

log = logging.getLogger("nauta.offline")


class Moved:
    """What a move did: songs moved, songs that could not be, whether it
    was stopped."""

    def __init__(self):
        self.moved = 0
        self.failed = 0
        self.stopped = False
        self.problem = ""


class Move:
    def movable(self):
        """Ids of the finished songs that are not in the folder chosen
        now and can be reached."""
        return self.store.movable()

    def move_downloads(self, progress, finished):
        """Move the finished songs to the folder for new downloads in a
        worker thread. `progress(done, total)` and `finished(Moved)`
        are called on the main loop. Returns the thread's stop()
        function."""
        total = len(self.movable())
        result, stop = Moved(), threading.Event()
        threading.Thread(
            target=self._move, args=(result, stop, total, progress, finished),
            daemon=True, name="download-move").start()
        return stop.set

    def _move(self, result, stop, total, progress, finished):
        names = self._on_main(self.store.names)
        for song_id in self._on_main(self.movable):
            if stop.is_set() or self._closed:
                result.stopped = True
                break
            try:
                if self._move_one(song_id, names):
                    result.moved += 1
            except OSError as e:
                result.failed += 1
                result.problem = str(e)
                log.info("move %s: %s", song_id, e)
                if self.store.folder and not os.path.isdir(self.store.folder):
                    break       # the card went away: the rest waits
            GLib.idle_add(progress, result.moved + result.failed, total,
                          priority=GLib.PRIORITY_DEFAULT)
        GLib.idle_add(self._moved, result, finished,
                      priority=GLib.PRIORITY_DEFAULT)

    def _move_one(self, song_id, names):
        plan = self._on_main(lambda: self.store.plan_move(song_id, names))
        if plan is None:
            return False
        source, target, folder, rel = plan
        if not Path(source).is_file():
            return False
        if folder:
            # The folder itself must be there: never made on a card
            # that is out.
            if not Path(folder).is_dir():
                raise FileNotFoundError("The download folder is not there")
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        part = target.with_name("." + target.name + ".part")
        try:
            with open(source, "rb") as src, open(part, "wb") as dst:
                shutil.copyfileobj(src, dst, 1024 * 1024)
                dst.flush()
                os.fsync(dst.fileno())
            target, rel = self._publish(song_id, part, target, folder, rel,
                                        names)
        except OSError:
            part.unlink(missing_ok=True)
            raise
        if target is None:
            part.unlink(missing_ok=True)
            return False        # the song stays where it is
        kept = self._on_main(
            lambda: self.store.commit_move(song_id, source, folder, rel))
        if not kept:
            try:
                target.unlink()
            except OSError:
                pass
            return False
        self._on_main(self._unlink_stale)
        return True

    def _publish(self, song_id, part, target, folder, rel, names):
        """Give the finished copy its name without replacing a file
        that is there now (toolkit `publish_new`). A taken name in the
        user's folder is left alone and the next free one is tried; a
        taken name below the app's own directory, or no free name, is
        a refusal: (None, None) and the song stays at its old place."""
        for _ in range(PUBLISH_TRIES):
            try:
                download_publish.publish_new(part, target)
                return target, rel
            except FileExistsError:
                log.info("move %s: %s appeared, trying another name",
                         song_id, target.name)
            if not folder:
                return None, None
            plan = self._on_main(lambda: self.store.plan_move(song_id, names))
            if plan is None:
                return None, None
            target, rel = plan[1], plan[3]
            target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        return None, None

    def _moved(self, result, finished):
        if not self._closed:
            self.retry_space()
            finished(result)
        return GLib.SOURCE_REMOVE

    def _on_main(self, call):
        """Run `call` on the main loop and wait for its result (from a
        worker thread)."""
        done, box = threading.Event(), []

        def run():
            try:
                box.append(call())
            finally:
                done.set()
            return GLib.SOURCE_REMOVE
        GLib.idle_add(run, priority=GLib.PRIORITY_DEFAULT)
        while not done.wait(0.5):
            if self._closed:
                raise OSError("closed")
        return box[0] if box else None
