"""What the offline index says about sizes and quality (docs/offline.md):
what a collection frees, what a song still needs, and downloading songs
again in another quality while the old files stay until the new ones are
complete. A mixin of `nauta.offline_store.Store`, which holds `songs`,
`collections`, `stale` and `save()`."""
from nauta.offline_entries import (Change, entry_bytes, entry_target, written,
                                   entry_targets, expected_bytes, old_target)
from nauta.offline_quality import ORIGINAL


def forget_place(entry):
    """The song is downloaded again: it gets a new place (its new file
    may have another suffix, and the old file stays where it is)."""
    entry.pop("dir", None)
    entry.pop("path", None)


class Requality:
    # --- sizes ----------------------------------------------------------

    def freed_by(self, kind, item_id):
        """Bytes removing the collection would free: its finished
        songs that no other collection holds."""
        record = self.get(kind, item_id)
        if record is None:
            return 0
        key_ = f"{kind}:{item_id}"
        elsewhere = {i for k, c in self.collections.items() if k != key_
                     for i in c["songs"]}
        return sum(entry_bytes(self.songs[i]) for i in record["songs"]
                   if i not in elsewhere)

    def total_bytes(self):
        """What all finished song files take."""
        return sum(entry_bytes(entry) for entry in self.songs.values())

    def needed(self, kind, item_id, qualities):
        """Bytes the collection's unfinished songs still need; `qualities`
        maps a quality key to its Quality."""
        record = self.get(kind, item_id)
        if record is None:
            return 0
        total = 0
        for song_id in record["songs"]:
            entry = self.songs[song_id]
            if not entry["done"]:
                total += expected_bytes(entry, qualities(entry.get("quality")))
        return total

    # --- quality --------------------------------------------------------

    def other_quality(self, quality):
        """Number of finished songs that are not in this quality."""
        return sum(1 for e in self.songs.values()
                   if e["done"] and (e.get("quality") or ORIGINAL) != quality)

    def retarget_unfinished(self, quality):
        """Songs that are not complete are wanted in this quality now
        (their parts are the engine's to drop)."""
        for song_id, entry in self.songs.items():
            if not entry["done"] and (entry.get("quality") or ORIGINAL) != quality:
                was = entry_target(song_id, entry) if written(entry) else None
                entry["quality"], entry["ext"] = quality, ""
                forget_place(entry)
                if was is not None:
                    self.stale.append(was)
        self.save()

    def requalify(self, quality):
        """Download every song again in `quality`: the finished file
        stays (and plays) until the new one is complete. Returns a
        Change for revert(), or None if every song is in that quality."""
        saved = {}
        for song_id, entry in self.songs.items():
            if (entry.get("quality") or ORIGINAL) == quality:
                continue
            saved[song_id] = {**entry, **({"old": dict(entry["old"])}
                                          if entry.get("old") else {})}
            was = entry_target(song_id, entry)
            if entry["done"]:
                if entry.get("old"):
                    # A third quality: the file before last goes.
                    self.stale.append(old_target(song_id, entry))
                entry["old"] = {"quality": entry.get("quality") or ORIGINAL,
                                "ext": entry.get("ext") or entry["suffix"],
                                "size": entry["size"],
                                "bytes": entry.get("bytes") or entry["size"],
                                **{k: entry[k] for k in ("dir", "path")
                                   if entry.get(k)}}
            elif was is not None and written(entry):
                self.stale.append(was)
            entry.update(quality=quality, ext="", done=False, bytes=0)
            forget_place(entry)
        if not saved:
            return None
        self.save()
        return Change(saved)

    def revert(self, change):
        """Undo requalify(): the songs are as they were. A song removed
        meanwhile stays removed; an old file deleted meanwhile (a third
        quality) is forgotten."""
        for song_id, entry in change.saved.items():
            current = self.songs.get(song_id)
            if current is None:
                continue
            kept = entry_targets(song_id, entry)
            self.stale += [t for t in entry_targets(song_id, current)
                           if t not in kept]
            old = old_target(song_id, entry)
            if old is not None and not (self.root / old).is_file():
                del entry["old"]
            self.songs[song_id] = entry
        self.save()
