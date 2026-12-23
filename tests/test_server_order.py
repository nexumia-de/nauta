"""Local-only artists and albums in the server's own order
(nauta.server_order, #146): the sort names, articles and compilations of
Navidrome. The expected orders follow its source at d1e7ece, no real
server. No GTK."""
from types import SimpleNamespace

import pytest

from nauta import local_library, local_online
from nauta.api import Subsonic
from nauta.demo import PASSWORD
from nauta.local_merge import MERGED, Overlay

NAVIDROME = "The El La Los Las Le Les Os As O A"


def library(*albums):
    """The local library with one song on each (artist, album)."""
    return local_library.build({
        f"/m/{i}.flac": {"size": 1, "mtime": 1, "cover": None, "tags": {
            "title": "One", "artist": artist, "album": album, "track": 1,
            "duration": 100}} for i, (artist, album) in enumerate(albums)})[:3]


def artists(*items):
    """The server's artists: a name, or (name, sortName)."""
    items = [(i, None) if isinstance(i, str) else i for i in items]
    return [{"id": f"ar-{name}", "name": name, **({"sortName": sort} if sort else {})}
            for name, sort in items]


def album(name, artist, **more):
    return {"id": f"al-{name}", "name": name, "artist": artist,
            "artistId": f"ar-{artist}", **more}


def names(items):
    return [i["name"] for i in items]


THE_BAND = artists("Ann", ("The Band", "band"), ("Cy", "cy"), ("The Zoo", "zoo"))


def test_a_local_artist_goes_beside_the_servers_sort_names():
    o = Overlay(*library(("Dee", "Dusk")), [], THE_BAND)
    assert names(o.artists(THE_BAND)) == ["Ann", "The Band", "Cy", "Dee", "The Zoo"]


@pytest.mark.parametrize("local, before", [
    ("The Bees", "Cy"),          # an ignored article
    ("La Bomba", "Cy"),
    ("Lab Rats", "The Zoo"),     # not an article: a whole word only
    ("the bees", "The Zoo"),     # Navidrome compares the case too
    ("Édith", "The Zoo"),        # accents are dropped ...
    ("Čechomor", "Ann"),         # ... those it knows; others go under #
    ("Кино", "Ann"),
    ("2 Pac", "Ann"),
    ("“Bo”", "Ann"),             # quotes count, as " under #
])
def test_the_name_of_a_local_artist_is_sorted_as_the_server_would(local, before):
    o = Overlay(*library((local, "Dusk")), [], THE_BAND, NAVIDROME)
    shown = names(o.artists(THE_BAND))
    assert shown[shown.index(local) + 1] == before


def test_a_server_without_sort_names_is_sorted_by_its_articles():
    server = artists("Ann", "The Band", "Cy")
    local = library(("Dee", "Dusk"), ("Bo", "Bay"))
    o = Overlay(*local, [], server, "The")
    assert names(o.artists(server)) == ["Ann", "The Band", "Bo", "Cy", "Dee"]
    # One that ignores no articles has them under T.
    server = artists("Ann", "Cy", "The Band")
    o = Overlay(*local, [], server)
    assert names(o.artists(server)) == ["Ann", "Bo", "Cy", "Dee", "The Band"]


def test_artists_under_hash_on_the_server_do_not_draw_the_others_up():
    # Navidrome's index: # first, then the letters, [Unknown] last.
    server = artists(("Кино", "кино"), ("Ann", "ann"), ("Cy", "cy"),
                     ("[Unknown Artist]", "[unknown artist]"))
    o = Overlay(*library(("Bo", "Bay"), ("Dee", "Dusk")), [], server, NAVIDROME)
    assert names(o.artists(server)) == ["Кино", "Ann", "Bo", "Cy", "Dee",
                                        "[Unknown Artist]"]


def test_sort_tags_the_server_prefers_keep_their_case():
    # PreferSortTags: sortName is the tag as written, compared without case.
    server = artists(("Ann", "ann"), ("David Bowie", "Bowie, David"), ("Cy", "cy"))
    o = Overlay(*library(("Bo", "Bay"), ("Bright", "Day")), [], server, NAVIDROME)
    assert names(o.artists(server)) == ["Ann", "Bo", "David Bowie", "Bright", "Cy"]


def test_local_albums_by_artist_follow_the_artists_sort_names():
    server = [album("Pink", "The Band", sortName="pink"),
              album("Air", "Cy", sortName="air"),
              album("Zebra", "The Zoo", sortName="zebra"),
              album("Hits", "Ann", sortName="hits", isCompilation=True)]
    local = library(("Dee", "Dusk"), ("The Band", "The Basement"), ("Zuzu", "Last"))
    o = Overlay(*local, server, THE_BAND, NAVIDROME)
    page = o.albums(server, "alphabeticalByArtist", 10, 0)
    # Compilations come last, whoever they are by.
    assert names(page) == ["The Basement", "Pink", "Air", "Dusk", "Zebra", "Last",
                           "Hits"]


def test_a_local_album_of_a_server_artist_uses_the_servers_sort_name():
    server_artists = artists(("Cy", "cy"), ("David Bowie", "Bowie, David"))
    server = [album("Low", "David Bowie", sortName="low"),
              album("Air", "Cy", sortName="air")]
    o = Overlay(*library(("David Bowie", "Outside")), server, server_artists, NAVIDROME)
    page = o.albums(server, "alphabeticalByArtist", 10, 0)
    assert names(page) == ["Low", "Outside", "Air"]


def test_local_albums_by_name_leave_out_articles_too():
    server = [album("Air", "Cy", sortName="air"),
              album("The Bay", "Ann", sortName="bay"),
              album("Zebra", "Cy", sortName="zebra")]
    o = Overlay(*library(("Dee", "The Dusk"), ("Dee", "Coast")), server, THE_BAND,
                NAVIDROME)
    page = o.albums(server, "alphabeticalByName", 10, 0)
    assert names(page) == ["Air", "The Bay", "Coast", "The Dusk", "Zebra"]


def test_another_server_has_no_groups_and_mixes_its_compilations_in():
    # gonic (471e6f0) sorts by the names alone: "[" before the letters,
    # other scripts after them; it sends isCompilation, no sortName.
    server = artists("[dunkelbunt]", "Ann", "Cy", "Zoo", "Кино")
    local = library(("Bo", "Bay"), ("Dee", "Dusk"))
    o = Overlay(*local, [], server, "", False)
    assert names(o.artists(server)) == ["[dunkelbunt]", "Ann", "Bo", "Cy", "Dee",
                                        "Zoo", "Кино"]
    server = [album("Alpha", "Ann"), album("Hits", "Bob", isCompilation=True),
              album("Air", "Cy"), album("Zoom", "Zoo")]
    o = Overlay(*local, server, artists("Ann", "Bob", "Cy", "Zoo"), "", False)
    paged = [a for offset in range(5) for a in o.albums(
        server[offset:offset + 1], "alphabeticalByArtist", 1, offset)]
    assert names(paged) == ["Alpha", "Bay", "Hits", "Air", "Dusk", "Zoom"]


@pytest.mark.parametrize("kind, navidrome", [("navidrome", True), ("gonic", False)])
def test_the_server_says_whether_it_is_navidrome(demo, kind, navidrome):
    demo.library["server"]["type"] = kind
    api = Subsonic()
    api.base_url, api.user, api.password = demo.url, "robin", PASSWORD
    assert local_online.catalogue(api)[2:] == ("The", navidrome)


def test_page_by_page_the_albums_come_as_on_one_page():
    server = [album("Alpha", "Ann"), album("Bx", "The Band"), album("Cz", "Cy"),
              album("Zoom", "The Zoo")]
    local = library(("Dee", "Dusk"), ("The Bees", "Honey"), ("Zuzu", "Last"))
    whole = Overlay(*local, server, THE_BAND, NAVIDROME).albums(
        server, "alphabeticalByArtist", 10, 0)
    assert names(whole) == ["Alpha", "Bx", "Honey", "Cz", "Dusk", "Zoom", "Last"]
    o = Overlay(*local, server, THE_BAND, NAVIDROME)
    paged = [a for offset in range(5) for a in o.albums(
        server[offset:offset + 1], "alphabeticalByArtist", 1, offset)]
    assert names(paged) == names(whole)


def test_the_order_comes_from_the_servers_answer(demo):
    """Through nauta.api, against the demo server, which sorts artists as
    Navidrome does and ignores "The"."""
    api = Subsonic()
    api.base_url, api.user, api.password = demo.url, "robin", PASSWORD
    songs, albums, local_artists = library(("The Doves", "Dusk"))
    local = SimpleNamespace(songs=songs, albums=albums, artists=local_artists,
                            aliases={}, has_songs=lambda: True)
    online = local_online.Online(local, start=lambda work: work())
    shown = online.answer(api, "artists")
    assert names(shown) == ["Ada Lindqvist Trio", "The Copper Gulls", "The Doves",
                            "Harbour Lights", "Juniper Vale", "Mira Okafor",
                            "Signal & Swell"]
    assert [a["name"] for a in shown if a.get(MERGED)] == ["The Doves"]
