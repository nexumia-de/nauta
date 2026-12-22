"""Local songs in the server's pages (docs/local-music.md): the server's
albums and artists, fetched once and kept for a while, the Overlay of
the local library on them, and the server's answers to the pages with
the local songs merged in. Blocking calls, for worker threads. No GTK."""
import logging
import threading
import time

from nauta.local_merge import Overlay

log = logging.getLogger("nauta.local")

# getAlbumList2 answers at most 500 albums a call (Navidrome
# server/subsonic/album_lists.go); at most 40 calls: 20 000 albums.
PAGE, MAX_PAGES = 500, 40
# Seconds the server's album and artist lists are kept.
KEEP = 15 * 60
# The calls of nauta.api.Subsonic whose answers get the local songs.
METHODS = ("albums", "artists", "artist", "album", "search", "starred",
           "playlist")


def catalogue(api):
    """(albums, artists): every album and artist of the server. Read until
    an empty answer: a server may answer fewer than PAGE albums a call."""
    albums = []
    for _call in range(MAX_PAGES):
        found = api.albums("alphabeticalByName", PAGE, len(albums))
        if not found:
            break
        albums += found
    else:
        log.warning("local: the server's album list was cut at %d", len(albums))
    return albums, api.artists()


class Online:
    """`local` is nauta.local_music.LocalMusic; its `aliases` are filled
    with the server's songs that are a file."""

    def __init__(self, local, fetch=catalogue, clock=time.monotonic):
        self.local = local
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
            return getattr(self.overlay(api), method)(result, *args)
        except Exception as error:  # the page shows the server's music
            log.warning("local: not merged into %s: %s", method, error)
            return result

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
