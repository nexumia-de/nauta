"""Local songs in the server's answers (docs/local-music.md):
nauta.local_merge's Overlay and nauta.local_online's cache. No GTK."""
from types import SimpleNamespace

from nauta import local_library, local_merge, local_online, offline_sync
from nauta.local_merge import MERGED, Overlay

SERVER_ALBUMS = [
    {"id": "al-a", "name": "Alpha", "artist": "Ann", "artistId": "ar-ann"},
    {"id": "al-c", "name": "Coast", "artist": "Ann", "artistId": "ar-ann",
     "musicBrainzId": "mb-coast"},
    {"id": "al-e", "name": "Echo", "artist": "Bo", "artistId": "ar-bo"},
]
SERVER_ARTISTS = [{"id": "ar-ann", "name": "Ann"}, {"id": "ar-bo", "name": "Bo"}]
COAST = [
    {"id": "tr-1", "title": "One", "artist": "Ann", "album": "Coast", "track": 1,
     "duration": 100, "albumId": "al-c", "musicBrainzId": "rec-1"},
    {"id": "tr-2", "title": "Two", "artist": "Ann", "album": "Coast", "track": 2,
     "duration": 200, "albumId": "al-c"},
]


def entry(title, album, artist="Ann", track=1, duration=100, **tags):
    return {"size": 1, "mtime": 1, "cover": None, "tags": {
        "title": title, "album": album, "artist": artist, "track": track,
        "duration": duration, **tags}}


def library():
    """Coast (also on the server, by its MusicBrainz id: one song the
    server has, one it doesn't), Delta by Ann and Zulu by Zed (local
    only)."""
    index = {
        "/m/coast/1.flac": entry("One!", "Coast", recording_id="rec-1",
                                 album_id="mb-coast"),
        "/m/coast/2.flac": entry("Two", "Coast (Deluxe)", track=2, duration=201,
                                 album_id="mb-coast"),
        "/m/coast/9.flac": entry("Bonus", "Coast", track=9, album_id="mb-coast"),
        "/m/delta/1.flac": entry("Dune", "Delta"),
        "/m/zed/1.flac": entry("Zero", "Zulu", artist="Zed"),
    }
    return local_library.build(index)


def overlay(aliases=None):
    songs, albums, artists, _covers = library()
    return Overlay(songs, albums, artists, SERVER_ALBUMS, SERVER_ARTISTS, aliases)


def names(items):
    return [i.get("name") or i.get("title") for i in items]


def test_albums_and_artists_the_server_has_are_not_added():
    o = overlay()
    assert sorted(a["name"] for a in o.only_albums.values()) == ["Delta", "Zulu"]
    assert all(a[MERGED] for a in o.only_albums.values())
    # Ann is on the server, Zed is not.
    assert names(o.only_artists.values()) == ["Zed"]
    assert list(o.only_artists.values())[0]["albumCount"] == 1
    assert sorted(names(o.only_songs.values())) == ["Dune", "Zero"]


def test_an_album_matches_by_artist_and_name_without_ids():
    songs, albums, artists, _ = library()
    server = [{"id": "al-x", "name": "DELTA", "artist": "ann"}]
    o = Overlay(songs, albums, artists, server, SERVER_ARTISTS)
    assert "Delta" not in names(o.only_albums.values())


def test_local_albums_sort_into_the_pages_by_name():
    o = overlay()
    first = o.albums(SERVER_ALBUMS[:2], "alphabeticalByName", 2, 0)
    assert names(first) == ["Alpha", "Coast"]
    # Delta after Coast (the end of the page before), Zulu on the last page.
    last = o.albums(SERVER_ALBUMS[2:], "alphabeticalByName", 2, 2)
    assert names(last) == ["Delta", "Echo", "Zulu"]


def test_a_page_seen_alone_starts_at_its_first_album():
    o = overlay()
    page = o.albums(SERVER_ALBUMS[2:], "alphabeticalByName", 2, 2)
    assert names(page) == ["Echo", "Zulu"]


def test_local_albums_sort_by_artist_and_come_last_when_newest():
    o = overlay()
    by_artist = o.albums(SERVER_ALBUMS, "alphabeticalByArtist", 10, 0)
    assert names(by_artist) == ["Alpha", "Coast", "Delta", "Echo", "Zulu"]
    newest = o.albums(list(reversed(SERVER_ALBUMS)), "newest", 3, 0)
    assert names(newest) == ["Echo", "Coast", "Alpha"]
    newest = o.albums([], "newest", 3, 3)
    assert names(newest) == ["Delta", "Zulu"]
    # Plays, likes and random order: none known for files.
    for kind in ("recent", "frequent", "starred", "random"):
        assert o.albums([], kind, 3, 0) == []


def test_artists_and_an_artists_page_get_the_local_albums():
    o = overlay()
    assert names(o.artists(SERVER_ARTISTS)) == ["Ann", "Bo", "Zed"]
    page = o.artist({"id": "ar-ann", "name": "Ann", "albumCount": 2,
                     "album": SERVER_ALBUMS[:2]})
    assert names(page["album"]) == ["Alpha", "Coast", "Delta"]
    assert page["albumCount"] == 3
    bo = {"id": "ar-bo", "album": SERVER_ALBUMS[2:]}
    assert o.artist(bo) is bo


def test_an_album_page_plays_its_files_and_adds_what_the_server_lacks():
    aliases = {}
    o = overlay(aliases)
    page = o.album({"id": "al-c", "name": "Coast", "song": COAST,
                    "songCount": 2, "duration": 300})
    # One by its recording id, Two by its tags (album "(Deluxe)" differs:
    # no match, so it is added as well as the server's Two).
    assert set(aliases) == {"tr-1"}
    assert aliases["tr-1"].startswith(local_library.SONG)
    assert names(page["song"]) == ["One", "Two", "Two", "Bonus"]
    added = [s for s in page["song"] if s.get(MERGED)]
    assert names(added) == ["Two", "Bonus"]
    assert page["songCount"] == 4 and page["duration"] == 300 + 201 + 100
    # An album without files is the server's.
    echo = {"id": "al-e", "song": []}
    assert o.album(echo) is echo


def test_search_adds_local_only_items_after_the_servers():
    o = overlay()
    found = o.search({"artist": [], "album": [], "song": COAST}, "ze")
    assert names(found["artist"]) == ["Zed"]
    assert names(found["album"]) == ["Zulu"]
    assert names(found["song"]) == ["One", "Two", "Zero"]
    assert "tr-1" in o.aliases
    # A full list of the server leaves half of it for the local ones.
    full = {"artist": [], "album": [], "song": COAST}
    assert names(o.search(full, "ze", count=1)["song"]) == ["One", "Zero"]


def test_liked_songs_and_playlists_note_their_files():
    o = overlay()
    o.starred({"song": [COAST[0]]})
    assert "tr-1" in o.aliases
    o = overlay()
    o.playlist({"entry": [COAST[0]]})
    assert "tr-1" in o.aliases


# --- nauta.local_online ----------------------------------------------------------

class Api:
    def __init__(self):
        self.calls = []

    def albums(self, kind="newest", size=60, offset=0):
        self.calls.append(("albums", kind, size, offset))
        return SERVER_ALBUMS[offset:offset + size]

    def artists(self):
        self.calls.append(("artists",))
        return SERVER_ARTISTS

    def album(self, album_id):
        return {"id": album_id, "song": COAST}


def local_music():
    songs, albums, artists, _ = library()
    return SimpleNamespace(songs=songs, albums=albums, artists=artists, aliases={},
                           has_songs=lambda: bool(songs))


def test_the_servers_lists_are_read_once_and_kept(monkeypatch):
    monkeypatch.setattr(local_online, "PAGE", 2)
    api, now = Api(), [0]
    local = local_music()
    online = local_online.Online(local, clock=lambda: now[0])
    page = online.answer(api, "album", "al-c")
    assert names(page["song"]) == ["One", "Two", "Two", "Bonus"]
    assert local.aliases and "tr-1" in local.aliases
    assert ("albums", "alphabeticalByName", 2, 0) in api.calls
    assert ("albums", "alphabeticalByName", 2, 2) in api.calls
    calls = len(api.calls)
    online.answer(api, "albums", "alphabeticalByName", 60, 0)
    assert len(api.calls) == calls + 1
    now[0] = local_online.KEEP + 1
    online.answer(api, "artists")
    assert len(api.calls) > calls + 2


def test_without_files_or_when_the_lists_fail_the_server_answers_alone():
    api = Api()
    empty = local_music()
    empty.has_songs = lambda: False
    assert local_online.Online(empty).answer(api, "album", "al-c")["song"] == COAST
    assert api.calls == []

    def broken(api):
        raise OSError("gone")
    online = local_online.Online(local_music(), fetch=broken)
    assert online.answer(api, "album", "al-c")["song"] == COAST


def test_a_server_sorting_otherwise_shows_no_album_twice():
    # Navidrome sorts album artists without "The": The Band before Cy.
    songs, albums, artists, _ = local_library.build(
        {"/m/dee/1.flac": entry("Dawn", "Dusk", artist="Dee")})
    o = Overlay(songs, albums, artists, [], [])
    pages = [[{"id": "1", "name": "Alpha", "artist": "Ann"}],
             [{"id": "2", "name": "Bx", "artist": "The Band"}],
             [{"id": "3", "name": "Cz", "artist": "Cy"}], []]
    shown = []
    for offset, page in enumerate(pages):
        shown += o.albums(page, "alphabeticalByArtist", 1, offset)
    assert names(shown).count("Dusk") == 1


def test_a_failing_merge_leaves_the_servers_answer():
    online = local_online.Online(local_music())
    def album(server, album_id):
        raise KeyError("id")
    online.overlay = lambda api: SimpleNamespace(album=album)
    assert online.answer(Api(), "album", "al-c")["song"] == COAST


def test_a_page_after_the_lists_were_fetched_again_keeps_its_albums():
    api, now = Api(), [0]
    online = local_online.Online(local_music(), clock=lambda: now[0])
    first = online.answer(api, "albums", "alphabeticalByName", 2, 0)
    assert names(first) == ["Alpha", "Coast"]
    now[0] = local_online.KEEP + 1
    # Delta sorts between this page and the one before.
    last = online.answer(api, "albums", "alphabeticalByName", 2, 2)
    assert names(last) == ["Delta", "Echo", "Zulu"]


def test_downloading_a_server_album_leaves_its_files_out():
    o = overlay()
    page = o.album({"id": "al-c", "name": "Coast", "song": COAST})
    fresh = offline_sync.album(page)
    assert [s["id"] for s in fresh.songs] == ["tr-1", "tr-2"]
    assert len(fresh.snapshot["song"]) == 4


def test_the_last_page_the_albums_view_reads_gets_the_local_albums(monkeypatch):
    monkeypatch.setattr(local_merge, "MAX_ALBUMS", 2)
    o = overlay()
    assert names(o.albums(SERVER_ALBUMS[:2], "newest", 2, 0)) == [
        "Alpha", "Coast", "Delta", "Zulu"]
    assert names(o.albums(SERVER_ALBUMS[:2], "alphabeticalByName", 2, 0)) == [
        "Alpha", "Coast", "Delta", "Zulu"]


def test_a_library_half_replaced_by_a_scan_is_merged_again():
    api, local = Api(), local_music()
    online = local_online.Online(local)
    first = online.overlay(api)
    # The scan has replaced the songs but not yet the artists.
    local.songs = dict(local.songs)
    assert online.overlay(api) is first
    local.albums, local.artists = dict(local.albums), dict(local.artists)
    assert online.overlay(api) is not first


def test_a_server_answering_fewer_albums_a_call_is_read_to_the_end(monkeypatch):
    # PAGE asked, but the server answers 2 a call: all 3 albums are read.
    monkeypatch.setattr(local_online, "PAGE", 5)
    api = Api()
    real = api.albums
    api.albums = lambda kind, size, offset: real(kind, min(size, 2), offset)
    albums, _artists = local_online.catalogue(api)
    assert names(albums) == ["Alpha", "Coast", "Echo"]
    assert [c[3] for c in api.calls if c[0] == "albums"] == [0, 2, 3]


def test_a_file_on_a_compilation_is_still_added_to_its_album():
    songs, albums, artists, _ = local_library.build({
        "/m/coast/1.flac": entry("One", "Coast", album_id="mb-coast"),
        "/m/coast/9.flac": entry("Bonus", "Coast", track=9, album_id="mb-coast",
                                 recording_id="rec-9")})
    best = {"id": "tr-b", "title": "Bonus", "artist": "Ann", "album": "Best Of",
            "track": 4, "duration": 100, "albumId": "al-best", "musicBrainzId": "rec-9"}
    o = Overlay(songs, albums, artists, SERVER_ALBUMS, SERVER_ARTISTS)
    o.playlist({"entry": [best]})
    assert "tr-b" in o.aliases
    page = o.album({"id": "al-c", "name": "Coast", "song": COAST[:1]})
    assert names(page["song"]) == ["One", "Bonus"]
