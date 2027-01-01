"""The offline index and the page data of its collections on the disk
(docs/offline.md): read at the start, written after every change. A mixin
of `nauta.offline_store.Store`, which holds `collections`, `songs`, `root`
and `index_file`.

What is in memory counts. A write that fails (a full disk) never ends the
change it belongs to: `unsaved` says why, and the next save() writes
everything that is still missing."""
import json
import logging
import os

from phosh_toolkit import download_storage

log = logging.getLogger("nauta.offline")

VERSION = 1


class Saving:
    def __init__(self):
        # Why the last save() failed, None when the disk has everything.
        self.unsaved = None
        # Page data the disk does not have yet: collection key -> JSON,
        # None for a file to delete.
        self._pages = {}
        # False when the index could not be read, in this run or an
        # earlier one (offline.bad is there): song files not in the
        # index may still be wanted, so none is deleted as stray.
        self.readable = True
        self.load()
        if self.index_file.with_suffix(".bad").exists():
            self.readable = False

    def load(self):
        try:
            data = json.loads(self.index_file.read_text())
            collections, songs = data["collections"], data["songs"]
            if data.get("version") != VERSION or not isinstance(collections, dict) \
                    or not isinstance(songs, dict):
                raise ValueError("unknown layout")
        except FileNotFoundError:
            return
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            # Keep the broken index for a look; the next sync downloads
            # again what is missing (files that are complete are found).
            log.warning("offline index: %s", e)
            self.readable = False
            try:
                os.replace(self.index_file, self.index_file.with_suffix(".bad"))
            except OSError:
                pass
            return
        self.collections, self.songs = collections, songs

    def save(self):
        """Write what changed. False (and `unsaved`) when it can't be
        written; the files on the disk are then as they were. Pages are
        written before the index that names them and deleted after it."""
        try:
            self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
            for collection_key, page in list(self._pages.items()):
                if page is not None:
                    path = self._snapshot_path(collection_key)
                    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                    write(path, page)
                    del self._pages[collection_key]
            write(self.index_file, dumps(
                {"version": VERSION, "collections": self.collections,
                 "songs": self.songs}))
        except OSError as e:
            if self.unsaved is None:
                log.warning("offline index not saved: %s", e)
            self.unsaved = e.strerror or str(e)
            return False
        for collection_key in self._pages:
            try:
                self._snapshot_path(collection_key).unlink()
            except OSError:
                pass
        self._pages.clear()
        self.unsaved = None
        return True

    # --- page data ------------------------------------------------------

    def _snapshot_path(self, collection_key):
        return self.root / "collections" / (
            download_storage.file_name(collection_key, "json"))

    def snapshot(self, collection_key):
        """The page data saved with a collection (an album with its
        "song" list, a playlist with "entry", Liked Songs as
        {"song": […], "album": […], "artist": […]}), or None."""
        try:
            # One look: workers read too, while save() empties _pages.
            page = self._pages.get(collection_key, "")
            if page == "":
                page = self._snapshot_path(collection_key).read_text()
            return None if page is None else json.loads(page)
        except (OSError, ValueError):
            return None

    def _set_snapshot(self, collection_key, snapshot):
        """The next save() writes it (None: deletes the file)."""
        self._pages[collection_key] = None if snapshot is None else dumps(snapshot)


def dumps(data):
    return json.dumps(data, separators=(",", ":"))


def write(path, text):
    """Replace a file whole or not at all; what was written of a file
    that does not fit goes again."""
    temporary = path.with_suffix(".tmp")
    try:
        temporary.write_text(text)
        os.replace(temporary, path)
    except OSError:
        try:
            temporary.unlink()
        except OSError:
            pass
        raise
