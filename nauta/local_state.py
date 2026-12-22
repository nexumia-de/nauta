"""What the user did with songs that are only on this phone
(docs/local-music.md): likes, playlist entries with their place and plays,
kept until the song is found on the server and handed over to it. Pure
bookkeeping over one file per account, no GTK."""
import json
import logging
import os
import uuid
from pathlib import Path

from nauta.local_library import is_local
from nauta.play_history import FIELDS, now_ms

log = logging.getLogger("nauta.local")

# Set on a song of a playlist page that is a local entry: the entry's
# `key`, which stays the same while other entries come and go.
ENTRY = "localEntry"
# `after` of an entry added while the playlist could not be read: at the
# end.
END = ""


def _fields(song):
    return {k: song[k] for k in FIELDS if song.get(k) is not None}


def _song(item):
    """Whether a stored like, play or entry has a song with an id."""
    return isinstance(item, dict) and isinstance(item.get("song"), dict) \
        and isinstance(item["song"].get("id"), str)


def _entry(after, song):
    return {"key": uuid.uuid4().hex, "after": after, "song": song}


class LocalState:
    """`likes` {local song id: song}, `plays` [{"song", "time" (ms)}],
    `entries` {playlist id: [{"key", "after": the server song it
    follows, None at the start, "song"}]} in the order shown."""

    def __init__(self, path):
        self.path = Path(path)
        self.likes, self.plays, self.entries = {}, [], {}
        # The local song ids waiting for the server; read by a worker
        # thread, so replaced, never changed.
        self.pending = frozenset()
        self.load()

    # --- disk ---------------------------------------------------------

    def load(self):
        try:
            data = json.loads(self.path.read_text())
            likes, plays, entries = data["likes"], data["plays"], data["entries"]
            if not (isinstance(likes, dict) and isinstance(plays, list)
                    and isinstance(entries, dict)):
                raise ValueError("unknown layout")
            self.likes = {i: s for i, s in likes.items()
                          if isinstance(s, dict) and s.get("id") == i}
            self.plays = [p for p in plays if _song(p)
                          and isinstance(p.get("time"), int)]
            self.entries = {
                p: [{**_entry(e.get("after"), e["song"]), **e} for e in items
                    if _song(e) and "after" in e
                    and isinstance(e["after"], (str, type(None)))]
                for p, items in entries.items() if isinstance(items, list)}
        except FileNotFoundError:
            pass
        except (OSError, ValueError, KeyError, TypeError) as e:
            log.warning("local state: %s", e)
        self._changed(save=False)

    def save(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            temporary = self.path.with_suffix(".tmp")
            temporary.write_text(json.dumps(
                {"likes": self.likes, "plays": self.plays, "entries": self.entries},
                separators=(",", ":")))
            os.replace(temporary, self.path)
        except OSError as e:
            log.warning("local state: %s", e)

    def _changed(self, save=True):
        self.entries = {p: e for p, e in self.entries.items() if e}
        self.pending = frozenset(
            [*self.likes, *(p["song"]["id"] for p in self.plays),
             *(e["song"]["id"] for items in self.entries.values() for e in items)])
        if save:
            self.save()

    # --- likes --------------------------------------------------------

    def liked(self, song_id):
        return song_id in self.likes

    def set_liked(self, song, liked):
        if liked:
            self.likes[song["id"]] = _fields(song)
        else:
            self.likes.pop(song["id"], None)
        self._changed()

    def liked_songs(self):
        """The liked songs, the latest first."""
        return list(reversed(self.likes.values()))

    # --- plays --------------------------------------------------------

    def play(self, song, at=None):
        self.plays.append({"song": _fields(song),
                           "time": at if at is not None else now_ms()})
        self._changed()

    # --- playlist entries ---------------------------------------------

    def count(self, playlist_id):
        return len(self.entries.get(playlist_id, ()))

    def add(self, playlist_id, songs, tail):
        """Add `songs` (the server's and local ones, in order) to a
        playlist whose last server song is `tail` (None when empty, END
        when not known); the server's are added by the caller at the end.
        Each local song follows the server song before it in `songs`, else
        `tail`. The local songs added."""
        after, added = tail, []
        items = self.entries.setdefault(playlist_id, [])
        for song in songs:
            if is_local(song.get("id")):
                items.append(_entry(after, _fields(song)))
                added.append(song)
            else:
                after = song["id"]
        self._changed()
        return added

    def merged(self, playlist_id, server):
        """The server's songs of a playlist with its local entries in their
        place; an entry whose server song is gone comes last. Local
        entries carry ENTRY."""
        items = list(enumerate(self.entries.get(playlist_id, ())))
        if not items:
            return list(server)
        def shown(e):
            return {**e["song"], ENTRY: e["key"]}
        out = [shown(e) for n, e in items if e["after"] is None]
        placed = {n for n, e in items if e["after"] is None}
        for song in server:
            out.append(song)
            for n, e in items:
                if n not in placed and e["after"] == song.get("id"):
                    out.append(shown(e))
                    placed.add(n)
        return out + [shown(e) for n, e in items if n not in placed]

    def remove(self, playlist_id, key):
        """Take out the local entry `key`; (n, entry) for insert(), None
        when it is gone already (handed over meanwhile)."""
        items = self.entries.get(playlist_id, [])
        for n, entry in enumerate(items):
            if entry["key"] == key:
                del items[n]
                self._changed()
                return n, entry
        return None

    def insert(self, playlist_id, n, entry):
        """Put an entry back (Undo)."""
        items = self.entries.setdefault(playlist_id, [])
        items.insert(min(n, len(items)), entry)
        self._changed()

    def set_order(self, playlist_id, songs):
        """The playlist was put in the order `songs` (as merged() gave
        them): each local entry now follows the server song before it.
        The server's songs in their new order. Entries `songs` lacks (added
        or handed over since the page was read) stay as they are."""
        old = {e["key"]: e for e in self.entries.get(playlist_id, [])}
        after, items, server = None, [], []
        for song in songs:
            if ENTRY not in song:
                server.append(song)
                after = song["id"]
            elif song[ENTRY] in old:
                items.append({**old.pop(song[ENTRY]), "after": after})
        items += old.values()
        if items:
            self.entries[playlist_id] = items
        else:
            self.entries.pop(playlist_id, None)
        self._changed()
        return server

    # --- hand-over ----------------------------------------------------

    def hand_over(self, found):
        """`found` {local song id: the server's song}: takes out what of
        them waits here. {"likes": [server songs], "plays": [(server song,
        time)], "entries": {playlist id: [(after, server song, the entry)]}}."""
        handed = {"likes": [], "plays": [], "entries": {}}
        for local_id in [i for i in self.likes if i in found]:
            del self.likes[local_id]
            handed["likes"].append(found[local_id])
        kept = []
        for play in self.plays:
            song = found.get(play["song"]["id"])
            if song is None:
                kept.append(play)
            else:
                handed["plays"].append((song, play["time"]))
        self.plays = kept
        for playlist_id, items in self.entries.items():
            moving = [e for e in items if e["song"]["id"] in found]
            if moving:
                self.entries[playlist_id] = [e for e in items if e not in moving]
                handed["entries"][playlist_id] = [
                    (e["after"], found[e["song"]["id"]], e) for e in moving]
        self._changed()
        return handed

    def restore(self, playlist_id, entries):
        """Entries whose hand-over failed wait again."""
        self.entries.setdefault(playlist_id, []).extend(entries)
        self._changed()


def insertions(server, handed):
    """Where the handed-over songs go into the server's list `server`:
    [(index, song)], ascending, each index valid once the ones before are
    inserted. `handed` is [(after, song)] in the order shown; songs after
    the same server song keep their order."""
    out = [(s.get("id"), False) for s in server]
    for after, song in handed:
        if after is None:
            index = 0
        else:
            ids = [i for i, new in out if not new]
            index = len(out) if after not in ids else \
                next(n for n, (i, new) in enumerate(out) if i == after and not new) + 1
        while index < len(out) and out[index][1]:
            index += 1
        out.insert(index, (song, True))
    return [(n, s) for n, (s, new) in enumerate(out) if new]
