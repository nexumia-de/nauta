"""Local songs in the server's answers (docs/local-music.md): which local
albums and artists the server has too, the local-only ones added to the
server's album list, artists, artist and album pages and search, and the
server's songs that are also a file (`aliases`, they play from the file).
Pure functions. No GTK."""
from nauta.local_library import Matcher, is_local, matches, norm
from nauta.server_order import Order

# Set on the local items added to a server answer: the albums view pages
# through the server's albums without them.
MERGED = "merged"
# The albums view stops paging here: its last page gets the local-only
# albums that sort after it, as a short page would.
MAX_ALBUMS = 2000


def has_merged(items):
    """Whether local items were added to this list already."""
    return any(item.get(MERGED) for item in items or ())


def from_phone(items):
    """Whether this list is the phone's own answer (the server could not
    be reached, nauta.reader): its local items are there already."""
    return any(is_local(item["id"]) and not item.get(MERGED) for item in items or ())


def _name(text):
    """`text` normalised, or as it is where nothing would be left: "÷"
    and "×" are two albums."""
    return norm(text) or str(text or "").strip().casefold()


def _first_year(album):
    """The year the album first came out, None if not known."""
    return (album.get("originalReleaseDate") or {}).get("year") or None


def _years(album):
    """Every year the album's tags name: the server's `year` is that of
    the original where it knows it, a file's is that of its edition."""
    years = {album.get("year"), _first_year(album),
             (album.get("releaseDate") or {}).get("year")}
    return {year for year in years if year}


def _namesakes(album, other):
    """Whether two albums of the same artist and name are different ones
    (#228): both have a MusicBrainz album id, the ids differ, and so do
    the years. The ids alone do not say it: a reissue has its own."""
    ids = album.get("musicBrainzId"), other.get("musicBrainzId")
    if not all(ids) or ids[0] == ids[1]:
        return False
    first = _first_year(album), _first_year(other)
    if all(first):
        return first[0] != first[1]
    years = _years(album), _years(other)
    return all(years) and years[0].isdisjoint(years[1])


def same_albums(albums, others):
    """{id: id of the same album in `others`} of the local `albums`
    {id: album} that are there: the one with the same MusicBrainz album
    id, else one of the same normalised album artist and name that is not
    another album of that name, first one with a year in common."""
    def name(album):
        return _name(album.get("artist")), _name(album.get("name"))
    by_mbid, by_name = {}, {}
    for album in others:
        if album.get("musicBrainzId"):
            by_mbid.setdefault(album["musicBrainzId"], album)
        by_name.setdefault(name(album), []).append(album)
    found = {}
    for album_id, album in albums.items():
        other = by_mbid.get(album.get("musicBrainzId")) or min(
            (o for o in by_name.get(name(album), ()) if not _namesakes(album, o)),
            key=lambda o: _years(album).isdisjoint(_years(o)), default=None)
        if other is not None:
            found[album_id] = other["id"]
    return found


def same_artists(artists, others):
    """{id: id of the artist of the same name in `others`} of the local
    `artists` {id: artist} that are there."""
    names = {_name(a.get("name")): a["id"] for a in others}
    return {i: names[_name(a.get("name"))]
            for i, a in artists.items() if _name(a.get("name")) in names}


def with_files(album, files):
    """An album page with the local songs `files` it lacks, in track
    order."""
    if not files:
        return album
    songs = sorted(list(album.get("song") or []) + [{**s, MERGED: True} for s in files],
                   key=lambda s: (s.get("discNumber") or 1, s.get("track") or 0))
    return {**album, "song": songs,
            "songCount": (album.get("songCount") or 0) + len(files),
            "duration": (album.get("duration") or 0) + sum(
                s.get("duration") or 0 for s in files)}


def without_files(album):
    """An album page without the local songs in it: a page saved with the
    download may have them (#226)."""
    songs = list(album.get("song") or [])
    files = [s for s in songs if is_local(s["id"])]
    if not files:
        return album
    return {**album, "song": [s for s in songs if not is_local(s["id"])],
            "songCount": max(0, (album.get("songCount") or 0) - len(files)),
            "duration": max(0, (album.get("duration") or 0) - sum(
                s.get("duration") or 0 for s in files))}


def _insert(server, added, sort):
    """`server` in its own order with `added` put before the first item
    that sorts after it."""
    added = sorted(added, key=sort)
    out = []
    for item in server:
        while added and sort(added[0]) < sort(item):
            out.append(added.pop(0))
        out.append(item)
    return out + added


class Overlay:
    """The local library (`songs`, `albums`, `artists` of
    nauta.local_library.build) laid over the server's albums and artists
    (all of them); `articles` are the words the server leaves out when it
    sorts names (`ignoredArticles`), `navidrome` whether it is one.
    `aliases` {server song id: local song id} is filled as songs of the
    server pass through."""

    def __init__(self, songs, albums, artists, server_albums, server_artists,
                 articles="", navidrome=True, aliases=None):
        self.aliases = {} if aliases is None else aliases
        # Local artist id -> the server's artist of the same name.
        self.artist_ids = same_artists(artists, server_artists)
        self._order = Order(server_artists, articles, self.artist_ids, navidrome)
        # The album orders local albums are sorted into; "newest" adds
        # them at the end. The server's play counts, likes and random
        # order have none.
        self._sorts = {"alphabeticalByName": self._order.by_name,
                       "alphabeticalByArtist": self._order.by_artist}
        # Local album id -> the server's album; the others are local only
        # (only_albums, their artists only_artists and songs only_songs).
        self.album_ids = same_albums(albums, server_albums)
        self.only_albums = {i: {**a, MERGED: True} for i, a in albums.items()
                            if i not in self.album_ids}
        self.only_artists = {}
        for album in self.only_albums.values():
            if album.get("artistId") in self.artist_ids:
                continue
            artist = artists.get(album.get("artistId"))
            if artist is not None:
                entry = self.only_artists.setdefault(artist["id"], {
                    **artist, "albumCount": 0, MERGED: True})
                entry["albumCount"] += 1
        self.only_songs = {i: {**s, MERGED: True} for i, s in songs.items()
                           if s.get("albumId") in self.only_albums}
        # Songs of albums the server has: one of them may be a file.
        self._extra = [s for s in songs.values() if s.get("albumId") in self.album_ids]
        self._matcher = Matcher(self._extra)
        # {(kind, offset): sort key of the last album before offset}
        self.ends = {}

    def server_id(self, item_id):
        """The server's id of a local album or artist, None if only
        here."""
        return self.album_ids.get(item_id) or self.artist_ids.get(item_id)

    def server_album(self, song):
        """The server's album id of a local song, None if only here."""
        return self.album_ids.get(song.get("albumId"))

    def alias(self, songs):
        """Note the server's `songs` that are also a file; the list as
        it was."""
        for song in songs or ():
            local = self._matcher.find(song)
            if local is not None:
                self.aliases[song["id"]] = local["id"]
        return songs

    # --- the answers of nauta.api.Subsonic ----------------------------------

    def albums(self, page, kind="newest", size=60, offset=0):
        """A page of getAlbumList2 with the local-only albums that sort
        into it; with "newest", all of them after the last page."""
        last = len(page) < size or offset + len(page) >= MAX_ALBUMS
        if kind == "newest":
            return page + (sorted(self.only_albums.values(),
                                  key=self._order.by_name) if last else [])
        sort = self._sorts.get(kind)
        if sort is None:
            return page
        after = self.ends.get((kind, offset)) if offset else None
        if offset and after is None and page:
            # The page before was not seen: from this page's first album.
            low, inclusive = sort(page[0]), True
        else:
            low, inclusive = after, False
        high = None if last or not page else sort(page[-1])
        # The server may sort otherwise (natural sorting, or another
        # server): the ends only grow, so no album shows twice.
        if high is not None and low is not None and high < low:
            high = low
        if page:
            self.ends[(kind, offset + len(page))] = \
                sort(page[-1]) if high is None else high

        def wanted(album):
            key = sort(album)
            if low is not None and (key < low or (key == low and not inclusive)):
                return False
            return high is None or key <= high
        return _insert(page, [a for a in self.only_albums.values() if wanted(a)], sort)

    def artists(self, server):
        return _insert(server, list(self.only_artists.values()),
                       self._order.artist)

    def artist(self, server, artist_id=None):
        """The artist page with the local-only albums of the same
        artist."""
        artist_id = server.get("id", artist_id)
        added = [a for a in self.only_albums.values()
                 if self.artist_ids.get(a.get("artistId")) == artist_id]
        if not added:
            return server
        return {**server, "album": list(server.get("album") or []) + added,
                "albumCount": (server.get("albumCount") or 0) + len(added)}

    def album(self, server, album_id=None):
        """The album page: the server's songs that are a file play from
        it; the album's files the server does not have are added."""
        album_id = server.get("id", album_id)
        songs = list(server.get("song") or [])
        self.alias(songs)
        # Only this album's songs count: a file that is a song of another
        # server album (a compilation) is still missing here.
        matched = {self.aliases[s["id"]] for s in songs if s["id"] in self.aliases}
        return with_files(server, [
            s for s in self._extra
            if self.album_ids.get(s.get("albumId")) == album_id
            and s["id"] not in matched])

    def search(self, server, query, count=20):
        """search3 with the local-only artists, albums and songs that
        hold every word of `query`."""
        self.alias(server.get("song"))
        words = query.casefold().split()
        found = {
            "artist": [a for a in self.only_artists.values() if matches(words, a.get("name"))],
            "album": [a for a in self.only_albums.values()
                      if matches(words, a.get("name"), a.get("artist"))],
            "song": [s for s in self.only_songs.values()
                     if matches(words, s.get("title"), s.get("artist"), s.get("album"))]}
        # The local ones get at most half of each list, so they show also
        # when the server's list is full.
        out = {}
        for kind, limit in (("artist", count), ("album", count), ("song", count * 2)):
            local = found[kind][:limit // 2]
            out[kind] = list(server.get(kind) or [])[:limit - len(local)] + local
        return out

    def starred(self, server):
        self.alias(server.get("song"))
        return server

    def playlist(self, server, playlist_id=None):
        self.alias(server.get("entry"))
        return server
