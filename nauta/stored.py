"""The library as the phone holds it (docs/offline.md): the same calls as
nauta.api.Subsonic, answered from the downloaded collections' page data
and song files instead of the server. Pages read from either one
through Window.read. Blocking file reads, for worker threads. No GTK."""
import json
import threading

from phosh_toolkit.http import NETWORK, SERVER, HttpError

from nauta.local_library import Matcher, is_local
from nauta.offline_store import ALBUM, LIKED, LIKED_ID, PLAYLIST, key

NOT_HERE = "Not on this phone"


class Index:
    """What the downloaded songs make up: the songs on the phone by id,
    and the albums and artists they belong to. Built once per change."""

    def __init__(self, store, local=None):
        # Built in a worker while the main loop may add or remove
        # collections: a copy (one step under the GIL).
        self.collections = collections = dict(store.collections)
        self.snapshots = {}
        for collection_key in collections:
            self.snapshots[collection_key] = store.snapshot(collection_key) or {}
        self.songs = {}
        for kind, field in ((ALBUM, "song"), (PLAYLIST, "entry"), (LIKED, "song")):
            for collection_key, record in collections.items():
                if record["kind"] != kind:
                    continue
                for song in self.snapshots[collection_key].get(field) or []:
                    if store.is_done(song["id"]):
                        self.songs.setdefault(song["id"], song)
        # Songs from the music folders, except those that are also a
        # download: shown once, playing the download.
        self.local_albums = {}
        if local is not None:
            matcher = Matcher(list(self.songs.values()))
            for song in list(local.songs.values()):
                if matcher.find(song) is None:
                    self.songs.setdefault(song["id"], song)
            present = {s.get("albumId") for s in self.songs.values()}
            self.local_albums = {i: a for i, a in dict(local.albums).items()
                                 if i in present}
        self.albums = dict(self.local_albums)
        for collection_key, record in collections.items():
            data = self.snapshots[collection_key]
            if record["kind"] == ALBUM and any(
                    s["id"] in self.songs for s in data.get("song") or []):
                self.albums[record["id"]] = {
                    k: v for k, v in data.items() if k != "song"}
        for song in self.songs.values():
            album_id = song.get("albumId")
            if album_id and album_id not in self.albums:
                self.albums[album_id] = {
                    "id": album_id, "name": song.get("album") or "",
                    "artist": song.get("artist") or "",
                    "artistId": song.get("artistId"),
                    "coverArt": song.get("coverArt"), "year": song.get("year")}
        self.artists = {}
        for album in self.albums.values():
            artist_id = album.get("artistId")
            if not artist_id:
                continue
            artist = self.artists.setdefault(artist_id, {
                "id": artist_id, "name": album.get("artist") or "",
                "albumCount": 0})
            artist["albumCount"] += 1
        # Artists of songs on another artist's album (a compilation, a
        # guest): not listed, as on the server, but Go to Artist works.
        self.song_artists = {}
        for song in self.songs.values():
            artist_id = song.get("artistId")
            if artist_id and artist_id not in self.artists:
                self.song_artists[artist_id] = {
                    "id": artist_id, "name": song.get("artist") or "",
                    "albumCount": 0}

    def album_songs(self, album_id):
        songs = [s for s in self.songs.values() if s.get("albumId") == album_id]
        return sorted(songs, key=lambda s: (s.get("discNumber") or 1,
                                            s.get("track") or 0))


class Stored:
    """`liked` gives the ids of the liked items when the app knows them
    (nauta.favourites), else None: the Liked Songs download then says."""

    def __init__(self, store, extras, liked=lambda: None, local=None):
        self.store = store
        self.local = local
        self.extras = extras
        self.liked = liked
        self._index = None
        self._changes = 0
        self._lock = threading.Lock()

    def invalidate(self):
        """The downloads changed: read the page data again at the next
        call."""
        self._changes += 1
        self._index = None

    def index(self):
        with self._lock:
            if self._index is not None:
                return self._index
            changes = self._changes
            index = Index(self.store, self.local)
            # Not kept when the downloads changed while it was built.
            if changes == self._changes:
                self._index = index
            return index

    # --- the calls of nauta.api.Subsonic --------------------------------

    def albums(self, kind="newest", size=60, offset=0):
        """The albums with a song on the phone, by name (the server's
        orders need its play counts and dates)."""
        found = sorted(self.index().albums.values(),
                       key=lambda a: (a.get("name") or "").casefold())
        return found[offset:offset + size]

    def artists(self):
        return sorted(self.index().artists.values(),
                      key=lambda a: a["name"].casefold())

    def artist(self, artist_id):
        index = self.index()
        artist = index.artists.get(artist_id) or index.song_artists.get(artist_id)
        if artist is None:
            raise HttpError(SERVER, NOT_HERE)
        # Their own albums; for a guest, the albums with a song of theirs.
        albums = [a for a in index.albums.values() if a.get("artistId") == artist_id]
        if not albums:
            ids = {s.get("albumId") for s in index.songs.values()
                   if s.get("artistId") == artist_id}
            albums = [a for a in index.albums.values() if a["id"] in ids]
        return {**artist, "album": albums}

    def album(self, album_id):
        """The album as downloaded, with songs that are not on the phone
        yet; an album only some playlist brought is what is on the phone
        of it."""
        index = self.index()
        data = index.snapshots.get(key(ALBUM, album_id))
        if data:
            return dict(data)
        album = index.albums.get(album_id)
        if album is None:
            raise HttpError(SERVER, NOT_HERE)
        songs = index.album_songs(album_id)
        return {**album, "song": songs, "songCount": len(songs),
                "duration": sum(s.get("duration") or 0 for s in songs)}

    def playlists(self):
        index = self.index()
        found = []
        for collection_key, record in index.collections.items():
            if record["kind"] != PLAYLIST:
                continue
            data = index.snapshots.get(collection_key) or {}
            found.append({**{k: v for k, v in data.items() if k != "entry"},
                          "id": record["id"], "name": record["name"],
                          "changed": record.get("changed"),
                          "songCount": len(record["songs"])})
        return sorted(found, key=lambda p: (p.get("name") or "").casefold())

    def playlist(self, playlist_id):
        data = self.index().snapshots.get(key(PLAYLIST, playlist_id))
        if not data:
            raise HttpError(SERVER, NOT_HERE)
        return dict(data)

    def starred(self):
        """What the user liked and the phone has: the songs on it, and
        the albums and artists they belong to."""
        index = self.index()
        found = index.snapshots.get(key(LIKED, LIKED_ID)) or {}
        liked = self.liked()
        if liked is None:
            # Not loaded from the server yet: what was liked when the
            # collection was downloaded.
            liked = {i["id"] for field in ("song", "album", "artist")
                     for i in found.get(field) or []}

        def wanted(item):
            return item["id"] in liked
        # In the order of the Liked Songs collection, then the others.
        ordered = {s["id"]: index.songs[s["id"]] for s in found.get("song") or []
                   if s["id"] in index.songs}
        for song_id, song in index.songs.items():
            ordered.setdefault(song_id, song)
        return {
            "song": [s for s in ordered.values() if wanted(s)],
            "album": [a for a in index.albums.values() if wanted(a)],
            "artist": [a for a in index.artists.values() if wanted(a)]}

    def search(self, query, count=20):
        """Songs, albums and artists whose title, artist or album name
        has every word of `query`."""
        index = self.index()
        words = query.casefold().split()

        def has(*fields):
            haystack = " ".join(f or "" for f in fields).casefold()
            return all(w in haystack for w in words)
        return {
            "artist": [a for a in self.artists() if has(a["name"])][:count],
            "album": [a for a in self.albums(size=10 ** 6)
                      if has(a.get("name"), a.get("artist"))][:count],
            "song": [s for s in index.songs.values()
                     if has(s.get("title"), s.get("artist"), s.get("album"))
                     ][:count * 2]}

    def lyrics(self, song_id):
        """The lyrics saved with the song; none where the server had
        none. A song without saved lyrics (not downloaded) is an error,
        not "no lyrics"."""
        try:
            data = self.extras.lyrics_path(song_id).read_bytes()
        except OSError:
            raise HttpError(NETWORK, "Lyrics not on this phone") from None
        try:
            return json.loads(data) if data else []
        except ValueError:
            return []

    def cover(self, cover_id, size):
        """The cover saved with a downloaded song, at its own size; the
        picture of a local song's album."""
        if is_local(cover_id):
            data = self.local.cover(cover_id) if self.local is not None else None
            if data is None:
                raise HttpError(NETWORK, "No cover on this phone")
            return data
        try:
            return self.extras.cover_path(cover_id).read_bytes()
        except OSError:
            raise HttpError(NETWORK, "No cover on this phone") from None
