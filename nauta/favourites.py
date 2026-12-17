"""What the user liked (starred) on the server: songs, albums and artists
(docs/library.md). Loaded once with getStarred2, kept current when Nauta
likes or unlikes something. No widgets."""
import logging

from gi.repository import GObject

from nauta.local_library import is_local

log = logging.getLogger("nauta.favourites")

SONG, ALBUM, ARTIST = "song", "album", "artist"


class Favourites(GObject.Object):
    """Signals: "changed" (item id) when one item is liked or unliked (at
    once, and again if the server refuses), "saved" (item id) once the
    server has it, "loaded" when the list came from the server."""
    __gsignals__ = {
        "changed": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
        "saved": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
        "loaded": (GObject.SignalFlags.RUN_FIRST, None, ()),
    }

    def __init__(self, connection):
        super().__init__()
        self.connection = connection
        self.ids = set()
        self.loaded = False
        # nauta.outbox_sender.Sender: likes made offline wait there.
        self.sender = None
        # nauta.local_state.LocalState: likes of songs only on this phone.
        self.local = None
        self._handlers = []

    def attach(self, sender):
        """Follow the sender: a like it sent is saved, one the server
        refused is undone."""
        self.detach()
        self.sender = sender
        self._handlers = [
            sender.connect("star-sent", lambda s, item_id: self.emit("saved", item_id)),
            sender.connect("star-refused", self._refused)]

    def detach(self):
        if self.sender is not None:
            for handler in self._handlers:
                self.sender.disconnect(handler)
        self.sender, self._handlers = None, []

    def _refused(self, sender, kind, item_id, liked, message):
        if not sender.outbox.holds_star(kind, item_id):
            (self.ids.discard if liked else self.ids.add)(item_id)
            self.emit("changed", item_id)

    def load(self, done=None):
        def answer(found, error):
            if error is None:
                self.ids = {item["id"] for kind in (SONG, ALBUM, ARTIST)
                            for item in found[kind]}
                self.loaded = True
                self.emit("loaded")
            else:
                log.info("liked items: %s", error)
            if done:
                done(found, error)
        self.connection.call(self.connection.api.starred, answer)

    def liked(self, item):
        """Whether a song, album or artist dict is liked."""
        if is_local(item.get("id")):
            return self.local is not None and self.local.liked(item["id"])
        if self.loaded:
            return item.get("id") in self.ids
        return bool(item.get("starred")) or item.get("id") in self.ids

    def set_liked(self, kind, item, liked, done=None):
        """Like or unlike; changes at once and back on an error.
        done(error)."""
        item_id = item["id"]
        if is_local(item_id):
            # Only on this phone: kept here until the server has the song
            # (docs/local-music.md#hand-over).
            if self.local is not None and kind == SONG:
                self.local.set_liked(item, liked)
                self.emit("changed", item_id)
                self.emit("saved", item_id)
            if done:
                done(None)
            return
        before = item_id in self.ids
        (self.ids.add if liked else self.ids.discard)(item_id)
        self.emit("changed", item_id)
        ids = {SONG: "song_ids", ALBUM: "album_ids", ARTIST: "artist_ids"}[kind]
        sender = self.sender
        if sender is not None and sender.keeps_star(kind, item_id):
            # Not reachable, or an earlier like of it waits or is on its
            # way: keep the order.
            sender.star(kind, item_id, liked)
            if done:
                done(None)
            return

        def answer(result, error):
            # A later like or unlike of it went to the outbox meanwhile
            # (always, while this one was on its way): that one is what
            # the user wants now.
            later = sender is not None and sender.outbox.holds_star(kind, item_id)
            if error is not None and sender is not None and sender.queue_after(error):
                if not later:
                    sender.star(kind, item_id, liked)
                error = None
            elif error is not None and not later:
                (self.ids.add if before else self.ids.discard)(item_id)
                self.emit("changed", item_id)
            else:
                self.emit("saved", item_id)
            if done:
                done(error)
        if sender is not None:
            sender.send_star(kind, item_id, liked, answer)
            return
        api = self.connection.api
        self.connection.call(
            lambda: api.star(**{ids: [item_id], "starred": liked}), answer)

    def toggle(self, kind, item, done=None):
        liked = not self.liked(item)
        self.set_liked(kind, item, liked, done)
        return liked
