"""Songs only on this phone copied to the server's music folder
(docs/uploads.md): what to send and where to, phosh_toolkit's upload
engine joined to the connection and the main loop, and the wait for the
server's library to show them. No widgets."""
import logging
import threading
from dataclasses import dataclass

from gi.repository import GLib, GObject
from phosh_toolkit import tasks, upload_channel
from phosh_toolkit.download_queue import (DONE, FAILED, PAUSED, QUEUED,
                                          RUNNING, Queue)
from phosh_toolkit.download_storage import safe_name
from phosh_toolkit.http import AUTH, NETWORK, PROXY_LOGIN, HttpError
from phosh_toolkit.route import LOCAL, REMOTE
from phosh_toolkit.uploads import EXISTS, SOURCE, Uploader, UploadJob

from nauta import keyring, upload_scan
from nauta.local_library import UNKNOWN, is_local
from nauta.upload_store import Sent

log = logging.getLogger("nauta.uploads")

# States of a Batch.
FAILING, PAUSE, WAITING, WORKING, SENT = "failing", "paused", "waiting", \
    "working", "sent"
REASONS = {EXISTS: "Another file with this name is on the server",
           SOURCE: "The file is no longer on this phone"}


def target(song, album_artist=None):
    """Where a local song goes below the upload folder:
    <Album Artist>/<Album>/<disc>-<track> <Title>.<ext>. A song without a
    track number keeps its title alone, which for a file without tags is
    its name: Navidrome shows such a file by its name as well."""
    track = int(song.get("track") or 0)
    title = song.get("title") or UNKNOWN
    if track:
        title = f"{int(song.get('discNumber') or 1)}-{track:02d} {title}"
    return "/".join((safe_name(album_artist or song.get("artist") or UNKNOWN),
                     safe_name(song.get("album") or UNKNOWN),
                     safe_name(title, song.get("suffix") or "")))


@dataclass
class Batch:
    """The uploads of one album, as the list shows them: `folder` is
    their folder on the server, `done` of `total` songs are there."""
    folder: str
    ids: list
    done: int = 0
    total: int = 0
    state: str = SENT
    reason: str = ""
    fraction: float = 0.0

    @property
    def name(self):
        return self.folder.rpartition("/")[2]

    @property
    def artist(self):
        return self.folder.partition("/")[0]


def batches(jobs, sent, allowed=True, blocked=None):
    """[Batch] of the queued `jobs` and the `sent` songs {id: target}."""
    found, by_folder = {}, {}

    def batch(path):
        folder = path.rpartition("/")[0]
        return found.setdefault(folder, Batch(folder, []))
    for song_id, path in sent.items():
        one = batch(path)
        one.ids.append(song_id)
        one.done += 1
        one.total += 1
    for job in jobs:
        one = batch(job.target)
        one.ids.append(job.id)
        one.total += 1
        by_folder.setdefault(one.folder, []).append(job)
    for one in found.values():
        mine = by_folder.get(one.folder, [])
        part = sum(j.done / j.total for j in mine if j.state == RUNNING and j.total)
        one.fraction = (one.done + part) / one.total
        failed = next((j for j in mine if j.state == FAILED), None)
        again = next((j for j in mine if j.state == QUEUED and j.error), None)
        if not mine:
            one.state = SENT
        elif blocked is not None:
            one.state, one.reason = FAILING, blocked_reason(blocked)
        elif failed is not None:
            one.state = FAILING
            one.reason = REASONS.get(failed.error) or failed.message
        elif all(j.state == PAUSED for j in mine):
            one.state = PAUSE
        elif not allowed:
            one.state = WAITING
        else:
            one.state = WORKING
            if again is not None and not any(j.state == RUNNING for j in mine):
                one.reason = again.message
    return list(found.values())


def blocked_reason(error):
    if error.kind == AUTH:
        return "The upload folder refused the login"
    return str(error)


class Uploads(GObject.Object):
    """The uploads of the signed-in account in `root`. `offline`
    (nauta.offline.Offline) says on which networks they may run: the same
    as downloads. `local` is nauta.local_music.LocalMusic. `scanned()` is
    called when the server has scanned its folder after an upload.

    Signals: "changed" when an upload moved on or the folder is another;
    "progress" while a file is sent; "problem" (message) for something the
    user should read once."""
    __gsignals__ = {
        "changed": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "progress": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "problem": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
    }

    def __init__(self, connection, offline, local, root, scanned=lambda: None):
        super().__init__()
        self.connection = connection
        self.offline = offline
        self.local = local
        self.sent = Sent(root / "uploaded.json")
        self._scanned = scanned
        self._closed = threading.Event()
        self._watching = False      # a thread waits for the server's scan
        self._fresh = False         # songs were sent since it looked last
        self._change_pending = False
        self._block_reported = False
        self._folder_known = False  # the folder's login has been read
        self._configuring = 0       # counts the calls of configure()
        self.uploader = Uploader(root, self._no_folder, self._notify,
                                 Queue(root / "uploads.json", job_type=UploadJob))
        self._handlers = [
            (offline, offline.connect("changed", lambda o: self._update())),
            (connection, connection.connect("state-changed", self._on_state))]
        self.configure()
        self.uploader.start()

    def close(self):
        self._closed.set()
        for obj, handler in self._handlers:
            obj.disconnect(handler)
        self._handlers = []
        self.uploader.stop()

    # --- the upload folder --------------------------------------------------

    @property
    def configured(self):
        return bool(self.connection.account.upload_url)

    def configure(self):
        """The upload folder is new (start, Preferences): what stopped
        the uploads may be repaired. Its login is read in a worker, since
        a locked keyring prompts first (#243); until then nothing is sent
        at the start, and later the folder before goes on. The music
        server's login is asked for first (#244): one prompt at a time."""
        self._configuring += 1
        if not self.configured:
            self._use_folder(self._no_folder, False)
            return
        configuring = self._configuring
        http = self.connection.api.http
        url = self.connection.account.upload_url
        credentials = upload_channel.Credentials.of(
            keyring.KEYRING, self.connection.account)

        def ask():
            # Closed by a dismissed prompt of the start: no second one.
            if self._closed.is_set():
                return "", ""
            return credentials.get()

        def read(login, error):
            # Of two folders the newer one counts.
            if self._closed.is_set() or configuring != self._configuring:
                return
            # get() raises nothing for a keyring that does not answer.
            user, password = login if error is None else ("", "")
            self._use_folder(
                upload_channel.Folder(http, url, user, password), True)
        tasks.Answer(ask, read, after=self.connection.start)

    def _use_folder(self, send, known):
        self.uploader.send = send
        self._folder_known = known
        self._update()
        if self.uploader.blocked is not None:
            self.resume_unpaused()
        self._changed()

    @staticmethod
    def _no_folder(*_args, **_kwargs):
        raise HttpError(AUTH, "No upload folder")

    def _update(self):
        self.uploader.set_allowed(self._folder_known and self.offline.downloader.allowed)

    def _on_state(self, connection, *_):
        self._update()
        # The proxy's login was renewed, or is asked for again.
        blocked = self.uploader.blocked
        if self._online() and blocked is not None and blocked.kind == PROXY_LOGIN:
            self.resume_unpaused()
        self._watch()

    def _online(self):
        return self.connection.state in (LOCAL, REMOTE)

    @property
    def waiting_for(self):
        if not self.configured:
            return "Waiting for an upload folder"
        if not self._folder_known:
            return "Waiting for the keyring"
        return self.offline.waiting_for

    # --- what can be sent -------------------------------------------------

    def offered(self, songs):
        """Those of `songs` that are only on this phone as far as the app
        knows, and not on their way already; each once, a playlist may
        hold a song twice."""
        songs = list({s["id"]: s for s in songs if is_local(s.get("id"))
                      and s["id"] in self.local.songs}.values())
        if not songs:
            return []
        known = set(self.local.aliases.values()) | self.sent.ids | {
            job.id for job in self.uploader.jobs()}
        return [s for s in songs if s["id"] not in known]

    def add(self, songs):
        """Queue these local songs, each once; how many were new."""
        jobs = []
        for song in songs:
            song = self.local.songs.get(song["id"])
            if song is None:
                continue
            album = self.local.albums.get(song.get("albumId")) or {}
            jobs.append(UploadJob(
                song["id"], song["path"], target(song, album.get("artist")),
                song.get("size")))
        return sum(self.uploader.add_many(jobs))

    # --- the list -------------------------------------------------------------

    def batches(self):
        return batches(self.uploader.jobs(), self.sent.songs,
                       self.uploader.allowed, self.uploader.blocked)

    def retry(self, batch):
        """Run its paused and failed songs again, which also clears
        `blocked`; what the user paused in other albums stays paused."""
        self.uploader.resume_many(batch.ids)

    def resume_unpaused(self):
        """What stopped the uploads may be repaired: clear `blocked` and
        run the waiting and failed songs again, but leave the songs the
        user paused."""
        ids = [job.id for job in self.uploader.jobs() if job.state != PAUSED]
        # An empty list would leave `blocked`; an id that is not in the
        # queue only clears it.
        self.uploader.resume_many(ids or [""])

    def pause(self, batch):
        self.uploader.pause_many(batch.ids)

    def cancel(self, batch):
        """Take what is not on the server yet out of the queue, or a sent
        album out of the list. What undo() needs."""
        jobs = [j for j in self.uploader.jobs() if j.id in batch.ids]
        self.uploader.cancel_many(job.id for job in jobs)
        sent = self.sent.remove(batch.ids)
        self._changed()
        self._watch()
        return jobs, sent

    def undo(self, cancelled):
        jobs, sent = cancelled
        for song_id, path in sent.items():
            self.sent.add(song_id, path)
        self.uploader.add_many(jobs)
        self.uploader.pause_many(job.id for job in jobs if job.state == PAUSED)
        self._changed()

    def found(self, ids):
        """The server's library has these songs now."""
        if self.sent.remove(ids):
            self._changed()
            return True
        return False

    # --- engine ---------------------------------------------------------------

    def _notify(self, job):
        GLib.idle_add(self._on_job, job, priority=GLib.PRIORITY_DEFAULT)

    def _on_job(self, job):
        if self._closed.is_set():
            return GLib.SOURCE_REMOVE
        if job is not None and job.state == RUNNING and job.done:
            self.emit("progress")
            return GLib.SOURCE_REMOVE
        if job is not None and job.state == DONE:
            self.sent.add(job.id, job.target)
            self._fresh = True
        if job is None or job.state != RUNNING:
            self._watch()
        blocked = self.uploader.blocked
        if blocked is None:
            self._block_reported = False
        elif not self._block_reported:
            self._block_reported = True
            self.emit("problem", f"Uploads are paused: {blocked_reason(blocked)}")
        self._changed()
        return GLib.SOURCE_REMOVE

    def _changed(self):
        """One "changed" for a burst of jobs."""
        if not self._change_pending:
            self._change_pending = True
            GLib.idle_add(self._emit_changed, priority=GLib.PRIORITY_DEFAULT)

    def _emit_changed(self):
        self._change_pending = False
        if not self._closed.is_set():
            self.emit("changed")
        return GLib.SOURCE_REMOVE

    # --- the server's scan ------------------------------------------------------

    def _busy(self):
        """Whether the next file goes out now: one look after the last."""
        return self.uploader.allowed and self.uploader.blocked is None and any(
            job.state == RUNNING or job.state == QUEUED and not job.retry_at
            for job in self.uploader.jobs())

    def _watch(self):
        """After the last upload: wait until the server scanned its folder.
        Offline the look is made up for once the server is back."""
        if not self._fresh or self._watching or not self._online() or self._busy():
            return
        self._fresh, self._watching = False, True
        api = self.connection.api

        def pause(seconds):
            return self._closed.wait(seconds) or not self._online()

        def work():
            seen = missed = failed = False
            try:
                seen = upload_scan.wait(api, pause)
                missed = not seen and not self._online()
            except HttpError as error:
                log.info("uploads: no scan status: %s", error)
                missed = failed = error.kind == NETWORK
            GLib.idle_add(self._watched, seen, missed, failed,
                          priority=GLib.PRIORITY_DEFAULT)
        threading.Thread(target=work, daemon=True, name="upload-scan").start()

    def _watched(self, seen, missed, failed):
        self._watching = False
        if self._closed.is_set():
            return GLib.SOURCE_REMOVE
        if seen:
            self._scanned()
        self._fresh = self._fresh or missed
        if not failed:      # else when the connection changes (_on_state)
            self._watch()
        return GLib.SOURCE_REMOVE
