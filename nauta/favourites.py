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
        # Unliked here: what a song's page data on the phone says is older.
        # Only of use until the server's list is there.
        self.unliked = set()
        self.loaded = False
        # Lists on their way from the server, and {item id: liked} of what
        # the server took meanwhile: a list may be from before it.
        self._loading = 0
        self._taken = {}
        # {item id: liked} sent at once, the answer not there yet.
        self._direct = {}
        # nauta.outbox_sender.Sender: likes made offline wait there.
        self.sender = None
        # nauta.local_state.LocalState: likes of songs only on this phone.
        self.local = None
        self._handlers = []

    def attach(self, sender):
        """Follow the sender of an account: a like it sent is saved, one
        the server refused is undone. Its waiting likes and unlikes count
        from the start, also when the server can't be reached."""
        self.detach()
        self.sender = sender
        self.ids, self.unliked, self.loaded = set(), set(), False
        self._taken, self._direct = {}, {}
        self._mark(sender.outbox.waiting_stars())
        self._handlers = [
            sender.connect("star-sent", self._sent),
            sender.connect("star-refused", self._refused)]

    def detach(self):
        if self.sender is not None:
            for handler in self._handlers:
                self.sender.disconnect(handler)
        self.sender, self._handlers = None, []

    def _mark(self, likes):
        """Note {item id: liked}."""
        for item_id, liked in likes.items():
            (self.ids.add if liked else self.ids.discard)(item_id)
            (self.unliked.discard if liked else self.unliked.add)(item_id)

    def _sent(self, sender, item_id):
        self._taken[item_id] = item_id in self.ids
        self.emit("saved", item_id)

    def _refused(self, sender, kind, item_id, liked, message):
        if not sender.outbox.holds_star(kind, item_id):
            (self.ids.discard if liked else self.ids.add)(item_id)
            self.unliked.discard(item_id)
            self.emit("changed", item_id)

    def load(self, done=None):
        if not self._loading:
            self._taken = {}
        self._loading += 1

        def answer(found, error):
            self._loading -= 1
            if error is None:
                self.ids = {item["id"] for kind in (SONG, ALBUM, ARTIST)
                            for item in found[kind]}
                self.unliked = set()
                self._mark(self._taken)
                self._mark(self._direct)
                if self.sender is not None:
                    self._mark(self.sender.outbox.waiting_stars())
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
        return item.get("id") in self.ids or (
            bool(item.get("starred")) and item.get("id") not in self.unliked)

    def current(self, downloaded):
        """The ids of what is liked; `downloaded` are those the phone knew
        when it last downloaded Liked Songs, used until the server's list
        is there. Called in worker threads."""
        return self.ids if self.loaded else downloaded - self.unliked | self.ids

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
        before, unliked = self.ids & set(ids), self.unliked & set(ids)
        self._mark(dict.fromkeys(ids, liked))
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

        self._direct.update(dict.fromkeys(direct, liked))

        def answer(result, error):
            for item_id in direct:
                self._direct.pop(item_id, None)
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
                    (self.unliked.add if item_id in unliked
                     else self.unliked.discard)(item_id)
                    self.emit("changed", item_id)
            else:
                self._taken.update(dict.fromkeys(latest, liked))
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
