"""Where the songs of the offline index are (docs/offline.md): in the
app's own directory under hashed names, or in a folder the user chose
under readable names. A mixin of `nauta.offline_store.Store`, which
holds `songs`, `root`, `folder`, `unavailable`, `stale` and `save()`.

An entry's `dir` is the folder its file is in (absent: below the offline
root) and `path` its readable path below `dir`. A finished song stays
where it is when the user changes the folder; songs that are still to
come go to the new one."""
from pathlib import Path

from nauta import offline_names
from nauta.offline_entries import entry_target, entry_targets, external_bytes
from nauta.offline_quality import ORIGINAL
from nauta.offline_requality import forget_place


def where(entry):
    """The folder an entry's file is in; "" below the offline root."""
    return entry.get("dir") or ""


class Places:
    def here(self, entry, with_old=True):
        """Whether the song can be played: it is finished (or its old
        file in another quality is still there) and its folder is."""
        if entry["done"] and where(entry) not in self.unavailable:
            return True
        old = entry.get("old")
        return bool(with_old and old and where(old) not in self.unavailable)

    def own_files(self):
        """{path: song id} of the files Nauta wrote into folders the user
        chose; they may be in a music folder too (docs/local-music.md)."""
        return {str(self.root / t): i for i, e in list(self.songs.items())
                for t in entry_targets(i, e) if Path(t).is_absolute()}

    # --- names ------------------------------------------------------------

    def names(self):
        """The paths below the user's folder the index uses, lower case
        (FAT does not tell "A" from "a"): what a new name must not
        meet."""
        used = set()
        for entry in self.songs.values():
            for item in (entry, entry.get("old") or {}):
                if self.folder and where(item) == self.folder and item.get("path"):
                    used.add(item["path"].casefold())
        return used

    def _taken(self, names, folder):
        def taken(path):
            return path.casefold() in names or (Path(folder) / path).exists()
        return taken

    def _free_path(self, entry, ext, folder, names):
        rel = offline_names.free_name(
            offline_names.relative_path(entry.get("meta") or {}, ext),
            self._taken(names, folder))
        names.add(rel.casefold())
        return rel

    # --- new downloads --------------------------------------------------------

    def place(self, song_id, names=None):
        """Decide where a song that is not finished yet goes: below the
        user's folder under a readable name (not one that is taken, by
        another song or by a file of the user's), else under the
        offline root. A converted song waits for its format (plan()).
        `names` is names() when many songs are placed in a row. True when
        the song got a place in the folder: the caller saves the index,
        once for all songs it places."""
        entry = self.songs[song_id]
        if entry["done"]:
            return False
        folder = self.folder or ""
        if where(entry) == folder and (not folder or entry.get("path")):
            return False
        forget_place(entry)
        if not folder:
            return False
        quality = entry.get("quality") or ORIGINAL
        ext = entry.get("ext") or (entry["suffix"] if quality == ORIGINAL else "")
        if not ext:
            return False
        entry["path"] = self._free_path(
            entry, ext, folder, self.names() if names is None else names)
        entry["dir"] = folder
        return True

    # --- moving finished songs ------------------------------------------------

    def movable(self):
        """Ids of the finished songs that are not where new downloads
        go and can be reached now."""
        folder = self.folder or ""
        return [i for i, e in self.songs.items()
                if e["done"] and where(e) != folder and where(e) not in self.unavailable
                and (self.root / (entry_target(i, e) or "")).is_file()]

    def plan_move(self, song_id, names):
        """(source file, destination file, folder, path) for moving a
        finished song to where new downloads go, or None; the index is
        not changed before commit_move()."""
        entry = self.songs.get(song_id)
        folder = self.folder or ""
        source = self.path(song_id)
        if entry is None or source is None or not entry["done"] \
                or where(entry) == folder:
            return None
        if not folder:
            moved = dict(entry)
            forget_place(moved)
            return source, self.root / entry_target(song_id, moved), "", None
        rel = self._free_path(entry, source.suffix.lstrip("."), folder, names)
        return source, Path(folder) / rel, folder, rel

    def commit_move(self, song_id, source, folder, rel):
        """The file now also exists at its new place: the index says so
        and the old file is left for the caller to delete. False when
        the song changed meanwhile (removed, downloaded again); the
        copy is then the caller's to delete, as after the OSError when the
        index can't be saved: the song then stays at its old place."""
        entry = self.songs.get(song_id)
        if entry is None or not entry["done"] \
                or str(self.path(song_id)) != str(source):
            return False
        moved = dict(entry)
        forget_place(moved)
        if folder:
            moved["dir"], moved["path"] = folder, rel
        self.songs[song_id] = moved
        if not self.save():
            self.songs[song_id] = entry
            raise OSError(self.unsaved)
        was = entry_target(song_id, entry)
        if was is not None:
            self.stale.append(was)
        return True

    # --- sizes ------------------------------------------------------------------

    def external_bytes(self):
        """What the songs in folders the user chose take."""
        return sum(external_bytes(e) for e in list(self.songs.values()))
