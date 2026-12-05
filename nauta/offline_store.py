"""What is on the phone for offline listening (docs/offline.md): the
index of downloaded albums, playlists and Liked Songs and of the song
files they hold. A song is stored once however many collections hold
it; it goes when the last one lets go. Pure bookkeeping over one
directory, no network, no GTK."""
import json
import logging
import os
from pathlib import Path

from phosh_toolkit import download_storage

log = logging.getLogger("nauta.offline")

ALBUM, PLAYLIST, LIKED = "album", "playlist", "liked"
VERSION = 1
# The one Liked Songs collection has no server id.
LIKED_ID = "liked"


def key(kind, item_id):
    return f"{kind}:{item_id}"


def target_for(song_id, suffix):
    """The path of a song's file below the root: from a hash of the id,
    so the server never picks a path."""
    return "songs/" + download_storage.file_name(song_id, suffix)


class Removal:
    """A collection taken out of the index: what undoing it needs
    (`record`, its `snapshot`, the index `entries` of all its songs)
    and the songs only it held (`dropped`: id → index entry), whose
    files are deleted once the user can no longer undo."""

    def __init__(self, record, dropped, snapshot, entries):
        self.record = record
        self.dropped = dropped
        self.snapshot = snapshot
        self.entries = entries

    def targets(self):
        return [target_for(i, e["suffix"]) for i, e in self.dropped.items()]


class Store:
    """`root` is the directory of one account's downloads; the index is
    root/offline.json, song files are below root/songs, snapshots of
    the collections (what the pages show) below root/collections."""

    def __init__(self, root):
        self.root = Path(root)
        self.index_file = self.root / "offline.json"
        self.collections = {}     # key -> {kind, id, name, songs, changed}
        self.songs = {}           # song id -> {suffix, size, cover, done}
        # False when the index could not be read, in this run or an
        # earlier one (offline.bad is there): song files not in the
        # index may still be wanted, so none is deleted as stray.
        self.readable = True
        self.load()
        if self.index_file.with_suffix(".bad").exists():
            self.readable = False

    # --- disk ---------------------------------------------------------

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
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        temporary = self.index_file.with_suffix(".tmp")
        data = {"version": VERSION, "collections": self.collections,
                "songs": self.songs}
        temporary.write_text(json.dumps(data, separators=(",", ":")))
        os.replace(temporary, self.index_file)

    def _snapshot_path(self, collection_key):
        return self.root / "collections" / (
            download_storage.file_name(collection_key, "json"))

    def snapshot(self, collection_key):
        """The page data saved with a collection (an album with its
        "song" list, a playlist with "entry", Liked Songs as
        {"song": […], "album": […], "artist": […]}), or None."""
        try:
            return json.loads(self._snapshot_path(collection_key).read_text())
        except (OSError, ValueError):
            return None

    # --- collections ----------------------------------------------------

    def get(self, kind, item_id):
        return self.collections.get(key(kind, item_id))

    def set_collection(self, kind, item_id, name, songs, changed="",
                       snapshot=None):
        """Add a collection or bring it up to date: `songs` are the
        server's song dicts. Returns (wanted, dropped): ids of songs to
        download (new, or not finished), and {id: entry} of songs no
        collection holds any more (their files are for the caller to
        delete)."""
        collection_key = key(kind, item_id)
        before = set(self.collections.get(collection_key, {}).get("songs", ()))
        ids = list(dict.fromkeys(song["id"] for song in songs))
        self.collections[collection_key] = {
            "kind": kind, "id": item_id, "name": name, "songs": ids,
            "changed": changed}
        for song in songs:
            entry = self.songs.setdefault(
                song["id"], {"suffix": "", "size": 0, "cover": "", "done": False})
            # The server's description wins; a file the server replaced
            # (new size or format) is downloaded again.
            suffix, size = song.get("suffix") or "", song.get("size") or 0
            if (entry["suffix"], entry["size"]) != (suffix, size):
                entry["done"] = False
            entry.update(suffix=suffix, size=size,
                         cover=song.get("coverArt") or "")
        dropped = self._forget_unreferenced(before - set(ids))
        if snapshot is not None:
            self._write_snapshot(collection_key, snapshot)
        self.save()
        return [i for i in ids if not self.songs[i]["done"]], dropped

    def remove_collection(self, kind, item_id):
        """Drop a collection. Returns a Removal (what restore() needs,
        and the files that are free now) or None."""
        collection_key = key(kind, item_id)
        record = self.collections.get(collection_key)
        if record is None:
            return None
        snapshot = self.snapshot(collection_key)
        entries = {i: dict(self.songs[i]) for i in record["songs"]}
        del self.collections[collection_key]
        dropped = self._forget_unreferenced(set(record["songs"]))
        try:
            self._snapshot_path(collection_key).unlink()
        except OSError:
            pass
        self.save()
        return Removal(record, dropped, snapshot, entries)

    def restore(self, removal):
        """Undo remove_collection(). A song another removal took away
        in the meantime comes back too; one whose file is gone by now
        is downloaded again. A collection downloaded again before the
        undo stays as it is now."""
        record = removal.record
        collection_key = key(record["kind"], record["id"])
        if collection_key in self.collections:
            return
        self.collections[collection_key] = record
        for song_id in record["songs"]:
            if song_id not in self.songs:
                entry = dict(removal.entries[song_id])
                entry["done"] = entry["done"] and (
                    self.root / target_for(song_id, entry["suffix"])).is_file()
                self.songs[song_id] = entry
        if removal.snapshot is not None:
            self._write_snapshot(collection_key, removal.snapshot)
        self.save()

    def clear(self):
        """Forget everything; the caller deletes the files."""
        self.collections, self.songs = {}, {}
        self.save()

    def _forget_unreferenced(self, candidates):
        held = {i for c in self.collections.values() for i in c["songs"]}
        return {i: self.songs.pop(i) for i in candidates
                if i not in held and i in self.songs}

    def _write_snapshot(self, collection_key, snapshot):
        path = self._snapshot_path(collection_key)
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(snapshot, separators=(",", ":")))
        os.replace(temporary, path)

    # --- songs ----------------------------------------------------------

    def target(self, song_id):
        """The path of a song's file below root (what a download job
        is told)."""
        return target_for(song_id, self.songs[song_id]["suffix"])

    def path(self, song_id):
        """The file of a downloaded song, or None."""
        entry = self.songs.get(song_id)
        if entry is None or not entry["done"]:
            return None
        path = self.root / self.target(song_id)
        return path if path.is_file() else None

    def is_done(self, song_id):
        """Cheap check for rows and markers; path() looks at the disk."""
        entry = self.songs.get(song_id)
        return entry is not None and entry["done"]

    def finish(self, song_id):
        """The file is complete. False for a song nobody wants any more."""
        entry = self.songs.get(song_id)
        if entry is None:
            return False
        entry["done"] = True
        self.save()
        return True

    def counts(self, kind, item_id):
        """(songs on the phone, songs in the collection); (0, 0) for a
        collection that is not downloaded."""
        record = self.get(kind, item_id)
        if record is None:
            return 0, 0
        return sum(1 for i in record["songs"] if self.songs[i]["done"]), \
            len(record["songs"])

    def unfinished(self):
        """Song ids that are wanted and not complete."""
        return [i for i, entry in self.songs.items() if not entry["done"]]

    def stray_files(self):
        """Song files no collection holds: left over by a removal that
        was undone too late, or by a crash."""
        wanted = {self.target(i) for i in self.songs}
        found = []
        folder = self.root / "songs"
        if folder.is_dir():
            for path in folder.iterdir():
                if f"songs/{path.name}" not in wanted \
                        and not path.name.endswith((".part", ".part.json")):
                    found.append(path)
        return found
