"""Readable names for downloads in a folder the user chose
(docs/offline.md): `<Album Artist>/<Album>/<disc>-<track> <Title>.<ext>`,
built from what the server says about the song. Pure functions, no disk
(except `free_name`, which asks whether a name is taken), no GTK."""
from pathlib import PurePosixPath

from phosh_toolkit import download_storage

# A file below the folder lies this many directories deep
# (Artist/Album/file): the folders a removal may delete when they
# became empty.
DEPTH = 2
UNKNOWN_ARTIST = "Unknown Artist"
UNKNOWN_ALBUM = "Unknown Album"


def meta(song, discs=1):
    """The facts of a server song that make its name; kept in the
    offline index so a file can be named, moved and renamed without the
    server. `discs` is how many discs the song's album has, as far as
    the songs seen say."""
    artists = song.get("albumArtists") or []
    artist = song.get("displayAlbumArtist") \
        or (artists[0].get("name") if artists and isinstance(artists[0], dict)
            else "") \
        or song.get("artist") or ""
    found = {"artist": artist, "album": song.get("album") or "",
             "title": song.get("title") or "",
             "track": song.get("track") or 0,
             "disc": song.get("discNumber") or 0,
             "discs": max(discs, song.get("discNumber") or 1)}
    return {k: v for k, v in found.items() if v}


def relative_path(facts, ext):
    """The path of a song's file below the download folder, e.g.
    "Harbour Lights/Low Tide/03 Weather Report.flac"."""
    title = facts.get("title") or "Unknown"
    track, disc = facts.get("track") or 0, facts.get("disc") or 1
    if track:
        prefix = f"{disc}-{track:02d}" if (facts.get("discs") or 1) > 1 \
            else f"{track:02d}"
        title = f"{prefix} {title}"
    parts = (download_storage.safe_name(facts.get("artist") or UNKNOWN_ARTIST),
             download_storage.safe_name(facts.get("album") or UNKNOWN_ALBUM),
             download_storage.safe_name(title, ext))
    return str(PurePosixPath(*parts))


def free_name(rel, taken):
    """`rel`, or the same with " (2)", "(3)" … in the file name when
    `taken(path)` says the path is in use (by the index, or by a file
    of the user's)."""
    folder, name = str(PurePosixPath(rel).parent), PurePosixPath(rel).name
    free = download_storage.unique_name(
        name, lambda candidate: taken(str(PurePosixPath(folder, candidate))))
    return str(PurePosixPath(folder, free))
