"""Local songs in the server's pages (docs/local-music.md): the server's
albums and artists, fetched once and kept for a while, the Overlay of
the local library on them, and the server's answers to the pages with
the local songs merged in. Blocking calls, for worker threads. No GTK."""
import logging
import threading
import time

from nauta.local_library import Matcher
from nauta.local_merge import Overlay

log = logging.getLogger("nauta.local")

# getAlbumList2 answers at most 500 albums a call (Navidrome
# server/subsonic/album_lists.go); 40 pages: 20 000 albums.
PAGE, MAX_PAGES = 500, 40
# Seconds the server's album and artist lists are kept.
KEEP = 15 * 60
# The calls of nauta.api.Subsonic whose answers get the local songs.
METHODS = ("albums", "artists", "artist", "album", "search", "starred",
           "playlist")


def catalogue(api):
    """(albums, artists): every album and artist of the server."""
    albums = []
    for page in range(MAX_PAGES):
        found = api.albums("alphabeticalByName", PAGE, page * PAGE)
        albums += found
        if len(found) < PAGE:
            break
    return albums, api.artists()


class Online:
    """`local` is nauta.local_music.LocalMusic; its `aliases` are filled
    with the server's songs that are a file."""

    def __init__(self, local, fetch=catalogue, clock=time.monotonic,
                 pending=frozenset, found=None):
        self.local = local
        # The local song ids that wait for the server (likes, playlist
        # entries, plays) and found({local id: server song}) for those it
        # has (docs/local-music.md#hand-over), called in the worker.
        self._pending = pending
        self._found = found
        self._searched = None      # the overlay the pending songs were looked for in
        self._seen = set()         # and the ids looked for there
        self._fetch = fetch
        self._clock = clock
        self._lock = threading.Lock()
        self._catalogue = None     # (time, albums, artists)
        self._overlay = None
        self._library = None       # the local artists the overlay was made of

    def forget(self):
        """Fetch the server's lists again at the next page (pull to
        refresh, another account)."""
        with self._lock:
            self._catalogue = self._overlay = self._library = None

    def answer(self, api, method, *args):
        """getattr(api, method)(*args), with the local songs merged in.
        A failure of the merge leaves the server's answer as it is."""
        result = getattr(api, method)(*args)
        if method not in METHODS or not self.local.has_songs():
            return result
        try:
            overlay = self.overlay(api)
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

    def overlay(self, api):
        with self._lock:
            now = self._clock()
            stale = self._catalogue is None or now - self._catalogue[0] > KEEP
            if stale:
                self._catalogue = (now, *self._fetch(api))
            local = self.local
            # A scan replaces songs, albums and artists in this order on
            # the GTK thread: read artists first, the others are as new.
            artists = local.artists
            songs, albums = local.songs, local.albums
            if stale or self._overlay is None or self._library is not artists:
                self._library = artists
                ends = self._overlay.ends if self._overlay is not None else {}
                self._overlay = Overlay(songs, albums, artists,
                                        *self._catalogue[1:], aliases=local.aliases)
                # The pages seen before keep their ends: a page read after
                # the lists were fetched again takes the albums since then.
                self._overlay.ends = ends
            return self._overlay
