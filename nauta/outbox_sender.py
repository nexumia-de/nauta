"""Sends the outbox to the server when the route is there (docs/outbox.md)
and is what the rest of the app talks to: plays, likes and playlist edits
go through it, directly when the server answers, into the outbox when it
does not. An entry leaves the outbox only after a successful answer; a
failed one is tried again with a growing pause."""
import logging

from gi.repository import GLib, GObject
from phosh_toolkit.http import AUTH, NETWORK, SERVER
from phosh_toolkit.router import OFFLINE
from phosh_toolkit.route import LOCAL, REMOTE

from nauta.api import SubsonicError
from nauta.outbox import (BATCH, CREATE, PLAY, PLAYLIST, STAR, apply, newer,
                          removal, removals)

log = logging.getLogger("nauta.outbox")

# Seconds before the first retry; doubled up to the longest.
FIRST_RETRY, LONGEST_RETRY = 30, 15 * 60
# send_playlist's answer when the server's playlist is newer.
CONFLICT = "conflict"


def send_op(api, playlist_id, op, songs=None):
    """One edit; `songs` are the server's songs now, when already read."""
    if op["op"] == "add":
        api.update_playlist(playlist_id, add=[s["id"] for s in op["songs"]])
    elif op["op"] == "remove":
        api.update_playlist(playlist_id, remove=[op["index"]])
    elif op["op"] == "remove-songs":
        # Checked against the server's list also when sent at once: the
        # songs were marked one by one, meanwhile it may have changed.
        if songs is None:
            songs = api.playlist(playlist_id).get("entry") or []
        places = removals(songs, op)["songs"]
        if places:
            api.update_playlist(playlist_id, remove=[p["index"] for p in places])
    elif op["op"] in ("insert", "insert-songs", "reorder"):
        # updatePlaylist only adds at the end and can't move: save the
        # whole list, made from the server's songs read just before. The
        # page's own may lack an edit that was still on its way (#186).
        if songs is None:
            songs = api.playlist(playlist_id).get("entry") or []
        before = [s.get("id") for s in songs]
        after = [s.get("id") for s in apply(op, "", songs)[1]]
        if after != before:
            api.set_playlist_songs(playlist_id, after)
    elif op["op"] == "order":
        api.set_playlist_songs(playlist_id, op["songs"])
    elif op["op"] == "rename":
        api.update_playlist(playlist_id, name=op["name"])


def send_playlist(api, entry, progress):
    """The edits of a playlist entry in order, unless the playlist changed
    on the server since the user saw it (CONFLICT). `progress` gets each
    edit that went through, so a retry goes on where this stopped."""
    # The server's songs, read when first needed and kept up to date here with
    # every edit sent, for the places of kept removals and moved rows.
    songs = None
    if not progress and entry.get("base"):
        server = api.playlist(entry["playlist"])
        if newer(server.get("changed"), entry["base"]):
            return CONFLICT
        songs = server.get("entry") or []
    for op in entry["ops"][len(progress):]:
        if op["op"] in ("remove", "insert", "remove-songs", "insert-songs",
                        "reorder"):
            if songs is None:
                songs = api.playlist(entry["playlist"]).get("entry") or []
            if op["op"] == "remove":
                op = removal(songs, op)
        if op is not None:
            send_op(api, entry["playlist"], op, songs)
            if op["op"] == "order":
                songs = None    # may name songs not in the list: read again
            elif songs is not None:
                songs = apply(op, "", songs)[1]
        progress.append(op)
    return None


def _key(entry):
    """What a direct request of the same thing is known by in
    Sender._direct."""
    if entry["type"] == STAR:
        return STAR, entry["kind"], entry["item"]
    if entry["type"] == PLAYLIST:
        return PLAYLIST, entry["playlist"]
    return None


# edit_playlist: kept behind an edit on its way, while the server is there.
BEHIND = "behind"


def refused(error):
    """The server understood and said no (a Subsonic error answer), as
    opposed to not being reached, an HTTP error or an answer that is not
    from a Subsonic server (a Wi-Fi login page, a proxy)."""
    return isinstance(error, SubsonicError) and error.kind == SERVER


class Sender(GObject.Object):
    """Signals: "star-sent" (item id) once the server has a like or unlike;
    "star-refused" (kind, item id, liked, message) when it will never take
    it; "problem" (message) for the user; "playlists-changed" after
    playlist edits were sent or dropped. For the open pages of a playlist:
    "playlist-edited" (playlist id) when edited() gives something else,
    "playlist-saved" (playlist id, [edits]) for the edits the server took,
    which edited() no longer applies."""
    __gsignals__ = {
        "star-sent": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
        "star-refused": (GObject.SignalFlags.RUN_FIRST, None,
                         (str, str, bool, str)),
        "problem": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
        "playlists-changed": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "playlist-edited": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
        "playlist-saved": (GObject.SignalFlags.RUN_FIRST, None, (str, object)),
    }

    def __init__(self, connection, outbox):
        super().__init__()
        self.connection = connection
        self.outbox = outbox
        self._busy = False
        self._closed = False
        self._batch = BATCH
        self._delay = FIRST_RETRY
        self._timer = 0
        # Likes and playlists with a direct request on its way: their
        # entries wait for its answer (requests run in parallel).
        self._direct = set()
        # {playlist id: its direct edit on its way}.
        self._edits = {}
        # when_settled(): [(playlist id, callback)].
        self._unsettled = []
        self._handler = connection.connect("state-changed", self._on_state)
        self.flush()

    def close(self):
        self._closed = True
        self._unsettled = []
        self.connection.disconnect(self._handler)
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0

    def _on_state(self, *_):
        self.flush()
        self._settle()      # offline, nobody waits for the edit's answer

    # --- for the app --------------------------------------------------

    @property
    def offline(self):
        return self.connection.state == OFFLINE

    def queue_after(self, error):
        """Whether a failed request is kept for later: the server could not
        be reached."""
        return self.offline or getattr(error, "kind", None) == NETWORK

    def play(self, song_id, at=None):
        """A song counted as played, now or at `at` (ms)."""
        self.outbox.play(song_id, at)
        self.flush()

    def plays(self, plays):
        """Earlier plays, [(song id, time in ms)]."""
        self.outbox.plays(plays)
        self.flush()

    def stars(self, kind, item_ids, liked):
        self.outbox.stars(kind, item_ids, liked)
        self.flush()

    def keeps_star(self, kind, item_id):
        """Whether a like or unlike of the item goes into the outbox to
        keep the order: offline, or an earlier one waits there or is on
        its way."""
        return self.offline or self.outbox.holds_star(kind, item_id) \
            or (STAR, kind, item_id) in self._direct

    def send_stars(self, kind, item_ids, liked, answer):
        """Likes or unlikes sent now in one request; later ones of the
        items wait for answer(result, error)."""
        api = self.connection.api
        self._send_direct(
            {(STAR, kind, item_id) for item_id in item_ids},
            lambda: api.star(**{kind + "_ids": list(item_ids)}, starred=liked), answer)

    def _send_direct(self, keys, work, answer):
        self._direct |= keys

        def finished(result, error):
            self._direct -= keys
            answer(result, error)
            self.flush()
            self._settle()
        self.connection.call(work, finished)

    def on_its_way(self, playlist_id):
        """Whether an edit of the playlist is on its way: whether a version
        read from the server now has it can't be told."""
        return (PLAYLIST, playlist_id) in self._direct \
            or self.outbox.sends_playlist(playlist_id)

    def unsettled(self, playlist_id):
        """Whether to wait for an edit on its way. Not while offline: the
        phone's version is read, and the answer may take as long as the
        request's timeout."""
        return not self.offline and self.on_its_way(playlist_id)

    def edited(self, playlist):
        """(name, songs) of the server's `playlist` with the user's edits it
        does not have yet: the one on its way, then those in the outbox."""
        name, songs = playlist.get("name") or "", playlist.get("entry") or []
        op = self._edits.get(playlist["id"])
        if op is not None:
            name, songs = apply(op, name, songs)
        return self.outbox.edited({**playlist, "name": name}, songs)

    def _tell(self, signal, *args):
        if not self._closed:
            self.emit(signal, *args)

    def when_settled(self, playlist_id, callback):
        """callback() once no edit of the playlist is on its way (now, when
        there is none, or offline): what is read from the server then lacks
        only those that wait in the outbox."""
        if self.unsettled(playlist_id):
            self._unsettled.append((playlist_id, callback))
        else:
            callback()

    def _settle(self):
        unsettled, self._unsettled = self._unsettled, []
        for playlist_id, callback in unsettled:
            self.when_settled(playlist_id, callback)

    def edit_playlist(self, playlist, op, done):
        """Edit a playlist: sent now when the server answers, else kept
        (also when earlier edits of it wait, to keep the order).
        done(error, queued): `queued` is False when sent, True when kept
        until the server can be reached, BEHIND when it follows an edit
        on its way (sent a moment later, no reason to tell the user)."""
        key = (PLAYLIST, playlist["id"])

        def keep(first=False, check=True, queued=True):
            self.outbox.edit_playlist(playlist, op, first, check)
            self._tell("playlist-edited", playlist["id"])
            self.flush()
            done(None, queued)
        if key in self._direct:
            # After our own edit on its way: no conflict check. Not kept
            # for a missing server: the answer says BEHIND, not True.
            keep(check=False, queued=BEHIND if not self.offline else True)
            return
        if self.offline or self.outbox.holds_playlist(playlist["id"]):
            keep()
            return

        def answer(result, error):
            del self._edits[playlist["id"]]
            if error is None:
                self._tell("playlist-saved", playlist["id"], [op])
                done(None, False)
            elif self.queue_after(error):
                # Edits kept while this one was on its way come after it.
                keep(first=True)
            else:
                done(error, False)
                self._tell("playlist-edited", playlist["id"])
        api = self.connection.api
        self._edits[playlist["id"]] = op
        self._tell("playlist-edited", playlist["id"])
        self._send_direct({key}, lambda: send_op(api, playlist["id"], op), answer)

    def create_playlist(self, name, songs, done):
        """Make a playlist: done(playlist, error, queued); `playlist` is
        None when it is made later."""
        def keep():
            self.outbox.create_playlist(name, songs)
            self.flush()
            done(None, None, True)
        if self.offline:
            keep()
            return

        def answer(playlist, error):
            if error is not None and self.queue_after(error):
                keep()
            else:
                done(playlist, error, False)
        api = self.connection.api
        self.connection.call(
            lambda: api.create_playlist(name, [s["id"] for s in songs]), answer)

    # --- sending ------------------------------------------------------

    def flush(self):
        """Send what waits, one step after the other, while the route is
        there."""
        if self._busy or self._closed or self.connection.state not in (LOCAL, REMOTE) \
                or not self.connection.signed_in:
            return
        self._busy = True
        self._batch = BATCH     # one at a time only until the refused play went
        self._next()

    def _next(self):
        step = self.outbox.step(self._batch)
        if step is None:
            self._busy = False
            self._batch = BATCH
            return
        kind, entries = step
        entry = entries[0]
        if _key(entry) in self._direct:
            # Sent after the direct request's answer (it calls flush).
            self._busy = False
            return
        self.outbox.begin(entries)
        api = self.connection.api
        progress = []
        if kind == PLAY:
            def work():
                api.scrobble_many([(e["song"], e["time"]) for e in entries])
        elif kind == STAR:
            def work():
                api.star(**{entry["kind"] + "_ids": [entry["item"]]},
                         starred=entry["liked"])
        elif kind == PLAYLIST:
            copy = self.outbox.snapshot(entries[0])

            def work():
                return send_playlist(api, copy, progress)
        else:
            def work():
                api.create_playlist(entry["name"], [s["id"] for s in entry["songs"]])

        def finished(result, error):
            self._finished(kind, entries, progress, result, error)
            self._settle()
        self.connection.call(work, finished)

    def _finished(self, kind, entries, progress, result, error):
        if self._closed:
            return
        outbox = self.outbox
        if kind == PLAYLIST:
            sent = entries[0]["ops"][:len(progress)]
            outbox.progress(entries[0], len(progress))
            if sent:
                self._tell("playlist-saved", entries[0]["playlist"], sent)
        if error is None:
            outbox.finish(entries)
            self._delay = FIRST_RETRY
            if kind == STAR:
                self.emit("star-sent", entries[0]["item"])
            elif kind == PLAYLIST:
                if result == CONFLICT:
                    outbox.drop_playlist(entries[0]["playlist"])
                    self.emit("problem", "Playlist changed on the server; your "
                              f"offline edits to “{entries[0]['name']}” were "
                              "not applied")
                self.emit("playlists-changed")
            elif kind == CREATE:
                self.emit("playlists-changed")
            self._next()
            return
        if refused(error):
            if kind == PLAY and len(entries) > 1:
                # One song the server does not know must not hold back the
                # others: send them one at a time.
                outbox.release(entries)
                self._batch = 1
                self._next()
                return
            outbox.finish(entries)
            self._batch = BATCH     # the refused play is gone
            log.info("outbox: the server refused a %s: %s", kind, error)
            self._dropped(kind, entries[0], str(error))
            self._next()
            return
        outbox.release(entries)
        self._busy = False
        log.info("outbox: %s", error)
        if getattr(error, "kind", None) != AUTH:
            self._retry_later()

    def _dropped(self, kind, entry, message):
        if kind == STAR:
            self.emit("star-refused", entry["kind"], entry["item"],
                      entry["liked"], message)
        elif kind == PLAYLIST:
            self.emit("problem", f"Can't send your offline edits to “{entry['name']}”: "
                                 f"{message}")
            self.emit("playlists-changed")
        elif kind == CREATE:
            self.emit("problem", f"Can't make the playlist “{entry['name']}”: {message}")
            self.emit("playlists-changed")

    def _retry_later(self):
        if self._timer:
            return
        delay, self._delay = self._delay, min(self._delay * 2, LONGEST_RETRY)

        def again():
            self._timer = 0
            self.flush()
            return GLib.SOURCE_REMOVE
        self._timer = GLib.timeout_add_seconds(delay, again)
