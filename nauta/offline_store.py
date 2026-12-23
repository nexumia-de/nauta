"""What is on the phone for offline listening (docs/offline.md): the
index of downloaded albums, playlists and Liked Songs and of the song
files they hold. A song is stored once however many collections hold
it; it goes when the last one lets go. Pure bookkeeping over one
directory, no network, no GTK."""
import json
import logging
import os
import weakref
from pathlib import Path

from phosh_toolkit import download_storage

from nauta.offline_entries import (Removal, entry_target,  # noqa: F401
                                   entry_targets, job_target, old_target,
                                   target_for, written)
from nauta import offline_names, outbox
from nauta.offline_places import Places
from nauta.offline_quality import ORIGINAL
from nauta.offline_requality import Requality, forget_place

log = logging.getLogger("nauta.offline")

ALBUM, PLAYLIST, LIKED = "album", "playlist", "liked"
# The smart downloads (nauta.smart): chosen by the app, not the user.
SMART = "smart"
VERSION = 1
# The one Liked Songs collection has no server id, nor the smart downloads.
LIKED_ID = "liked"
SMART_ID = "smart"


def key(kind, item_id):
    return f"{kind}:{item_id}"


def listed(record, data):
    """A downloaded playlist as a list of playlists shows it, from its
    record and page data. The record's songs are those to keep on the
    phone, which follow an edit only with the next sync."""
    songs = data.get("entry")
    return {**{k: v for k, v in data.items() if k != "entry"},
            "id": record["id"], "name": record["name"],
            "changed": record.get("changed"),
            "songCount": len(record["songs"] if songs is None else songs)}


def edited(record, data, ops):
    """The page data `data` (None: not there) with the user's own edits,
    whose name `record` gets; its `changed` is from before them."""
    if data is not None:
        data = outbox.applied(ops, data)
    record["changed"], record["name"] = "", data["name"] if data else record["name"]
    return data


class Store(Places, Requality):
    """`root` is the directory of one account's downloads; the index is
    root/offline.json, song files are below root/songs, snapshots of
    the collections (what the pages show) below root/collections."""

    def __init__(self, root, folder=None):
        self.root = Path(root)
        # The folder the user chose for new downloads (None: in the
        # app's own directory); see nauta.offline_places.
        self.folder = str(folder) if folder else None
        # Folders that are not there now (a card taken out): their
        # songs count as not downloaded.
        self.unavailable = set()
        self.index_file = self.root / "offline.json"
        self.collections = {}     # key -> {kind, id, name, songs, changed}
        self.songs = {}           # song id -> entry, see set_collection()
        # Files an entry has left behind (another quality, a song the
        # server replaced); the caller deletes them (take_stale()).
        self.stale = []
        # The Removals someone still holds: Undo may restore them.
        self._removals = weakref.WeakSet()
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

    def described(self, ids):
        """{song id: the server's song} for songs of the index, from the
        page data of their collections; without that, what the index
        itself knows. Reads files only of collections that hold them."""
        wanted, found = {i for i in ids if i in self.songs}, {}
        for collection_key, record in self.collections.items():
            missing = wanted - set(found)
            if missing.isdisjoint(record["songs"]):
                continue
            data = self.snapshot(collection_key) or {}
            found.update({s["id"]: s for s in
                          data.get("song") or data.get("entry") or []
                          if s["id"] in missing})
        for song_id in wanted - set(found):
            entry = self.songs[song_id]
            facts = entry.get("meta") or {}
            found[song_id] = {
                "id": song_id, "suffix": entry["suffix"], "size": entry["size"],
                "duration": entry["duration"], "coverArt": entry["cover"],
                **{k: facts[k] for k in ("title", "artist", "album", "track")
                   if k in facts}}
        return found

    # --- collections ----------------------------------------------------

    def get(self, kind, item_id):
        return self.collections.get(key(kind, item_id))

    def set_collection(self, kind, item_id, name, songs, changed="",
                       snapshot=None, quality=ORIGINAL):
        """Add a collection or bring it up to date: `songs` are the
        server's song dicts. Returns (wanted, dropped): ids of songs to
        download (new, or not finished), and {id: entry} of songs no
        collection holds any more (their files are for the caller to
        delete). New and unfinished songs are wanted in `quality`; one
        that is on the phone keeps the quality it has.

        An entry is {suffix, size, duration (the server's), cover, done,
        quality, ext (of the file: the original's suffix, or the
        conversion's format), bytes (the finished file's), old (the file
        of the quality before, until the new one is complete)}."""
        collection_key = key(kind, item_id)
        before = set(self.collections.get(collection_key, {}).get("songs", ()))
        ids = list(dict.fromkeys(song["id"] for song in songs))
        discs = {}
        for song in songs:
            album = song.get("albumId")
            discs[album] = max(discs.get(album, 1), song.get("discNumber") or 1)
        self.collections[collection_key] = {
            "kind": kind, "id": item_id, "name": name, "songs": ids,
            "changed": changed}
        for song in songs:
            entry = self.songs.get(song["id"])
            if entry is None:
                entry = self.songs[song["id"]] = {
                    "suffix": "", "size": 0, "duration": 0, "cover": "",
                    "done": False, "quality": quality, "ext": "", "bytes": 0}
            self._update(song["id"], entry, song, quality,
                         discs[song.get("albumId")])
        dropped = self._forget_unreferenced(before - set(ids))
        if snapshot is not None:
            self._write_snapshot(collection_key, snapshot)
        self.save()
        return [i for i in ids if not self.songs[i]["done"]], dropped

    def edit_playlist(self, playlist_id, ops):
        """The server took edits of the user's own (nauta.outbox): the
        playlist's name and page data get them. Its `changed` is from
        before them, unknown until the next sync, which also brings the
        songs to keep up to date. A removal that can be undone gets them
        too. False when it is not downloaded."""
        collection_key = key(PLAYLIST, playlist_id)
        for removal in self._removals:
            if key(removal.record["kind"], removal.record["id"]) == collection_key:
                removal.snapshot = edited(removal.record, removal.snapshot, ops)
        record = self.get(PLAYLIST, playlist_id)
        if record is None:
            return False
        before = record["changed"], record["name"]
        data = edited(record, self.snapshot(collection_key), ops)
        if (record["changed"], record["name"]) != before:
            self.save()
        if data is not None:
            self._write_snapshot(collection_key, data)
        return True

    def _update(self, song_id, entry, song, quality, discs=1):
        """The server's description of a song wins; a file the server
        replaced (new size or format) is downloaded again."""
        suffix, size = song.get("suffix") or "", song.get("size") or 0
        known = bool(entry["suffix"] or entry["size"])
        was = entry_target(song_id, entry) if known and written(entry) else None
        if known and (entry["suffix"], entry["size"]) != (suffix, size):
            entry["done"] = False
            forget_place(entry)
            if entry.get("old"):
                self.stale.append(old_target(song_id, entry))
                del entry["old"]
        entry.update(suffix=suffix, size=size, cover=song.get("coverArt") or "",
                     duration=song.get("duration") or 0)
        # What names its file in a folder of the user's; the discs are
        # as many as any song of the album has said.
        before = (entry.get("meta") or {}).get("discs") or 1
        entry["meta"] = offline_names.meta(song, max(discs, before))
        if not entry["done"] and entry.get("quality") != quality:
            entry["quality"], entry["ext"] = quality, ""
        now = entry_target(song_id, entry)
        if was is not None and was != now:
            self.stale.append(was)

    def take_stale(self):
        """The files (paths below the root) left behind since the last
        call; the caller deletes them."""
        stale, self.stale = self.stale, []
        return stale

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
        removal = Removal(record, dropped, snapshot, entries)
        self._removals.add(removal)
        return removal

    def restore(self, removal):
        """Undo remove_collection(). A song another removal took away
        in the meantime comes back too; one whose file is gone by now
        is downloaded again. A collection downloaded again before the
        undo stays as it is now."""
        self._removals.discard(removal)
        record = removal.record
        collection_key = key(record["kind"], record["id"])
        if collection_key in self.collections:
            return
        self.collections[collection_key] = record
        for song_id in record["songs"]:
            if song_id not in self.songs:
                entry = dict(removal.entries[song_id])
                current = entry_target(song_id, entry)
                entry["done"] = entry["done"] and current is not None and (
                    self.root / current).is_file()
                old = old_target(song_id, entry)
                if old is not None and not (self.root / old).is_file():
                    del entry["old"]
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
        """The path of a song's file below root (absolute for a song in
        the user's folder); None for a conversion whose format is not
        known yet (plan() sets it)."""
        return entry_target(song_id, self.songs[song_id])

    def job_target(self, song_id):
        """The path a download job is told: below the engine's root,
        which is the user's folder for a song placed there."""
        return job_target(song_id, self.songs[song_id])

    def plan(self, song_id, ext):
        """The format of a conversion about to be downloaded (its
        file's suffix). The path of a file never changes once chosen.
        The caller saves, once for all songs it plans."""
        entry = self.songs[song_id]
        if not entry.get("ext"):
            entry["ext"] = ext

    def path(self, song_id):
        """The file of a downloaded song, or None. While a song is
        downloaded again in another quality, the old file plays."""
        entry = self.songs.get(song_id)
        if entry is None:
            return None
        for target in (entry_target(song_id, entry) if entry["done"] else None,
                       old_target(song_id, entry)):
            if target is not None and (self.root / target).is_file():
                return self.root / target
        return None

    def is_done(self, song_id):
        """Cheap check for rows and markers; path() looks at the disk."""
        entry = self.songs.get(song_id)
        return entry is not None and self.here(entry)

    def finish(self, song_id, size=None, keep_old=False):
        """The file is complete, `size` bytes. False for a song nobody
        wants any more. The file of the quality before goes to `stale`
        unless `keep_old`: the user may still undo the change."""
        entry = self.songs.get(song_id)
        if entry is None:
            return False
        entry["done"] = True
        entry["bytes"] = size or entry["size"] or 0
        if entry.get("old") and not keep_old:
            self.stale.append(old_target(song_id, entry))
            del entry["old"]
        self.save()
        return True

    def release_old(self):
        """The user can no longer undo a change of quality: the old
        files of songs that are complete in their new quality go to
        `stale`."""
        released = False
        for song_id, entry in self.songs.items():
            if entry.get("old") and entry["done"]:
                self.stale.append(old_target(song_id, entry))
                del entry["old"]
                released = True
        if released:
            self.save()

    def counts(self, kind, item_id):
        """(songs on the phone, songs in the collection); (0, 0) for a
        collection that is not downloaded."""
        record = self.get(kind, item_id)
        if record is None:
            return 0, 0
        return sum(1 for i in record["songs"] if self.songs[i]["done"]
                   and self.here(self.songs[i], False)), len(record["songs"])

    def unfinished(self):
        """Song ids that are wanted and not complete."""
        return [i for i, entry in self.songs.items() if not entry["done"]]

    def stray_files(self):
        """Song files no collection holds: left over by a removal that
        was undone too late, or by a crash."""
        wanted = {t for i, e in self.songs.items() for t in entry_targets(i, e)}
        found = []
        folder = self.root / "songs"
        if folder.is_dir():
            for path in folder.iterdir():
                if f"songs/{path.name}" not in wanted \
                        and not path.name.endswith((".part", ".part.json")):
                    found.append(path)
        return found
