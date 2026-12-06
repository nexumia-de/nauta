"""MusicBrainz client against its stand-in, and which songs and releases
of a discography the library has (docs/discography.md). No display."""
import json
from pathlib import Path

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
