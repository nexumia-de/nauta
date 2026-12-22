"""The play cache (docs/offline.md#play-cache-82): songs streamed
through the media proxy are kept on the phone, so playing them again
costs no data and works offline. The proxy offers every answer to a whole
file (phosh_toolkit.proxy `tee`); the sink writes it to a hidden part
file on the proxy's request thread (never the main loop), renames it when
the whole body went to the player and then keeps the total below the
size limit, least recently played first. Songs that are downloaded are not
kept twice. No GTK."""
import itertools
import json
import logging
import os
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from phosh_toolkit import download_storage

log = logging.getLogger("nauta.offline")

# Sizes of Preferences → Offline → Play Cache in MB; 0 is off.
SIZES = (0, 250, 500, 1000, 2000, 4000)
DEFAULT_MB = 1000
# Content-Type of an answer to the file's suffix.
SUFFIXES = {"audio/flac": "flac", "audio/x-flac": "flac", "audio/mpeg": "mp3",
            "audio/mp4": "m4a", "audio/x-m4a": "m4a", "audio/aac": "aac",
            "audio/ogg": "ogg", "audio/opus": "opus", "audio/wav": "wav",
            "audio/x-wav": "wav", "audio/webm": "webm"}
VERSION = 1


def size_name(megabytes):
    if not megabytes:
        return "Off"
    return f"{megabytes // 1000} GB" if megabytes >= 1000 else f"{megabytes} MB"


def song_of(path):
    """(song id, requested max bitrate) of the server path of a stream
    call, or None for anything else."""
    parts = urlsplit(path)
    if not parts.path.endswith("/rest/stream"):
        return None
    query = parse_qs(parts.query)
    song_id = (query.get("id") or [""])[0]
    if not song_id:
        return None
    if (query.get("format") or [""])[0] not in ("", "raw"):
        return None         # a conversion with a length of its own
    bitrate = (query.get("maxBitRate") or ["0"])[0]
    return song_id, int(bitrate) if bitrate.isdigit() else 0


class PlayCache:
    """`root` is a directory of its own per account; the index is
    root/plays.json: {song id: {file, bytes, bitrate, last}} (`bitrate`
    is what was asked of the server, 0 the original, so a song kept in
    a lower quality is marked). `limit` is a function that gives the
    size limit in bytes now (0: off); `downloaded(song id)` says that
    the song is kept as a download; `changed()` is called (from any
    thread) when the contents changed."""

    def __init__(self, root, limit, downloaded=lambda song_id: False,
                 changed=lambda: None):
        self.root = Path(root)
        self.limit = limit
        self.downloaded = downloaded
        self.changed = changed
        self._lock = threading.RLock()
        self._counter = itertools.count(1)
        self._index_file = self.root / "plays.json"
        self.songs = self._load()
        self._sweep()

    # --- disk ---------------------------------------------------------

    def _load(self):
        try:
            data = json.loads(self._index_file.read_text())
            if data["version"] == VERSION and isinstance(data["songs"], dict):
                return {i: e for i, e in data["songs"].items()
                        if isinstance(e, dict) and (self.root / e["file"]).is_file()}
        except FileNotFoundError:
            pass
        except (OSError, ValueError, KeyError, TypeError) as e:
            log.warning("play cache index: %s", e)
        return {}

    def _save(self):
        try:
            self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
            temporary = self._index_file.with_suffix(".tmp")
            temporary.write_text(json.dumps(
                {"version": VERSION, "songs": self.songs}, separators=(",", ":")))
            os.replace(temporary, self._index_file)
        except OSError as e:
            log.warning("play cache index: %s", e)

    def _sweep(self):
        """Unfinished parts of an earlier run, and files no entry knows."""
        known = {e["file"] for e in self.songs.values()}
        if not self.root.is_dir():
            return
        for path in self.root.iterdir():
            if path.name == "plays.json" or path.name in known:
                continue
            _unlink(path)

    # --- what is there ------------------------------------------------------

    def total(self):
        with self._lock:
            return sum(e["bytes"] for e in self.songs.values())

    def path(self, song_id, bitrate=None):
        """The file of a cached song, or None. `bitrate` is what the
        player would ask for now (0: the original): a song kept in a
        lower quality than that is not used; None (offline) takes what
        there is. Playing it counts as a use."""
        with self._lock:
            entry = self.songs.get(song_id)
            if entry is None:
                return None
            if bitrate is not None and entry["bitrate"] and (
                    not bitrate or entry["bitrate"] < bitrate):
                return None
            path = self.root / entry["file"]
            if not path.is_file():
                del self.songs[song_id]
                self._save()
                return None
            entry["last"] = time.time()
            self._save()
            return path

    def has(self, song_id):
        with self._lock:
            return song_id in self.songs

    # --- filling --------------------------------------------------------------

    def sink(self, path, status, headers):
        """The hook of the media proxy: a Sink for an answer worth
        keeping, else None."""
        found = song_of(path)
        limit = self.limit()
        if found is None or limit <= 0:
            return None
        song_id, bitrate = found
        length = int(headers.get("Content-Length") or 0)
        if length <= 0 or length > limit or self.downloaded(song_id) \
                or self.kept(song_id, bitrate):
            return None
        if download_storage.free(self.root) - download_storage.RESERVE < length:
            return None
        kind = headers.get("Content-Type", "").split(";")[0].strip().lower()
        name = download_storage.file_name(song_id, SUFFIXES.get(kind, ""))
        try:
            self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
            part = self.root / f".{name}.{next(self._counter)}.part"
            return Sink(self, song_id, bitrate, name, part,
                        open(part, "wb", opener=_private))
        except OSError as e:
            log.info("play cache: %s", e)
            return None

    def kept(self, song_id, bitrate):
        """Whether the song is cached already in this quality or better
        (without counting it as played)."""
        with self._lock:
            entry = self.songs.get(song_id)
            return entry is not None and (
                not entry["bitrate"] or (bitrate and entry["bitrate"] >= bitrate))

    def add(self, song_id, bitrate, name, size):
        """A file is complete at root/name."""
        with self._lock:
            self.songs[song_id] = {"file": name, "bytes": size,
                                   "bitrate": bitrate, "last": time.time()}
            self._evict(self.limit(), keep=song_id)
            self._save()
        self.changed()

    # --- making room ----------------------------------------------------------------

    def _evict(self, limit, keep=None):
        order = sorted((i for i in self.songs if i != keep),
                       key=lambda i: self.songs[i]["last"])
        total = sum(e["bytes"] for e in self.songs.values())
        for song_id in order:
            if total <= limit:
                break
            total -= self.songs[song_id]["bytes"]
            _unlink(self.root / self.songs.pop(song_id)["file"])

    def apply_limit(self):
        """The limit changed: drop what is over it."""
        with self._lock:
            before = len(self.songs)
            self._evict(self.limit())
            if len(self.songs) != before:
                self._save()
        self.changed()

    def free(self, need):
        """Drop songs, least recently played first, until `need` bytes
        are freed or none is left. Returns the bytes freed."""
        with self._lock:
            freed = 0
            for song_id in sorted(self.songs, key=lambda i: self.songs[i]["last"]):
                if freed >= need:
                    break
                entry = self.songs.pop(song_id)
                freed += entry["bytes"]
                _unlink(self.root / entry["file"])
            if freed:
                self._save()
        if freed:
            self.changed()
        return freed

    def forget(self, song_id):
        """The song is a download now: the copy goes."""
        with self._lock:
            entry = self.songs.pop(song_id, None)
            if entry is not None:
                _unlink(self.root / entry["file"])
                self._save()
        if entry is not None:
            self.changed()

    def clear(self):
        """Delete every cached song; returns the bytes freed."""
        return self.free(float("inf"))


class Sink:
    """The sink of one answer (phosh_toolkit.proxy_tee)."""

    def __init__(self, cache, song_id, bitrate, name, part, handle):
        self.cache, self.song_id, self.bitrate = cache, song_id, bitrate
        self.name, self.part, self.handle, self.size = name, part, handle, 0

    def write(self, data):
        self.handle.write(data)
        self.size += len(data)

    def finish(self):
        self.handle.flush()
        self.handle.close()
        with self.cache._lock:
            os.replace(self.part, self.cache.root / self.name)
        self.cache.add(self.song_id, self.bitrate, self.name, self.size)

    def abort(self):
        try:
            self.handle.close()
        finally:
            _unlink(self.part)


def _private(path, flags):
    return os.open(path, flags, 0o600)


def _unlink(path):
    try:
        os.unlink(path)
    except OSError:
        pass
