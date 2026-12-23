"""What the user did while the server could not be reached (docs/outbox.md):
plays, likes and playlist edits, kept in order in one file until they are
sent. Pure bookkeeping, no network, no GTK; nauta.outbox_sender sends
them."""
import copy
import json
import logging
import os
import re
import time
from datetime import datetime
from pathlib import Path

log = logging.getLogger("nauta.outbox")

VERSION = 1
# Entry types.
PLAY, STAR, PLAYLIST, CREATE = "play", "star", "playlist", "create"
# Navidrome takes several `id` with one `time` each in one scrobble.
BATCH = 50


def now_ms():
    return int(time.time() * 1000)


def newer(server, base):
    """Whether the server's playlist `changed` time is later than the
    local snapshot's. Without both there is nothing to compare."""
    if not server or not base:
        return False
    try:
        return _parse(server) > _parse(base)
    except (ValueError, TypeError):    # TypeError: with and without zone
        return server != base


def _parse(value):
    # Navidrome writes nanoseconds, datetime reads microseconds.
    return datetime.fromisoformat(
        re.sub(r"(\.\d{6})\d+", r"\1", value.replace("Z", "+00:00")))


class Outbox:
    """`entries` in the order they happened. Each has `n` (a number that
    only grows) and a `type`:

    - play: `song`, `time` (ms since the epoch)
    - star: `kind` (song, album, artist), `item`, `liked`
    - playlist: `playlist`, `name`, `base` (the playlist's `changed` time
      when the first edit was made; None when it need not be checked) and
      `ops`, each {"op": "add", "songs": [song dicts]}, {"op": "remove",
      "index", "song"}, {"op": "insert", "index", "song": song dict}
      (Undo of a removal), the same for several songs {"op":
      "remove-songs", "songs": [{"index", "song"}]} and {"op":
      "insert-songs", "songs": [{"index", "song": song dict}]} (indexes
      ascending, of the list with all of them), {"op": "reorder",
      "songs": [ids]} (rows moved: the songs there in this order),
      {"op": "order", "songs": [ids]} (these songs replace the list) or
      {"op": "rename", "name"}
    - create: `name`, `songs` (song dicts)

    Entries that are being sent (`sending`) are not changed."""

    def __init__(self, path):
        self.path = Path(path)
        self.entries = []
        self.sending = set()
        self._last = 0
        self.load()

    # --- disk ---------------------------------------------------------

    def load(self):
        try:
            data = json.loads(self.path.read_text())
            entries = data["entries"]
            if data.get("version") != VERSION or not isinstance(entries, list) \
                    or not all(isinstance(e, dict) and isinstance(e.get("n"), int)
                               and e.get("type") in (PLAY, STAR, PLAYLIST, CREATE)
                               for e in entries):
                raise ValueError("unknown layout")
        except FileNotFoundError:
            return
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            # Kept for a look; what it held is lost.
            log.warning("outbox: %s", e)
            try:
                os.replace(self.path, self.path.with_suffix(".bad"))
            except OSError:
                pass
            return
        self.entries = entries
        self._last = max((e["n"] for e in entries), default=0)

    def save(self):
        """A file that can't be written (disk full) leaves the entries in
        memory: they are still sent, but lost when the app quits."""
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            temporary = self.path.with_suffix(".tmp")
            temporary.write_text(json.dumps(
                {"version": VERSION, "entries": self.entries}, separators=(",", ":")))
            os.replace(temporary, self.path)
        except OSError as e:
            log.warning("outbox: can't save: %s", e)

    def _add(self, entry, save=True):
        self._last += 1
        entry["n"] = self._last
        self.entries.append(entry)
        if save:
            self.save()
        return entry

    def _drop_pending(self, keep):
        self.entries = [e for e in self.entries
                        if e["n"] in self.sending or keep(e)]

    # --- what happens -------------------------------------------------

    def play(self, song_id, at=None):
        return self._add({"type": PLAY, "song": song_id,
                          "time": at if at is not None else now_ms()})

    def plays(self, plays):
        """Many plays, [(song id, time in ms)], with the file written once."""
        for song_id, at in plays:
            self._add({"type": PLAY, "song": song_id, "time": at}, save=False)
        self.save()

    def star(self, kind, item_id, liked):
        """The last action on an item wins: earlier ones not sent yet go."""
        self.stars(kind, [item_id], liked)
        return self.entries[-1]

    def stars(self, kind, item_ids, liked):
        """star() for many items, with the file written once."""
        wanted = set(item_ids)
        self._drop_pending(lambda e: not (
            e["type"] == STAR and e["kind"] == kind and e["item"] in wanted))
        for item_id in item_ids:
            self._add({"type": STAR, "kind": kind, "item": item_id,
                       "liked": bool(liked)}, save=False)
        self.save()

    def edit_playlist(self, playlist, op, first=False, check=True):
        """Keep an edit of a playlist (the dict as the user saw it: `id`,
        `name`, `changed`). It joins the playlist's entry that is not
        being sent; otherwise it starts one, checked against the server
        only when no other entry of the playlist went first and `check`
        (False: it follows our own edit that is on its way). `first`: the
        edit was made before the waiting ones (a direct send that failed
        while they were kept); then they are checked from its view."""
        mine = [e for e in self.entries
                if e["type"] == PLAYLIST and e["playlist"] == playlist["id"]]
        waiting = [e for e in mine if e["n"] not in self.sending]
        if waiting:
            entry = waiting[0]
            if first:
                entry["ops"].insert(0, op)
                if entry is mine[0]:
                    entry["base"] = playlist.get("changed") or None
            else:
                entry["ops"].append(op)
            if op["op"] == "rename" and not (first and any(
                    o["op"] == "rename" for o in entry["ops"][1:])):
                entry["name"] = op["name"]
            self.save()
            return entry
        return self._add({"type": PLAYLIST, "playlist": playlist["id"],
                          "name": op.get("name") or playlist.get("name") or "",
                          "base": None if mine or not check
                          else playlist.get("changed") or None,
                          "ops": [op]})

    def create_playlist(self, name, songs=()):
        return self._add({"type": CREATE, "name": name, "songs": list(songs)})

    # --- what is waiting ----------------------------------------------

    def holds_star(self, kind, item_id):
        return any(e["type"] == STAR and e["kind"] == kind and e["item"] == item_id
                   for e in self.entries)

    def waiting_stars(self):
        """{item id: liked} of the likes and unlikes the server does not
        have yet, the last action on an item."""
        return {e["item"]: e["liked"] for e in self.entries if e["type"] == STAR}

    def drop_playlist(self, playlist_id):
        """The server's version won: the playlist's waiting edits go too
        (they were made on top of the dropped ones)."""
        self._drop_pending(lambda e: not (
            e["type"] == PLAYLIST and e["playlist"] == playlist_id))
        self.save()

    def holds_playlist(self, playlist_id):
        return any(e["type"] == PLAYLIST and e["playlist"] == playlist_id
                   for e in self.entries)

    def sends_playlist(self, playlist_id):
        """Whether edits of the playlist are being sent."""
        return any(e["type"] == PLAYLIST and e["playlist"] == playlist_id
                   and e["n"] in self.sending for e in self.entries)

    def edited(self, playlist, songs):
        """(name, songs) of a playlist with its waiting edits applied;
        `songs` are the song dicts the page has."""
        name, songs = playlist.get("name") or "", list(songs)
        for entry in self.entries:
            if entry["type"] != PLAYLIST or entry["playlist"] != playlist["id"]:
                continue
            for op in entry["ops"]:
                name, songs = apply(op, name, songs)
        return name, songs

    # --- sending ------------------------------------------------------

    def step(self, batch=BATCH):
        """The next thing to send: (type, [entries]), or None. Plays that
        follow each other go together, up to `batch`."""
        waiting = [e for e in self.entries if e["n"] not in self.sending]
        if not waiting:
            return None
        first = waiting[0]
        if first["type"] != PLAY:
            return first["type"], [first]
        run = []
        for entry in waiting:
            if entry["type"] != PLAY or len(run) == batch:
                break
            run.append(entry)
        return PLAY, run

    def begin(self, entries):
        self.sending |= {e["n"] for e in entries}

    def release(self, entries):
        """Sending failed, the entries stay."""
        self.sending -= {e["n"] for e in entries}

    def finish(self, entries):
        """The server has them (or can never take them): they go."""
        numbers = {e["n"] for e in entries}
        self.sending -= numbers
        self.entries = [e for e in self.entries if e["n"] not in numbers]
        self.save()

    def progress(self, entry, count):
        """The first `count` edits of a playlist entry are on the server:
        the rest need no check any more."""
        if count:
            del entry["ops"][:count]
            entry["base"] = None
            self.save()

    def snapshot(self, entry):
        """A copy of an entry for the worker thread."""
        return copy.deepcopy(entry)


def apply(op, name, songs):
    """One edit applied to a playlist's name and song list."""
    if op["op"] == "add":
        return name, songs + list(op["songs"])
    if op["op"] == "remove":
        op = removal(songs, op)
        if op is not None:
            songs = songs[:op["index"]] + songs[op["index"] + 1:]
        return name, songs
    if op["op"] == "remove-songs":
        gone = {place["index"] for place in removals(songs, op)["songs"]}
        return name, [s for n, s in enumerate(songs) if n not in gone]
    if op["op"] == "insert":
        index = min(max(op["index"], 0), len(songs))
        return name, songs[:index] + [op["song"]] + songs[index:]
    if op["op"] == "insert-songs":
        songs = list(songs)
        for place in op["songs"]:
            songs.insert(max(place["index"], 0), place["song"])
        return name, songs
    if op["op"] == "reorder":
        return name, reordered(songs, op["songs"])
    if op["op"] == "order":
        by_id = {s.get("id"): s for s in songs}
        return name, [by_id[i] for i in op["songs"] if i in by_id]
    if op["op"] == "rename":
        return op["name"], songs
    return name, songs


def replaced(playlist, name, songs):
    """The page data `playlist` with another name and other songs."""
    def length(entries):
        return sum(s.get("duration") or 0 for s in entries)
    duration = (playlist.get("duration") or 0) \
        + length(songs) - length(playlist.get("entry") or [])
    return {**playlist, "name": name, "entry": songs, "songCount": len(songs),
            "duration": max(duration, 0)}


def applied(ops, playlist):
    """The page data `playlist` with the edits `ops`."""
    name, songs = playlist.get("name") or "", playlist.get("entry") or []
    for op in ops:
        name, songs = apply(op, name, songs)
    return replaced(playlist, name, songs)


def reordered(songs, ids):
    """`songs` in the order `ids`, which the user made on a list that may be
    older: a song taken out since does not come back, one added since keeps
    its place."""
    places = {}
    for n, song in enumerate(songs):
        places.setdefault(song.get("id"), []).append(n)
    known = [places[i].pop(0) for i in ids if places.get(i)]
    order = list(known)
    for n in sorted(set(range(len(songs))) - set(known)):
        order.insert(n, n)
    return [songs[n] for n in order]


def removal(songs, op):
    """A kept removal as it fits `songs` now: at its index when its song
    is there, else at the song's first place; None when the song is gone.
    The server removes by index only, and a stale one would take another
    song out of the playlist."""
    index = op["index"]
    if 0 <= index < len(songs) and songs[index].get("id") == op["song"]:
        return op
    index = next((i for i, s in enumerate(songs) if s.get("id") == op["song"]), -1)
    return {**op, "index": index} if index >= 0 else None


def removals(songs, op):
    """removal() for several songs ("remove-songs"): those at their index
    first, then each other one at the first place of its song that is not
    taken; songs that are gone are left out."""
    songs, found = [s.get("id") for s in songs], {}
    moved = []
    for place in op["songs"]:
        index = place["index"]
        if 0 <= index < len(songs) and songs[index] == place["song"]:
            found[index] = place
        else:
            moved.append(place)
    for place in moved:
        index = next((i for i, song in enumerate(songs)
                      if song == place["song"] and i not in found), None)
        if index is not None:
            found[index] = place
    return {**op, "songs": [{**found[i], "index": i} for i in sorted(found)]}
