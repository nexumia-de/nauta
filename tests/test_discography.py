"""MusicBrainz client against its stand-in, and which songs and releases
of a discography the library has (docs/discography.md). No display."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from phosh_toolkit.http import HttpError

from nauta import musicbrainz
from nauta.demo_musicbrainz import DemoMusicBrainz
from nauta.discography import Library, kinds, songs_of, title_key
from nauta.musicbrainz import ALBUM, EP, SINGLE, MusicBrainz, choose_release, parse_groups
from nauta.release import youtube_music_match

DEMO = Path(__file__).parent / "data" / "demo"


@pytest.fixture
def mb_server():
    server = DemoMusicBrainz(DEMO).start()
    yield server
    server.stop()


@pytest.fixture
def mb(mb_server):
    return MusicBrainz(base_url=mb_server.base_url, cover_url=mb_server.url, interval=0)


def library_albums():
    data = json.loads((DEMO / "library.json").read_text())
    albums = [a for a in data["albums"] if a["artist"] == "Harbour Lights"]
    return [dict(a, song=[s for s in data["songs"] if s["albumId"] == a["id"]])
            for a in albums]


def test_artist_releases_and_tracks(mb, mb_server):
    assert mb.artist_id("harbour lights") == "mb-harbour-lights"
    assert mb.artist_id("Nobody", known="given-id") == "given-id"
    assert mb.artist_id("Nobody At All") == ""
    releases = mb.releases("mb-harbour-lights")
    # The live album (secondary type) is left out; newest first.
    assert [r["title"] for r in releases] == [
        "Glass Harbour (Acoustic)", "Low Tide", "Beacon", "Saltwater Letters",
        "Salt and Static", "Lanterns", "Harbour Nights"]
    assert releases[1]["year"] == 2025
    tracks = mb.tracks("rg-beacon")
    assert [t["title"] for t in tracks] == ["Beacon", "Beacon (Night Version)"]
    assert tracks[0]["recording"] == "rec-lowtide-5"
    assert tracks[0]["duration"] == 233
    # Kept for the session: no second request.
    asked = len(mb_server.requests)
    mb.releases("mb-harbour-lights")
    mb.tracks("rg-beacon")
    assert len(mb_server.requests) == asked
    path, query = next(r for r in mb_server.requests if r[0] == "ws/2/release-group")
    assert query["type"] == "album|ep|single" and query["artist"] == "mb-harbour-lights"
    assert query["fmt"] == "json"


def test_missing_cover_is_an_error(mb):
    with pytest.raises(HttpError):
        mb.cover("rg-beacon")


def test_busy_answers_are_asked_again(mb, monkeypatch):
    calls = []

    def request(url, timeout):
        calls.append(url)
        if len(calls) < 3:
            raise HttpError("server", "busy", 503)
        return type("R", (), {"body": b'{"artists": []}'})()
    monkeypatch.setattr(mb, "_request", request)
    monkeypatch.setattr(musicbrainz.time, "sleep", lambda s: None)
    assert mb.artist_id("Someone") == ""
    assert len(calls) == 3


def test_groups_and_release_choice():
    groups = parse_groups({"release-groups": [
        {"id": "a", "title": "A", "primary-type": "Album", "secondary-types": [],
         "first-release-date": "2020-01-02"},
        {"id": "b", "title": "B", "primary-type": "Album",
         "secondary-types": ["Compilation"]},
        {"id": "c", "title": "C", "primary-type": "Broadcast", "secondary-types": []},
        {"id": "d", "title": "D", "primary-type": "EP", "first-release-date": ""}]})
    assert [(g["id"], g["type"], g["year"]) for g in groups] == [("a", ALBUM, 2020), ("d", EP, 0)]
    media = [{"tracks": []}]
    assert choose_release([
        {"id": "late", "status": "Official", "date": "2021", "media": media},
        {"id": "bootleg", "status": "Bootleg", "date": "2019", "media": media},
        {"id": "early", "status": "Official", "date": "2020-05", "media": media},
    ])["id"] == "early"
    assert choose_release([]) is None


def test_library_finds_songs_by_recording_or_title(mb):
    library = Library(library_albums())
    pairs = songs_of(mb.tracks("rg-beacon"), library)
    # Same recording id as the album song; the night version is not there.
    assert pairs[0][1]["album"] == "Low Tide"
    assert pairs[1][1] is None
    nights = songs_of(mb.tracks("rg-harbour-nights"), library)
    # "Last Ferry Home" has no recording id in the library: found by title.
    assert [s is not None for _, s in nights] == [False, True, False]


def test_offline_mode_sends_nothing_to_musicbrainz(mb, mb_server):
    mb.quiet = True
    for call in (lambda: mb.artist_id("Harbour Lights"),
                 lambda: mb.releases("mb-harbour-lights"),
                 lambda: mb.tracks("rg-beacon"),
                 lambda: mb.cover("rg-beacon")):
        with pytest.raises(HttpError) as raised:
            call()
        assert raised.value.kind == "network"
    assert mb_server.requests == []
    # A refusal is not an answer: asked again once Offline Mode ends.
    mb.quiet = False
    assert mb.artist_id("Harbour Lights") == "mb-harbour-lights"


def test_library_albums_and_tabs(mb):
    library = Library(library_albums())
    releases = mb.releases("mb-harbour-lights")
    by_title = {r["title"]: r for r in releases}
    assert library.album(by_title["Low Tide"])["name"] == "Low Tide"
    assert library.album(by_title["Saltwater Letters"]) is None
    assert library.has(by_title["Beacon"])          # its song is on Low Tide
    assert not library.has(by_title["Glass Harbour (Acoustic)"])
    assert not library.has(by_title["Harbour Nights"])
    assert library.others(releases) == []
    assert [a["name"] for a in library.others(releases[:1])] == [
        "Low Tide", "Salt and Static", "Lanterns"]
    tabs = kinds(releases)
    assert [r["title"] for r in tabs[ALBUM]] == [
        "Low Tide", "Saltwater Letters", "Salt and Static", "Lanterns"]
    assert [r["type"] for r in tabs[SINGLE]] == [SINGLE, SINGLE, EP]


def test_title_key_ignores_editions_and_featurings():
    assert title_key("From Zero (Deluxe Edition)") == title_key("From Zero")
    assert title_key("Song (feat. Someone)") == title_key("Song")
    assert title_key("Heimweh nach St. Pauli") == title_key("Heimweh Nach St Pauli")
    assert title_key("Glass Harbour (Acoustic)") != title_key("Glass Harbour")
    assert title_key("(Deluxe)") != ""


def test_youtube_music_match():
    results = [
        {"title": "Saltwater Letters", "subtitle": "Album • Someone Else • 2024", "url": "x"},
        {"title": "Saltwater Letters (Deluxe)", "subtitle": "Album • Harbour Lights • 2024",
         "url": "y"},
    ]
    release = {"title": "Saltwater Letters"}
    assert youtube_music_match(results, "Harbour Lights", release)["url"] == "y"
    assert youtube_music_match(results, "Nobody", release) is None


@pytest.mark.parametrize(("year", "url"), [
    (2001, "second"),   # the result of the release's year, not the first
    (1994, "first"),
    (2010, "first"),    # no result of that year: YouTube Music's is a reissue's
    (None, "first"),    # MusicBrainz knows no year
])
def test_youtube_music_match_of_two_albums_of_one_name(year, url):
    results = [
        {"title": "Ann", "subtitle": "Album • Nobody • 2001", "url": "other"},
        {"title": "Ann", "subtitle": "Album • Someone • 1994", "url": "first"},
        {"title": "Ann", "subtitle": "Album • Someone • 2001", "url": "second"},
    ]
    release = {"title": "Ann", "year": year}
    assert youtube_music_match(results, "Someone", release)["url"] == url


def test_youtube_music_match_reads_the_year_at_the_end_of_the_line():
    results = [
        {"title": "Ann", "subtitle": "Album • Class of 2001 • 1994", "url": "first"},
        {"title": "Ann", "subtitle": "Album • Class of 2001 • 2001", "url": "second"},
    ]
    release = {"title": "Ann", "year": 2001}
    assert youtube_music_match(results, "Class of 2001", release)["url"] == "second"


def test_youtube_music_match_does_not_take_a_namesake_for_the_year():
    results = [
        {"title": "Ann", "subtitle": "Album • Someone • 2010", "url": "reissue"},
        {"title": "Ann", "subtitle": "Album • Someone Else • 2001", "url": "namesake"},
    ]
    release = {"title": "Ann", "year": 2001}
    assert youtube_music_match(results, "Someone", release)["url"] == "reissue"
    # The artist's own result of the year still wins, also after the namesake.
    results.append({"title": "Ann", "subtitle": "Album • Someone • 2001", "url": "own"})
    assert youtube_music_match(results, "Someone", release)["url"] == "own"


def test_youtube_music_match_does_not_take_the_single_for_the_year():
    results = [
        {"title": "Ann", "subtitle": "Album • Someone • 2010", "url": "reissue"},
        {"title": "Ann", "subtitle": "Single • Someone • 2001", "url": "single"},
    ]
    release = {"title": "Ann", "type": ALBUM, "year": 2001}
    assert youtube_music_match(results, "Someone", release)["url"] == "reissue"


def test_a_title_track_single_is_not_the_album():
    library = Library(library_albums())
    album = {"title": "Low Tide", "type": ALBUM}
    single = {"title": "Low Tide", "type": SINGLE}
    # Before the releases are known (and for a single the library holds
    # as its own album) the title decides.
    assert library.album(single)["name"] == "Low Tide"
    library.know([album, single])
    assert library.album(album)["name"] == "Low Tide"
    # The single has other songs (B-sides): its own release page.
    assert library.album(single) is None
    assert library.others([album, single]) == [
        a for a in library.albums if a["name"] != "Low Tide"]


def test_library_album_cards_keep_their_year():
    from nauta.discography_view import subtitle
    library = Library(library_albums())
    album = {"name": "Lanterns", "year": 2023}
    # Without MusicBrainz the section is as before: the year.
    assert subtitle(library, discography=False)(album) == "2023"
    # Next to releases the library album also says where it is.
    assert subtitle(library)(album) == "2023 • In Library"
    assert subtitle(library)({"name": "Einzeltitel"}) == "In Library"


def ann(album_id, year, name="Ann", **more):
    return {"id": album_id, "name": name, "year": year, "song": [], **more}


def ann_release(year, title="Ann"):
    return {"id": f"rg-{year}", "title": title, "type": ALBUM, "year": year}


def opened(library, releases):
    """What the cards under Albums open: the ids of library albums, and
    of releases with a page of their own."""
    from nauta.discography_view import entries, open_entry
    library.know(releases)
    shown = []
    window = SimpleNamespace(
        show_album=lambda album: shown.append(album["id"]),
        nav=SimpleNamespace(push=shown.append))
    for entry in entries(releases, library, ALBUM):
        open_entry(window, {}, library, entry)
    return shown


@pytest.mark.parametrize("order", [1, -1])
def test_two_albums_of_one_name_open_their_own_year(order):
    library = Library([ann("a94", 1994), ann("a01", 2001)][::order])
    assert opened(library, [ann_release(2001), ann_release(1994)]) == ["a01", "a94"]
    assert library.others([ann_release(2001), ann_release(1994)]) == []


def test_an_album_no_release_stands_for_is_among_the_others():
    library = Library([ann("a01", 2001), ann("a94", 1994)])
    # MusicBrainz knows only one of the two.
    assert opened(library, [ann_release(1994)]) == ["a94", "a01"]
    # No album of the release's year, or no year: the first one.
    assert opened(library, [ann_release(1980)]) == ["a01", "a94"]
    assert opened(library, [ann_release(0)]) == ["a01", "a94"]


def test_an_album_and_its_deluxe_edition_are_both_shown():
    plain = ann("plain", 1994)
    deluxe = ann("deluxe", 2014, "Ann (Deluxe Edition)")
    for albums in ([plain, deluxe], [deluxe, plain]):
        assert opened(Library(albums), [ann_release(1994)]) == ["plain", "deluxe"]
    # Tagged with the original's year too, or without years: by the name.
    first = {"originalReleaseDate": {"year": 1994}}
    for more, year in ((first, 1994), ({}, 0)):
        same = [{**plain, "year": year, **more}, {**deluxe, "year": year, **more}]
        for albums in (same, same[::-1]):
            assert opened(Library(albums), [ann_release(1994)]) == ["plain", "deluxe"]
    # Alone, the deluxe edition is the release, whatever its year.
    assert opened(Library([deluxe]), [ann_release(1994)]) == ["deluxe"]


def test_an_edition_counts_with_the_year_it_first_came_out():
    reissue = ann("a94", 2001, originalReleaseDate={"year": 1994})
    library = Library([reissue, ann("a01", 2001)])
    assert opened(library, [ann_release(2001), ann_release(1994)]) == ["a01", "a94"]


@pytest.fixture
def release_page(monkeypatch):
    """Release pages without a display: the id of their release."""
    monkeypatch.setattr("nauta.release.ReleasePage",
                        lambda window, artist, release, library: release["id"])


@pytest.mark.parametrize("order", [1, -1])
def test_a_release_the_library_lacks_is_not_its_namesake(release_page, order):
    from nauta.discography_view import subtitle
    library = Library([ann("a94", 1994)])
    releases = [ann_release(2001), ann_release(1994)][::order]
    assert opened(library, releases) == ["rg-2001", "a94"][::order]
    assert [subtitle(library)({"release": r}) for r in releases] == [
        "2001 • Album", "1994 • Album • In Library"][::order]
    assert library.others(releases) == []
    # The year it first came out counts, not the one of its edition.
    reissue = ann("a94", 2001, originalReleaseDate={"year": 1994})
    assert opened(Library([reissue]), releases) == ["rg-2001", "a94"][::order]


def test_an_album_of_no_releases_year_still_stands_for_its_title(release_page):
    from nauta.discography_view import subtitle
    deluxe = Library([ann("deluxe", 2014, "Ann (Deluxe Edition)")])
    assert opened(deluxe, [ann_release(1994)]) == ["deluxe"]
    assert subtitle(deluxe)({"release": ann_release(1994)}) == (
        "1994 • Album • In Library")
    # A year is unknown: the library album's, or the release's.
    two = [ann_release(2001), ann_release(1994)]
    assert opened(Library([ann("a", None)]), two) == ["a", "a"]
    assert opened(Library([ann("a94", 1994)]),
                  [ann_release(0), ann_release(1994)]) == ["a94", "a94"]


def test_a_single_of_the_albums_year_does_not_claim_it(release_page):
    # The single is no library album, so the album stays the release's.
    library = Library([ann("a01", 2001)])
    single = {**ann_release(2001), "type": SINGLE}
    assert opened(library, [ann_release(2000), single]) == ["a01"]


def test_two_eps_of_one_name_are_told_apart_too():
    library = Library([ann("e94", 1994)])
    eps = [{**ann_release(year), "type": EP} for year in (1994, 2001)]
    library.know(eps)
    assert [library.has(ep) for ep in eps] == [True, False]
