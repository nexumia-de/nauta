"""What the server says a downloaded collection holds now (docs/offline.md):
the album's songs, the playlist's entries (only when its `changed` time
moved), the songs the user liked. Blocking, for worker threads. No GTK."""
from dataclasses import dataclass, field

from nauta.local_library import is_local
from nauta.offline_store import ALBUM, LIKED, PLAYLIST


@dataclass
class Fresh:
    """A collection as the server has it. `snapshot` is the page data
    kept for browsing offline."""
    name: str
    songs: list
    changed: str = ""
    snapshot: dict = field(default_factory=dict)

    def __post_init__(self):
        # A file from a music folder on a server's page (a bonus track,
        # docs/local-music.md) is on the phone already and not on the
        # server to download.
        self.songs = [s for s in self.songs if not is_local(s["id"])]


def liked(found):
    """Liked Songs from getStarred2's answer."""
    return Fresh("Liked Songs", found["song"], "", found)


def album(data):
    return Fresh(data.get("name") or "Album", data.get("song") or [], "", data)


def playlist(data):
    return Fresh(data.get("name") or "Playlist", data.get("entry") or [],
                 data.get("changed") or "", data)


def fetch(api, record, complete):
    """Fresh for a stored collection record, or None when the server's
    playlist is unchanged since `record["changed"]` and `complete` (all
    its songs are on the phone). Raises HttpError."""
    kind = record["kind"]
    if kind == ALBUM:
        return album(api.album(record["id"]))
    if kind == PLAYLIST:
        data = api.playlist(record["id"])
        # Without a `changed` time the playlist is read every time.
        if complete and data.get("changed") \
                and data.get("changed") == record.get("changed") \
                and data.get("name") == record.get("name"):
            return None
        return playlist(data)
    if kind == LIKED:
        return liked(api.starred())
    raise ValueError(kind)
