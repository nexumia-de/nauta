"""Which songs and releases of an artist's discography the library has
(docs/discography.md). No GTK.

A song of a release is in the library when a library song has the same
MusicBrainz recording id (taggers such as Picard, beets and Lidarr write
it, the music server reports it as the song's `musicBrainzId`), else the
same title by that artist for songs without a recording id: files
without MusicBrainz tags are common, and a title that only differs by
"(feat. …)" or punctuation is the same song.
So a single whose song is on an album of the library plays that album's
file; nothing is stored twice."""
import re

from nauta.local_merge import first_year
from nauta.musicbrainz import ALBUM, EP, SINGLE, norm

# Words in brackets that name an edition of the same album or song, not
# another one: "Album (Deluxe Edition)", "Song (Remastered 2026)".
EDITION = re.compile(
    r"\s*[(\[][^)\]]*\b(deluxe|edition|remaster(ed)?|expanded|bonus|"
    r"anniversary|explicit|feat\.?|ft\.?|with)\b[^)\]]*[)\]]", re.I)


def year_of(album):
    """The year a library album came out, the original's where known."""
    return first_year(album) or album.get("year")


def title_key(title):
    """`title` without edition and featuring brackets, for comparing."""
    return norm(EDITION.sub("", title or "")) or norm(title)


class Library:
    """The library albums of an artist, each with its songs (getAlbum)."""

    def __init__(self, albums):
        self.albums = [a for a in albums or [] if a]
        self._by_recording, self._by_title = {}, {}
        for album in self.albums:
            for song in album.get("song") or []:
                if song.get("musicBrainzId"):
                    self._by_recording.setdefault(song["musicBrainzId"], song)
                else:
                    # A song with a recording id is found by it only: a
                    # different id is a different recording ("Night Version").
                    self._by_title.setdefault(title_key(song.get("title")), song)
        # Titles of the songs found by recording id, for has(): a single
        # is named after its song.
        self._recording_titles = {title_key(s.get("title"))
                                  for s in self._by_recording.values()}
        self._albums = {}
        for album in self.albums:
            self._albums.setdefault(title_key(album.get("name")), []).append(album)
        # Titles of the artist's album releases, and the years of the
        # releases that can be library albums, per title (know()).
        self._album_releases, self._release_years = set(), {}

    def know(self, releases):
        """The artist's releases are known: a single or EP named like one
        of its albums (a title-track single) is not that library album,
        and a library album of one release's year is no other release."""
        self._album_releases = {title_key(r.get("title")) for r in releases
                                if r.get("type") == ALBUM}
        self._release_years = {}
        for release in releases:
            if release.get("year") and not self._is_other_kind(release):
                self._release_years.setdefault(
                    title_key(release.get("title")), set()).add(release.get("year"))

    def _is_other_kind(self, release):
        """A single or EP named like an album release is not the album:
        it has other songs (B-sides) and opens a release page."""
        return (release.get("type") != ALBUM
                and title_key(release.get("title")) in self._album_releases)

    def song(self, track):
        """The library song of a release's track, or None."""
        return (self._by_recording.get(track.get("recording") or "")
                or self._by_title.get(title_key(track.get("title"))))

    def album(self, release):
        """The library album that is this release (same title), or None;
        of several of that title the one of the release's year, then the
        one of its exact name (an edition may have the original's year),
        else the first (#230). An album of another release's year is that
        release, not this one (#232)."""
        if self._is_other_kind(release):
            return None
        key = title_key(release.get("title"))
        year, name = release.get("year"), norm(release.get("title"))
        albums = self._albums.get(key, [])
        if year:
            others = self._release_years.get(key, set()) - {year}
            albums = [a for a in albums if year_of(a) not in others]
        return min(albums, default=None, key=lambda a: (
            not year or year_of(a) != year, norm(a.get("name")) != name))

    def has(self, release):
        """Whether the release looks owned without listing its songs: an
        album of the same title, or a single whose title song is there."""
        if self.album(release) is not None:
            return True
        if release.get("type") != SINGLE:
            return False
        key = title_key(release.get("title"))
        return key in self._by_title or key in self._recording_titles

    def others(self, releases):
        """Library albums that are none of `releases` (own compilations,
        "Einzeltitel" folders, albums MusicBrainz doesn't know, a second
        album or edition of a release's title)."""
        shown = {id(self.album(r)) for r in releases}
        return [a for a in self.albums if id(a) not in shown]


def songs_of(tracks, library):
    """[(track, library song or None)] for a release's tracks."""
    return [(track, library.song(track)) for track in tracks]


def kinds(releases):
    """{ALBUM: [...], "singles": [...]} for the two tabs of the artist
    page: albums, and singles together with EPs (as streaming apps do)."""
    return {ALBUM: [r for r in releases if r["type"] == ALBUM],
            SINGLE: [r for r in releases if r["type"] in (SINGLE, EP)]}
