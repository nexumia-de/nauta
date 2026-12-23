"""Local songs in the server's pages (docs/local-music.md): the server's
albums and artists, read in the background and kept for a while, the
Overlay of the local library on them, and the server's answers to the
pages with the local songs merged in. No GTK."""
import logging
import threading
import time

from nauta.local_library import Matcher
from nauta.local_merge import Overlay

log = logging.getLogger("nauta.local")

# getAlbumList2 answers at most 500 albums a call (Navidrome
# server/subsonic/album_lists.go); at most 40 calls: 20 000 albums.
PAGE, MAX_PAGES = 500, 40
# Seconds the server's album and artist lists are kept, and seconds after
# a failure before they are asked for again.
KEEP, BACK_OFF = 15 * 60, 60
# The calls of nauta.api.Subsonic whose answers get the local songs.
METHODS = ("albums", "artists", "artist", "album", "search", "starred",
           "playlist")


class Stopped(Exception):
    """Reading the lists was given up: Offline Mode or Sign Out."""

    def __str__(self):
        return "Offline Mode is on"


def catalogue(api, stopped=lambda: False):
    """(albums, artists, articles, navidrome): every album and artist of
    the server, the articles it ignores when it sorts and whether it is
    Navidrome. Read until an empty answer: a server may answer fewer than
    PAGE albums a call.
    Raises Stopped between two calls once stopped() is true."""
    def go_on():
        if stopped():
            raise Stopped
    albums = []
    for _call in range(MAX_PAGES):
        go_on()
        found = api.albums("alphabeticalByName", PAGE, len(albums))
        if not found:
            break
        albums += found
    else:
        log.warning("local: the server's album list was cut at %d", len(albums))
    go_on()
    return (albums, *api.artist_index())


def in_thread(work):
    """Not in the workers of phosh_toolkit.tasks: up to 41 calls would
    hold one of the few the pages and covers share."""
    threading.Thread(target=work, daemon=True, name="local-lists").start()


class Online:
    """`local` is nauta.local_music.LocalMusic; its `aliases` are filled
    with the server's songs that are a file. ready() is called in the
    reading thread when the lists came for the first time, or after
    forget(): the pages shown before lack the local songs. `quiet()` says
    that no request may be sent (Offline Mode); `start(work)` runs the
    reading."""

    def __init__(self, local, ready=None, quiet=lambda: False, fetch=catalogue,
                 clock=time.monotonic, start=in_thread, pending=frozenset,
                 found=None):
        self.local = local
        self._ready = ready
        self._quiet = quiet
        # The local song ids that wait for the server (likes, playlist
        # entries, plays) and found({local id: server song}) for those it
        # has (docs/local-music.md#hand-over), called in the worker.
        self._pending = pending
        self._found = found
        self._searched = None      # the overlay the pending songs were looked for in
        self._seen = set()         # and the ids looked for there
        self._fetch = fetch
        self._clock = clock
        self._start = start
        self._lock = threading.Lock()
        self._lists = None         # catalogue() as last read
        self._read_at = None       # when; None: to be read again
        self._retry_at = None      # not before, after a failure
        self._reading = False
        self._asked = 0            # counts forget()
        self._announce = True      # ready() is due with the next lists
        self._closed = False
        self._overlay = None
        self._library = None       # the local artists the overlay was made of

    def close(self):
        """Signed out: stop reading, and never call ready()."""
        self._closed = True

    def forget(self):
        """Read the server's lists again at the next page (Refresh); until
        they are there the pages use the old ones."""
        with self._lock:
            self._read_at = self._retry_at = None
            self._asked += 1
            self._announce = True

    @property
    def latest(self):
        """The Overlay as it is, or None before the first lists. Never
        waits: for the main loop."""
        return self._overlay

    def answer(self, api, method, *args):
        """getattr(api, method)(*args), with the local songs merged in
        once the server's lists are there. A failure of the merge leaves
        the server's answer as it is. For worker threads."""
        result = getattr(api, method)(*args)
        if method not in METHODS or not self.local.has_songs():
            return result
        try:
            overlay = self.overlay(api)
            if overlay is None:
                return result
            merged = getattr(overlay, method)(result, *args)
        except Exception as error:  # the page shows the server's music
            log.warning("local: not merged into %s: %s", method, error)
            return result
        try:
            self.hand_over(api, overlay)
        except Exception as error:  # the page still shows
            log.warning("local: hand-over: %s", error)
        return merged

    def hand_over(self, api, overlay):
        """Look for the pending local songs among the songs of the
        server's album they belong to: each song once for each overlay (a
        new scan or the server's lists read again)."""
        if self._found is None:
            return
        with self._lock:
            if self._searched is not overlay:
                self._searched, self._seen = overlay, set()
            ids = set(self._pending()) - self._seen
            self._seen |= ids
        wanted = {}
        for local_id in ids:
            song = self.local.songs.get(local_id)
            album = overlay.server_album(song) if song else None
            if album is not None:
                wanted.setdefault(album, []).append(song)
        found = {}
        for album, songs in wanted.items():
            try:
                server = api.album(album).get("song") or []
            except Exception as error:
                log.info("local: hand-over, album %s: %s", album, error)
                with self._lock:    # looked for again on the next page
                    if self._searched is overlay:
                        self._seen -= {s["id"] for s in songs}
                continue
            matcher = Matcher(songs)
            for song in server:
                local = matcher.find(song)
                if local is not None:
                    found.setdefault(local["id"], song)
        if found:
            self._found(found)

    def absent(self, api, songs):
        """Those of the local `songs` the server lacks, in their order:
        asked before an upload. Always reads the server's lists: the ones
        kept for the pages may be from before an album came to the server,
        and its songs would be sent a second time. For a thread of its own;
        raises HttpError, or Stopped in Offline Mode."""
        def stopped():
            return self._closed or self._quiet()
        local = self.local
        lists = self._fetch(api, stopped)
        overlay = Overlay(local.songs, local.albums, local.artists, *lists)
        there = set()
        by_album = {}
        for song in songs:
            album = overlay.server_album(song)
            if album is not None:
                by_album.setdefault(album, []).append(song)
        for album, mine in by_album.items():
            if stopped():
                raise Stopped
            matcher = Matcher(api.album(album).get("song") or [])
            there |= {s["id"] for s in mine if matcher.find(s) is not None}
        return [s for s in songs if s["id"] not in there]

    def overlay(self, api=None):
        """The local library as it is now on the lists as last read, or
        None before the first. With `api` they are read in the background
        when they are due; no caller waits for that."""
        if api is not None and self._due():
            self._start(lambda: self._read(api))
        with self._lock:
            return self._current()

    def _due(self):
        """Whether to start reading; the caller then has to."""
        with self._lock:
            now = self._clock()
            if self._reading or self._closed or not self.local.has_songs() \
                    or (self._retry_at is not None and now < self._retry_at) \
                    or (self._read_at is not None and now - self._read_at <= KEEP):
                return False
            self._reading = True
            return True

    def _read(self, api):
        while True:
            asked = self._asked
            try:
                lists = self._fetch(api, lambda: self._closed or self._quiet())
            except Exception as error:
                stopped = isinstance(error, Stopped)
                if not stopped:
                    log.warning("local: can't read the server's lists: %s", error)
                with self._lock:
                    self._reading = False
                    # Not after forget(): the user asked meanwhile.
                    wait = not stopped and asked == self._asked
                    self._retry_at = self._clock() + BACK_OFF if wait else None
                return
            with self._lock:
                if asked != self._asked:
                    continue     # forget() meanwhile: these may be too old
                self._reading = False
                if self._closed:
                    return
                self._read_at, self._retry_at = self._clock(), None
                if lists != self._lists:
                    self._lists, self._library = lists, None
                announce, self._announce = self._announce, False
            try:
                self.overlay()      # made here, not when a page waits for it
            except Exception:
                log.exception("local: can't merge the server's lists")
                return
            try:
                # Not only with the next page: an upload waits for this
                # (docs/uploads.md).
                self.hand_over(api, self._overlay)
            except Exception as error:
                log.warning("local: hand-over: %s", error)
            if announce and self._ready is not None:
                self._ready()
            return

    def _current(self):
        """The Overlay, made again when the lists or the local library
        changed. Under the lock."""
        if self._lists is None:
            return None
        local = self.local
        # A scan replaces songs, albums and artists in this order on
        # the GTK thread: read artists first, the others are as new.
        artists = local.artists
        songs, albums = local.songs, local.albums
        if self._overlay is None or self._library is not artists:
            overlay = Overlay(songs, albums, artists, *self._lists,
                              aliases=local.aliases)
            # The pages seen before keep their ends: a page read after
            # the lists were read again takes the albums since then.
            if self._overlay is not None:
                overlay.ends = self._overlay.ends
            self._library, self._overlay = artists, overlay
        return self._overlay
