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
    server has it (for several liked together only the last one's id),
    "loaded" when the list came from the server."""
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
        self.set_all_liked(kind, [item], liked, done)

    def set_all_liked(self, kind, items, liked, done=None):
        """set_liked() for several songs (albums, artists), with one
        request."""
        local = [i for i in items if is_local(i["id"])]
        if local and self.local is not None and kind == SONG:
            # Only on this phone: kept here until the server has the song
            # (docs/local-music.md#hand-over).
            for item in local:
                self.local.set_liked(item, liked)
                self.emit("changed", item["id"])
            self.emit("saved", local[-1]["id"])
        ids = list(dict.fromkeys(i["id"] for i in items if not is_local(i["id"])))
        before = self.ids & set(ids)
        (self.ids.update if liked else self.ids.difference_update)(ids)
        for item_id in ids:
            self.emit("changed", item_id)
        sender = self.sender
        # Not reachable, or an earlier like of it waits or is on its way:
        # keep the order.
        kept = [i for i in ids if sender is not None and sender.keeps_star(kind, i)]
        if kept:
            sender.stars(kind, kept, liked)
        direct = [i for i in ids if i not in kept]
        if not direct:
            if done:
                done(None)
            return

        def answer(result, error):
            # A later like or unlike of an item went to the outbox
            # meanwhile (always, while this one was on its way): that one
            # is what the user wants now.
            latest = [i for i in direct if sender is None
                      or not sender.outbox.holds_star(kind, i)]
            if error is not None and sender is not None and sender.queue_after(error):
                if latest:
                    sender.stars(kind, latest, liked)
                error = None
            elif error is not None:
                for item_id in latest:
                    (self.ids.add if item_id in before else self.ids.discard)(item_id)
                    self.emit("changed", item_id)
            else:
                # Once: every listener reads all the likes again.
                self.emit("saved", direct[-1])
            if done:
                done(error)
        if sender is not None:
            sender.send_stars(kind, direct, liked, answer)
            return
        api = self.connection.api
        self.connection.call(
            lambda: api.star(**{kind + "_ids": direct}, starred=liked), answer)

    def toggle(self, kind, item, done=None):
        liked = not self.liked(item)
        self.set_liked(kind, item, liked, done)
        return liked
