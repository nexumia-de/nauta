"""Pure functions over the entries of the offline index (docs/offline.md):
where a song's file is, what it takes, and what a removal or a change of
quality leaves to undo. No disk, no network, no GTK."""
from pathlib import Path

from phosh_toolkit import download_storage

from nauta.offline_quality import ORIGINAL


def target_for(song_id, suffix, quality=ORIGINAL, size=0):
    """The path of a song's file below the root: from a hash of the id,
    so the server never picks a path. A converted file also has its
    quality and the size of the original in the hash: another quality
    is another file (the old one stays until the new one is complete),
    and a song the server replaced does not meet a file that looks
    complete (a conversion has no length to check)."""
    if quality == ORIGINAL:
        return "songs/" + download_storage.file_name(song_id, suffix)
    return "songs/" + download_storage.file_name(
        f"{song_id}:{quality}:{size}", suffix)


def placed(folder, path):
    """The path of a file in a folder the user chose, as a target below
    the offline root: absolute, so `root / target` is the file itself."""
    return str(Path(folder) / path)


def entry_target(song_id, entry):
    """The file of an index entry, None for a conversion whose format
    is not known yet (no file exists). A song in a folder the user
    chose has its `dir` and its readable `path` below it; every other
    song is named from a hash below the offline root."""
    if entry.get("dir") and entry.get("path"):
        return placed(entry["dir"], entry["path"])
    quality = entry.get("quality") or ORIGINAL
    ext = entry.get("ext") or (entry["suffix"] if quality == ORIGINAL else "")
    if not ext and quality != ORIGINAL:
        return None
    return target_for(song_id, ext, quality, entry["size"])


def job_target(song_id, entry):
    """The path the download engine is told: below its own root, which
    is the user's folder for a song placed there."""
    if entry.get("dir") and entry.get("path"):
        return entry["path"]
    return entry_target(song_id, entry)


def old_target(song_id, entry):
    """The file a song had before it was downloaded in another quality
    (Download Again), None if there is none."""
    old = entry.get("old")
    if not old:
        return None
    if old.get("dir") and old.get("path"):
        return placed(old["dir"], old["path"])
    return target_for(song_id, old["ext"], old["quality"], old["size"])


def written(entry):
    """True if the file of `entry` is one the app wrote, so it may be
    deleted. A song placed in a folder of the user's has its readable
    name from the moment it is queued; until it is done a file at that
    name is not the app's (the user may have put one there) and only
    the engine's hidden part is, which the engine deletes itself."""
    return bool(entry.get("done")) or not (entry.get("dir") and entry.get("path"))


def entry_targets(song_id, entry):
    """Every file of an entry that the app wrote and may delete."""
    own = entry_target(song_id, entry) if written(entry) else None
    return [t for t in (own, old_target(song_id, entry)) if t is not None]


def entry_bytes(entry):
    """What an entry's finished files take (a part is not counted)."""
    total = 0
    if entry.get("done"):
        total += entry.get("bytes") or entry["size"] or 0
    if entry.get("old"):
        total += entry["old"].get("bytes") or entry["old"]["size"] or 0
    return total


def external_bytes(entry):
    """What an entry's finished files take in folders the user chose
    (not below the offline root)."""
    total = 0
    if entry.get("done") and entry.get("dir"):
        total += entry.get("bytes") or entry["size"] or 0
    old = entry.get("old")
    if old and old.get("dir"):
        total += old.get("bytes") or old["size"] or 0
    return total


def expected_bytes(entry, quality):
    """What the file will take: the server's size, or a guess for a
    conversion."""
    if quality.converted:
        return quality.estimate(entry.get("duration"))
    return entry["size"] or 0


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
        return [t for i, e in self.dropped.items() for t in entry_targets(i, e)]


class Change:
    """Songs downloaded again in another quality: what undoing it
    needs (the entries as they were)."""

    def __init__(self, saved):
        self.saved = saved
