"""Keeping downloaded collections up to date (docs/offline.md): one sync
at a time on the main loop, collection after collection, through the
account's connection. What the server answers is read by
nauta.offline_sync and applied by the caller. No GTK widgets."""
import logging

from phosh_toolkit.http import SERVER

from nauta import offline_sync
from nauta.offline_store import ALBUM, LIKED, PLAYLIST

log = logging.getLogger("nauta.offline")


class Updates:
    """`apply(record, fresh)` takes the server's answer for a stored
    collection record; `done()` runs after a sync went through all of
    its collections."""

    def __init__(self, connection, store, apply, done):
        self.connection = connection
        self.store = store
        self.apply = apply
        self.done = done
        self.running = False
        self.closed = False
        # Kinds a sync was asked for while another one ran.
        self._again = set()
        # (kind, id) of the collection being read, None once the user
        # edited it: the answer may be from before that.
        self._reading = None

    def outdate(self, kind, item_id):
        """The user edited a collection on the server: an answer still on
        its way is not taken, the collection is read again."""
        if self._reading == (kind, item_id):
            self._reading = None
            self._again.add(kind)

    def sync(self, kinds=None):
        """Compare the collections of these kinds (all without) with
        the server."""
        if self.closed:
            return
        kinds = set(kinds or (ALBUM, PLAYLIST, LIKED))
        if self.running:
            self._again |= kinds
            return
        records = [r for r in self.store.collections.values()
                   if r["kind"] in kinds]
        if not records or not self.connection.signed_in:
            return
        self.running = True
        self._next(records)

    def _next(self, records):
        if self.closed:
            return
        if not records:
            self.running = False
            self.done()
            if self._again:
                kinds, self._again = self._again, set()
                self.sync(kinds)
            return
        record = records.pop(0)
        conn = self.connection
        self._reading = record["kind"], record["id"]
        done, total = self.store.counts(record["kind"], record["id"])

        def finished(fresh, error):
            if self.closed:
                return
            current, self._reading = self._reading is not None, None
            if error is not None:
                log.info("sync %s: %s", record["kind"], error)
                if getattr(error, "kind", None) not in (SERVER,):
                    # No route, signed out: the rest would fail as well.
                    self.running = False
                    return
            elif fresh is not None and current:
                self.apply(record, fresh)
            self._next(records)
        conn.call(lambda: offline_sync.fetch(conn.api, record, done == total),
                  finished)
