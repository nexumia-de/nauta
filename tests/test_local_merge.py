"""Local songs in the server's answers (docs/local-music.md):
nauta.local_merge's Overlay and nauta.local_online's cache. No GTK."""
import threading
from types import SimpleNamespace

from nauta import local_library, local_merge, local_online, offline_sync
from nauta.local_merge import MERGED, Overlay, same_albums, same_artists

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
    return Overlay(songs, albums, artists, SERVER_ALBUMS, SERVER_ARTISTS,
                   aliases=aliases)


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


def test_names_of_symbols_only_are_not_all_the_same():
    albums = {"local-al:1": {"id": "local-al:1", "name": "×", "artist": "Ann"},
              "local-al:2": {"id": "local-al:2", "name": "÷", "artist": "ann"}}
    assert same_albums(albums, [{"id": "al-1", "name": "÷", "artist": "Ann"}]) == {
        "local-al:2": "al-1"}
    artists = {"local-ar:1": {"name": "!!!"}, "local-ar:2": {"name": "+/-"}}
    assert same_artists(artists, [{"id": "ar-1", "name": "!!!"}]) == {
        "local-ar:1": "ar-1"}


def self_titled(album_id, mbid, year=None, original=None, **more):
    """An album "Ann" by Ann; `original` is the year it first came out."""
    album = {"id": album_id, "name": "Ann", "artist": "Ann", **more}
    if mbid:
        album["musicBrainzId"] = mbid
    if year:
        album["year"] = year
    if original:
        album["originalReleaseDate"] = {"year": original}
    return album


def joined(local, *others):
    return same_albums({local["id"]: local}, others).get(local["id"])


def test_two_albums_of_one_name_are_told_apart_by_id_and_year():
    """#228: the self-titled albums of 1994 and 2001."""
    first = self_titled("al-1", "mb-1994", 1994)
    second = self_titled("al-2", "mb-2001", 2001)
    file = self_titled("local-al:1", "mb-2001", 2001)
    assert joined(file, first) is None
    assert joined(file, first, second) == "al-2"
    # The second one without an id: the first does not hide it.
    assert joined(file, first, self_titled("al-3", None)) == "al-3"
    # Remastered in the year of the other: the first years decide.
    assert joined(self_titled("local-al:2", "mb-r", 2001, 1994),
                  self_titled("al-2", "mb-2001", 2001, 2001)) is None


def test_another_edition_of_an_album_still_joins_by_name():
    server = self_titled("al-1", "mb-1", 1994, 1994)
    # A reissue says when the album first came out.
    assert joined(self_titled("local-al:1", "mb-2", 2011, 1994), server) == "al-1"
    # The server has the reissue: its `year` is the first one.
    reissue = {**server, "releaseDate": {"year": 2011, "month": 3}}
    assert joined(self_titled("local-al:1", "mb-2", 2011), reissue) == "al-1"
    assert joined(self_titled("local-al:1", "mb-2", 1994), server) == "al-1"
    # Nothing but the ids differs, or one has none: the name decides.
    assert joined(self_titled("local-al:1", "mb-2"), server) == "al-1"
    assert joined(self_titled("local-al:1", None, 2001), server) == "al-1"
    # An unknown date is an empty one.
    empty = self_titled("al-1", "mb-1", originalReleaseDate={}, releaseDate=None)
    assert joined(self_titled("local-al:1", "mb-2", 2011, 1994), empty) == "al-1"


def test_the_album_of_the_same_year_is_taken_first():
    """One without an id is never told apart for sure: it does not win
    over the one whose year fits."""
    unsure = self_titled("al-2", None, 2001)
    assert joined(self_titled("local-al:1", "mb-r", 2011, 1994), unsure,
                  self_titled("al-1", "mb-1994", 1994, 1994)) == "al-1"
    assert joined(self_titled("local-al:1", None, 1994), unsure,
                  self_titled("al-1", None, 1994)) == "al-1"


def test_songs_with_different_original_years_say_none_for_the_album():
    def album(*years):
        _, albums, _, _ = local_library.build({
            f"/m/{i}.flac": entry(f"S{i}", "Ann", album_id="mb-1", original_year=y)
            for i, y in enumerate(years)})
        return next(iter(albums.values())).get("originalReleaseDate")
    assert album(1994, 1994, 0) == {"year": 1994}
    assert album(1971, 1994) is None
    assert album(0) is None


def test_an_album_only_named_like_the_servers_is_added_to_the_pages():
    songs, albums, artists, _ = local_library.build({
        "/m/ann/1.flac": entry("Later", "Ann", album_id="mb-2001", year=2001)})
    server = self_titled("al-1", "mb-1994", 1994, artistId="ar-ann")
    o = Overlay(songs, albums, artists, [server], SERVER_ARTISTS)
    page = o.albums([server], "alphabeticalByName", 10, 0)
    assert [a.get("year") for a in page] == [1994, 2001]
    assert o.album({**server, "song": [], "songCount": 0})["song"] == []
    page = o.artist({"id": "ar-ann", "name": "Ann", "album": [server]})
    assert [a.get("year") for a in page["album"]] == [1994, 2001]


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

    def artist_index(self):
        return self.artists(), "The", True

    def album(self, album_id):
        return {"id": album_id, "song": COAST}


def local_music():
    songs, albums, artists, _ = library()
    return SimpleNamespace(songs=songs, albums=albums, artists=artists, aliases={},
                           has_songs=lambda: bool(songs))


def online_of(local, **kwargs):
    """Online that reads the lists at once, not in a thread."""
    return local_online.Online(local, start=lambda work: work(), **kwargs)


class Later:
    """A start() that keeps the reading until run()."""

    def __init__(self):
        self.work = []

    def __call__(self, work):
        self.work.append(work)

    def run(self):
        self.work.pop(0)()


def test_the_servers_lists_are_read_once_and_kept(monkeypatch):
    monkeypatch.setattr(local_online, "PAGE", 2)
    api, now = Api(), [0]
    local = local_music()
    online = online_of(local, clock=lambda: now[0])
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
    assert online_of(empty).answer(api, "album", "al-c")["song"] == COAST
    assert api.calls == []

    def broken(api, stopped):
        raise OSError("gone")
    online = online_of(local_music(), fetch=broken)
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
    online = online_of(local_music())
    def album(server, album_id):
        raise KeyError("id")
    online.overlay = lambda api: SimpleNamespace(album=album)
    assert online.answer(Api(), "album", "al-c")["song"] == COAST


def test_a_page_after_the_lists_were_fetched_again_keeps_its_albums():
    api, now = Api(), [0]
    online = online_of(local_music(), clock=lambda: now[0])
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
    online = online_of(local)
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
    albums, *_rest = local_online.catalogue(api)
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


# --- the lists come in the background (#134) ---------------------------------------

def test_no_page_waits_for_the_lists():
    api, later, ready = Api(), Later(), []
    online = local_online.Online(local_music(), ready=lambda: ready.append(1), start=later)
    assert online.answer(api, "albums", "alphabeticalByName", 60, 0) == SERVER_ALBUMS
    assert online.answer(api, "artists") == SERVER_ARTISTS
    assert online.latest is None
    # Started once, although two pages wanted them; nothing read so far.
    assert len(later.work) == 1 and len(api.calls) == 2
    later.run()
    assert ready == [1] and online.latest is not None
    assert "Delta" in names(online.answer(api, "albums", "alphabeticalByName", 60, 0))


def test_a_slow_server_holds_no_page_in_real_threads():
    gate, begun, ready = threading.Event(), threading.Event(), threading.Event()

    def fetch(api, stopped):
        begun.set()
        assert gate.wait(10)
        return SERVER_ALBUMS, SERVER_ARTISTS
    online = local_online.Online(local_music(), ready=ready.set, fetch=fetch)
    try:
        assert names(online.answer(Api(), "artists")) == ["Ann", "Bo"]
        assert begun.wait(10)
        assert online.answer(Api(), "album", "al-c")["song"] == COAST
    finally:
        gate.set()
    assert ready.wait(10)
    assert names(online.answer(Api(), "artists")) == ["Ann", "Bo", "Zed"]


def test_after_a_failure_the_lists_wait_a_minute():
    api, now, tries, ready = Api(), [0], [], []

    def fetch(api, stopped):
        tries.append(now[0])
        if len(tries) == 1:
            raise OSError("timed out")
        return SERVER_ALBUMS, SERVER_ARTISTS
    online = online_of(local_music(), fetch=fetch, clock=lambda: now[0],
                       ready=lambda: ready.append(1))
    for second in (0, 1, local_online.BACK_OFF - 1):
        now[0] = second
        assert online.answer(api, "artists") == SERVER_ARTISTS
    assert tries == [0] and not ready
    now[0] = local_online.BACK_OFF
    assert names(online.answer(api, "artists")) == ["Ann", "Bo", "Zed"]
    assert tries == [0, local_online.BACK_OFF] and ready == [1]


def test_old_lists_serve_until_the_new_ones_are_there():
    api, now, later, ready = Api(), [0], Later(), []
    online = local_online.Online(local_music(), clock=lambda: now[0], start=later,
                                 ready=lambda: ready.append(1))
    online.answer(api, "artists")
    later.run()
    now[0] = local_online.KEEP + 1
    assert names(online.answer(api, "artists")) == ["Ann", "Bo", "Zed"]
    assert len(later.work) == 1
    later.run()
    # The pages shown have their local songs already: nothing to tell.
    assert ready == [1]


def test_forget_reads_the_lists_again_and_tells():
    api, tries, ready = Api(), [], []

    def fetch(api, stopped):
        tries.append(1)
        return SERVER_ALBUMS, SERVER_ARTISTS
    online = online_of(local_music(), fetch=fetch, ready=lambda: ready.append(1))
    online.answer(api, "artists")
    online.answer(api, "artists")
    assert len(tries) == len(ready) == 1
    online.forget()
    assert names(online.answer(api, "artists")) == ["Ann", "Bo", "Zed"]
    assert len(tries) == len(ready) == 2


def test_forget_while_the_lists_are_read_or_wait_after_a_failure():
    tries, ready = [], []

    def fetch(api, stopped):
        tries.append(1)
        if len(tries) == 1:
            online.forget()     # these lists may be older than the Refresh
        if len(tries) == 3:
            raise OSError("gone")
        return SERVER_ALBUMS, SERVER_ARTISTS
    online = online_of(local_music(), fetch=fetch, ready=lambda: ready.append(1))
    online.answer(Api(), "artists")
    assert len(tries) == 2 and ready == [1]
    online.forget()
    online.answer(Api(), "artists")      # fails
    online.answer(Api(), "artists")      # waits
    assert len(tries) == 3
    online.forget()
    online.answer(Api(), "artists")
    assert len(tries) == 4 and ready == [1, 1]


def test_offline_mode_and_sign_out_stop_the_reading(monkeypatch):
    monkeypatch.setattr(local_online, "PAGE", 1)
    quiet, ready = [False], []
    api = Api()
    real = api.albums

    def albums(kind="newest", size=60, offset=0):
        quiet[0] = offset == 1
        return real(kind, size, offset)
    api.albums = albums
    online = online_of(local_music(), quiet=lambda: quiet[0], ready=lambda: ready.append(1))
    online.answer(api, "artists")
    # Offline Mode began during the second call: no third, and no list.
    assert [c for c in api.calls if c[0] == "albums"] == [
        ("albums", "alphabeticalByName", 1, 0), ("albums", "alphabeticalByName", 1, 1)]
    assert online.latest is None and not ready
    # Back online there is no minute to wait.
    quiet[0], api.albums = False, real
    online.answer(api, "artists")
    assert ready == [1]
    online.close()
    online.forget()
    calls = len(api.calls)
    online.answer(api, "artists")
    assert len(api.calls) == calls + 1 and ready == [1]


def test_a_scan_is_merged_without_asking_the_server():
    api, local = Api(), local_music()
    online = online_of(local)
    online.answer(api, "artists")
    calls = len(api.calls)
    local.songs, local.albums, local.artists = {}, {}, {}
    overlay = online.overlay()
    assert overlay is online.latest and not overlay.only_albums
    assert len(api.calls) == calls


def test_a_shown_list_merged_as_a_whole_equals_its_pages():
    for kind in ("alphabeticalByName", "alphabeticalByArtist", "newest", "random"):
        paged = overlay()
        pages = [a for n in range(0, 4, 2)
                 for a in paged.albums(SERVER_ALBUMS[n:n + 2], kind, 2, n)]
        assert overlay().albums(SERVER_ALBUMS, kind, len(SERVER_ALBUMS) + 1, 0) == pages
