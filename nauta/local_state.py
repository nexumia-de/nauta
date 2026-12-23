"""What the user did with songs that are only on this phone
(docs/local-music.md): likes, playlist entries with their place, plays and
playlists of their own (nauta.phone_playlists), kept until the song is found on the server and handed over to it. Pure
bookkeeping over one file per account, no GTK."""
import json
import logging
import os
import uuid
from pathlib import Path

from nauta.local_library import is_local
from nauta.phone_playlists import PhonePlaylists, is_phone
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


class LocalState(PhonePlaylists):
    """`likes` {local song id: song}, `plays` [{"song", "time" (ms)}],
    `entries` {playlist id: [{"key", "after": the server song it
    follows, None at the start, "song"}]} in the order shown; `playlists`
    see PhonePlaylists."""

    def __init__(self, path):
        super().__init__()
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
            # Not in the files of before the phone's playlists.
            playlists = data.get("playlists")
            self.playlists = {
                i: {"name": p["name"]} for i, p in playlists.items()
                if is_phone(i) and isinstance(p, dict)
                and isinstance(p.get("name"), str)} \
                if isinstance(playlists, dict) else {}
        except FileNotFoundError:
            pass
        except (OSError, ValueError, KeyError, TypeError) as e:
            log.warning("local state: %s", e)
        self._changed(save=False)

    def save(self):
        """Whether the file was written."""
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            temporary = self.path.with_suffix(".tmp")
            temporary.write_text(json.dumps(
                {"likes": self.likes, "plays": self.plays, "entries": self.entries,
                 "playlists": self.playlists},
                separators=(",", ":")))
            os.replace(temporary, self.path)
        except OSError as e:
            log.warning("local state: %s", e)
            return False
        return True

    def adopt(self, path):
        """Take over the likes, plays and playlists kept in the file `path`
        by the use without a server, and remove the file once they are
        saved here. Doing it twice adds nothing twice. All or
        nothing: were they used here while the file stays, the next start
        would bring back plays that the server has got meanwhile."""
        other = LocalState(path)
        if not (other.likes or other.plays or other.playlists):
            return
        before = self.likes, self.plays, self.playlists, self.entries
        self.likes = {**self.likes, **{i: s for i, s in other.likes.items()
                                       if i not in self.likes}}
        known = {(p["song"]["id"], p["time"]) for p in self.plays}
        self.plays = sorted(
            self.plays + [p for p in other.plays
                          if (p["song"]["id"], p["time"]) not in known],
            key=lambda p: p["time"])
        new = [i for i in other.playlists if i not in self.playlists]
        self.playlists = {**self.playlists, **{i: other.playlists[i] for i in new}}
        self.entries = {**self.entries,
                        **{i: other.entries.get(i, []) for i in new}}
        saved = self.save()
        try:
            if saved:
                other.path.unlink(missing_ok=True)
        except OSError as e:
            log.warning("local state: %s", e)
            saved = False
        if not saved:
            self.likes, self.plays, self.playlists, self.entries = before
            self.save()
        self._changed(save=False)

    def _changed(self, save=True):
        self.entries = {p: e for p, e in self.entries.items() if e}
        self.pending = frozenset(
            [*self.likes, *(p["song"]["id"] for p in self.plays),
             *(e["song"]["id"] for items in self.entries.values() for e in items
               if is_local(e["song"]["id"]))])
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

    @staticmethod
    def new_entry(after, song):
        return _entry(after, _fields(song))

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
                items.append(self.new_entry(after, song))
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
        """`found` {local song id: the server's song}: takes out the likes
        and plays of them. {"likes": [(server song, song)], "plays":
        [(server song, time)], "playlists": [ids of the playlists with
        entries of them, which stay until take() or made()]}."""
        likes = [(found[i], self.likes.pop(i)) for i in list(self.likes)
                 if i in found]
        plays = [(found[p["song"]["id"]], p["time"]) for p in self.plays
                 if p["song"]["id"] in found]
        self.plays = [p for p in self.plays if p["song"]["id"] not in found]
        playlists = [i for i, items in self.entries.items()
                     if any(e["song"]["id"] in found for e in items)]
        if likes or plays:
            self._changed()
        return {"likes": likes, "plays": plays, "playlists": playlists}

    def take(self, playlist_id, found):
        """Takes out the entries of the `found` songs: [(after, server
        song, the entry)] in the order shown. An entry that stays and came
        after one of them now follows its song on the server."""
        taken, kept, now = [], [], {}
        for entry in self.entries.get(playlist_id, ()):
            after = entry["after"]
            song = found.get(entry["song"]["id"])
            if song is not None:
                taken.append((after, song, entry))
                now[after] = song["id"]
            else:
                kept.append({**entry, "after": now.get(after, after)})
        if taken:
            self.entries[playlist_id] = kept
            self._changed()
        return taken

    def restore(self, playlist_id, entry, song):
        """The server did not take `song` for `entry`: it waits again,
        before the entries that take() put after the song."""
        items = self.entries.get(playlist_id, [])
        n = next((n for n, e in enumerate(items) if e["after"] == song["id"]),
                 len(items))
        self.entries[playlist_id] = items[:n] + [entry] + [
            {**e, "after": entry["after"]} if e["after"] == song["id"] else e
            for e in items[n:]]
        self._changed()


def insertions(server, handed):
    """Where the handed-over songs go into the server's list `server`:
    [(index, song)], ascending, each index valid once the ones before are
    inserted. `handed` is [(after, song)] in the order shown (`song` is
    passed on as it is); songs after the same server song keep their order."""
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
