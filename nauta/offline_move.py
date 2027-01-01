"""Move Downloads (docs/offline.md): the songs that are finished go to
the folder chosen now, one at a time. A mixin of `nauta.offline.Offline`.

The order keeps every song playable: the toolkit's `copy_new()` writes
the copy under a hidden name and renames it, the index is changed on the
main loop, and only then the old file is deleted. A stop, a lost card or
a crash leaves songs either at the old or at the new place, never in
neither."""
import logging
import os
import threading

from gi.repository import GLib
from phosh_toolkit import download_publish

from nauta.offline_jobs import unlink

NAME_TRIES = 20

# One move at a time, also after the account was opened again: a stopped
# one may still sync its last song when the next starts, and two
# copy_new() to one name remove each other's files.
_moving = threading.Lock()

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
            target=self._move_alone,
            args=(result, stop, total, progress, finished),
            daemon=True, name="download-move").start()
        return stop.set

    def _move_alone(self, *args):
        with _moving:
            self._move(*args)

    def _move(self, result, stop, total, progress, finished):
        def stopped():
            return stop.is_set() or self._closed

        names = self._on_main(self.store.names)
        for song_id in self._on_main(self.movable):
            if stopped():
                result.stopped = True
                break
            try:
                if self._move_one(song_id, names, stopped):
                    result.moved += 1
            except InterruptedError:    # an OSError: a stop, no failure
                result.stopped = True
                break
            except OSError as e:
                result.failed += 1
                result.problem = str(e)
                log.info("move %s: %s", song_id, e)
                if self.store.unsaved or self.store.folder \
                        and not os.path.isdir(self.store.folder):
                    # The disk of the index is full, or the card went
                    # away: the rest waits.
                    break
            GLib.idle_add(progress, result.moved + result.failed, total,
                          priority=GLib.PRIORITY_DEFAULT)
        GLib.idle_add(self._moved, result, finished,
                      priority=GLib.PRIORITY_DEFAULT)

    def _move_one(self, song_id, names, stopped):
        """Move one song; False if it stays where it is. A taken name
        is never replaced: in the user's folder the next free one is
        planned, below the app's own directory the song stays."""
        for _ in range(NAME_TRIES):
            plan = self._on_main(lambda: self.store.plan_move(song_id, names))
            if plan is None:
                return False
            source, target, folder, rel = plan
            if not source.is_file():
                return False
            try:
                # Never makes the root itself, on a card that is out.
                download_publish.copy_new(source, target, stopped,
                                          root=folder or self.store.root)
            except FileExistsError:
                log.info("move %s: the name is taken", song_id)
                if not folder:
                    return False
                continue
            return self._commit(song_id, source, target, folder, rel)
        return False

    def _commit(self, song_id, source, target, folder, rel):
        """The copy is on the disk: the index gets its place and the old
        file goes, or the copy if the song changed meanwhile."""
        def commit():
            try:
                return self.store.commit_move(song_id, source, folder, rel)
            except OSError:
                # Here, not in the worker: it gives up waiting when the
                # account closes, and the index may still take the copy.
                unlink(target)
                raise
        if not self._on_main(commit):
            unlink(target)
            return False
        self._on_main(self._unlink_stale)
        return True

    def _moved(self, result, finished):
        if not self._closed:
            self.retry_space()
            finished(result)
        return GLib.SOURCE_REMOVE

    def _on_main(self, call):
        """Run `call` on the main loop and wait for its result (from a
        worker thread), which may be its OSError."""
        done, box, failed = threading.Event(), [], []

        def run():
            try:
                box.append(call())
            except OSError as e:
                failed.append(e)
            finally:
                done.set()
            return GLib.SOURCE_REMOVE
        GLib.idle_add(run, priority=GLib.PRIORITY_DEFAULT)
        while not done.wait(0.5):
            if self._closed:
                raise OSError("closed")
        if failed:
            raise failed[0]
        return box[0] if box else None
