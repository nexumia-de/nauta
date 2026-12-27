"""The songs of the scan as the pages know songs (docs/local-music.md):
Subsonic-style dicts with ids of their own, grouped into albums and
artists, and the match of a file with a song the server or the downloads
have. Pure functions. No GTK."""
import hashlib
import re
import unicodedata
from pathlib import Path

from nauta.local_scan import album_key

SONG, ALBUM, ARTIST, COVER = "local:", "local-al:", "local-ar:", "local-cv:"
UNKNOWN = "Unknown"
# Seconds two durations may differ and still be the same recording.
DURATION_SLACK = 2
# What Navidrome calls a missing tag, normalised (consts/consts.go,
# UnknownAlbum and UnknownArtist): the same as our UNKNOWN.
SERVER_UNKNOWN = ("unknownalbum", "unknownartist")


def is_local(item_id):
    return str(item_id or "").startswith((SONG, ALBUM, ARTIST, COVER))


def _hash(text):
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def song_id(path):
    """The id of the local song in the file `path`."""
    return SONG + _hash(path)


def build(index):
    """(songs, albums, artists, covers): `songs` {id: song}, `albums`
    {id: album}, `artists` {id: artist}, `covers` {cover id: file path}
    for the files of the scan `index` that are audio."""
    songs, albums, artists, covers = {}, {}, {}, {}
    first_years = {}
    for path, entry in index.items():
        tags = entry.get("tags")
        if tags is None:
            continue
        stem = Path(path).stem
        album_artist = tags.get("album_artist") or tags.get("artist") or UNKNOWN
        key = album_key(tags)
        album_id, artist_id = ALBUM + _hash(key), ARTIST + _hash(album_artist.casefold())
        cover = COVER + _hash(key) if entry.get("cover") else None
        if cover:
            covers.setdefault(cover, entry["cover"])
        song = {"id": song_id(path), "title": tags.get("title") or stem,
                "album": tags.get("album") or UNKNOWN,
                "artist": tags.get("artist") or album_artist,
                "albumId": album_id, "artistId": artist_id,
                "track": tags.get("track") or 0,
                "discNumber": tags.get("disc") or 1,
                "duration": tags.get("duration") or 0,
                "suffix": Path(path).suffix.lstrip(".").lower(),
                "size": entry.get("size") or 0, "path": path,
                "type": "music", "local": True}
        for field, name in (("year", "year"), ("genre", "genre"),
                            ("musicBrainzId", "recording_id")):
            if tags.get(name):
                song[field] = tags[name]
        if cover:
            song["coverArt"] = cover
        songs[song["id"]] = song
        album = albums.setdefault(album_id, {
            "id": album_id, "name": song["album"], "artist": album_artist,
            "artistId": artist_id, "songCount": 0, "duration": 0,
            "local": True})
        if tags.get("album_id"):
            album["musicBrainzId"] = tags["album_id"]
        if tags.get("original_year"):
            first_years.setdefault(album_id, set()).add(tags["original_year"])
        album["songCount"] += 1
        album["duration"] += song["duration"]
        if song.get("year") and not album.get("year"):
            album["year"] = song["year"]
        if cover:
            album["coverArt"] = cover
        artist = artists.setdefault(artist_id, {
            "id": artist_id, "name": album_artist, "albumCount": 0,
            "albums": set(), "local": True})
        artist["albums"].add(album_id)
        artist["albumCount"] = len(artist["albums"])
    for album_id, years in first_years.items():
        # As the server says it (OpenSubsonic's AlbumID3): only when its
        # songs agree. On a compilation each may have the year of its own.
        if len(years) == 1:
            albums[album_id]["originalReleaseDate"] = {"year": years.pop()}
    for artist in artists.values():
        del artist["albums"]
    return songs, albums, artists, covers


# --- matching ---------------------------------------------------------------

def norm(text):
    """Letters and digits only, lower case, without accents."""
    text = unicodedata.normalize("NFKD", str(text or "")).casefold()
    text = re.sub(r"[\W_]+", "", "".join(
        c for c in text if not unicodedata.combining(c)))
    return norm(UNKNOWN) if text in SERVER_UNKNOWN else text


def matches(words, *fields):
    """Whether the fields together hold every one of `words` (lower
    case): the search of the phone's library."""
    haystack = " ".join(f or "" for f in fields).casefold()
    return all(w in haystack for w in words)


def tag_key(song):
    """What the tags say, normalised: artist, album, title, track."""
    return (norm(song.get("artist")), norm(song.get("album")),
            norm(song.get("title")), int(song.get("track") or 0))


class Matcher:
    """Finds the song of `others` (the server's or the downloads') a
    local song is: the same MusicBrainz recording id, else the same
    normalised artist, album, title and track number with a duration
    within DURATION_SLACK seconds."""

    def __init__(self, others):
        self.by_mbid, self.by_key = {}, {}
        for song in others:
            if song.get("musicBrainzId"):
                self.by_mbid.setdefault(song["musicBrainzId"], song)
            self.by_key.setdefault(tag_key(song), []).append(song)

    def find(self, local):
        if local.get("musicBrainzId") in self.by_mbid:
            return self.by_mbid[local["musicBrainzId"]]
        for other in self.by_key.get(tag_key(local), ()):
            # A file whose length is not known (mp3 without a header)
            # matches on its tags alone.
            if not other.get("duration") or not local.get("duration") or abs(
                    other["duration"] - local["duration"]) <= DURATION_SLACK:
                return other
        return None
