"""Find the audio files in the music folders and read their tags
(docs/local-music.md). The index is keyed by path, size and modification
time, so only new and changed files are read again. Blocking, for a worker
thread. No GTK."""
import hashlib
import json
import logging
import os
from pathlib import Path

from nauta import local_tags

log = logging.getLogger("nauta.local")

AUDIO = (".flac", ".mp3", ".m4a", ".ogg", ".opus", ".wav")
# A picture in the album's folder is its cover, in this order.
COVERS = ("cover.jpg", "folder.jpg", "cover.png", "folder.png",
          "front.jpg", "front.png")
VERSION = 1


def files(folders):
    """Every audio file below `folders` (hidden files and folders are
    left out), in a stable order. Symbolic links are not followed."""
    found = []
    for folder in folders:
        for directory, dirs, names in os.walk(folder):
            dirs[:] = sorted(d for d in dirs if not d.startswith("."))
            for name in sorted(names):
                if not name.startswith(".") and name.lower().endswith(AUDIO):
                    found.append(os.path.join(directory, name))
    return found


def folder_cover(path):
    """The cover picture next to a file, or ""."""
    for name in COVERS:
        candidate = Path(path).parent / name
        if candidate.is_file():
            return str(candidate)
    return ""


def album_key(tags):
    """What an album is: its MusicBrainz id, else album artist and name."""
    if tags.get("album_id"):
        return "mb:" + tags["album_id"]
    artist = tags.get("album_artist") or tags.get("artist") or ""
    return f"{artist.casefold()}|{(tags.get('album') or '').casefold()}"


def _outdated(tags):
    """Whether an earlier version read these `tags`, without the year that
    tells albums of one name apart (only looked at with an album id)."""
    return bool(tags and tags.get("album_id")) and "original_year" not in tags


def scan(folders, previous, covers, skip=frozenset(), read=local_tags.read,
         stop=lambda: False):
    """The index of the files below `folders`: {path: {size, mtime,
    tags, cover}}; `tags` is None for a file that is not readable audio
    (it is not read again until it changes). `previous` is the index of
    the last scan. `skip` are paths that are no local songs (Nauta's own
    downloads). An embedded picture is saved below `covers` once per
    album when the folder has none. Returns None when `stop()` says so."""
    index = {}
    for path in files(folders):
        if stop():
            return None
        if path in skip:
            continue
        try:
            stat = os.stat(path)
        except OSError:
            continue
        old = previous.get(path)
        unchanged = old and old.get("size") == stat.st_size \
            and old.get("mtime") == stat.st_mtime
        if unchanged and not _outdated(old.get("tags")):
            index[path] = old
            continue
        try:
            tags = read(path)
        except Exception as e:          # one bad file never stops a scan
            log.info("local: %s: %s", path, e)
            tags = None
        if tags is None and unchanged:  # read before: keep it, try again
            index[path] = old
            continue
        entry = {"size": stat.st_size, "mtime": stat.st_mtime, "tags": None,
                 "cover": ""}
        if tags is not None:
            image = tags.pop("image", None)
            entry["tags"] = tags
            entry["cover"] = folder_cover(path) or _save_image(
                covers, album_key(tags), image)
        index[path] = entry
    return index


def _save_image(covers, key, image):
    if not image:
        return ""
    target = Path(covers) / hashlib.sha1(key.encode()).hexdigest()[:16]
    try:
        if not target.exists():
            Path(covers).mkdir(parents=True, exist_ok=True, mode=0o700)
            temporary = target.with_suffix(".tmp")
            temporary.write_bytes(image)
            os.replace(temporary, target)
        return str(target)
    except OSError:
        return ""


def load(file):
    """The saved index, or {}."""
    try:
        data = json.loads(Path(file).read_text())
        if data["version"] == VERSION and isinstance(data["files"], dict):
            return data["files"]
    except FileNotFoundError:
        pass
    except (OSError, ValueError, KeyError, TypeError) as e:
        log.warning("local index: %s", e)
    return {}


def save(file, index):
    try:
        file = Path(file)
        file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        temporary = file.with_suffix(".tmp")
        temporary.write_text(json.dumps({"version": VERSION, "files": index},
                                        separators=(",", ":")))
        os.replace(temporary, file)
    except OSError as e:
        log.warning("local index: %s", e)
