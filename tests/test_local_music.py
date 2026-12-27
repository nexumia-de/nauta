"""Songs from folders on the phone (docs/local-music.md): tags read with
GStreamer, the scan and its index, the grouping into albums and artists,
the match with songs the phone has already, and the phone's library that
shows them. Files are made at test time."""
import os
import time

import pytest
from gi.repository import Gio

from conftest import run_until
from nauta.demo_local import make
from nauta import local_library, local_scan, local_tags
from nauta.local_merge import MERGED
from nauta.local_music import LocalMusic
from nauta.offline_store import ALBUM, PLAYLIST, Store
from nauta.stored import Stored


def tagged(path, **tags):
    path.parent.mkdir(parents=True, exist_ok=True)
    return str(make(str(path), **tags))


@pytest.fixture
def music(tmp_path):
    root = tmp_path / "Music"
    tagged(root / "Harbour Lights/Low Tide/01 Morning Swell.flac",
           title="Morning Swell", artist="Harbour Lights", album="Low Tide",
           track_number=1, album_disc_number=1, musicbrainz_trackid="rec-1")
    tagged(root / "Harbour Lights/Low Tide/02 Glass Harbour.flac",
           title="Glass Harbour", artist="Harbour Lights", album="Low Tide",
           track_number=2)
    tagged(root / "Mira/Singles/Night Bus.flac", title="Night Bus",
           artist="Mira Okafor", album="Singles", album_artist="Mira Okafor")
    (root / "Harbour Lights/Low Tide/cover.jpg").write_bytes(b"jpeg")
    (root / "notes.txt").write_text("not music")
    (root / "broken.flac").write_bytes(b"this is not audio")
    (root / ".hidden").mkdir()
    tagged(root / ".hidden/secret.flac", title="Secret")
    return root


# --- tags and the scan --------------------------------------------------------

def test_the_tags_of_a_flac_file(tmp_path):
    path = tagged(tmp_path / "a.flac", title="Morning Swell", artist="Harbour Lights",
                  album="Low Tide", album_artist="HL", track_number=3,
                  album_disc_number=2, musicbrainz_trackid="rec-9")
    tags = local_tags.read(path)
    assert tags["title"] == "Morning Swell" and tags["artist"] == "Harbour Lights"
    assert (tags["album"], tags["album_artist"]) == ("Low Tide", "HL")
    assert (tags["track"], tags["disc"]) == (3, 2)
    assert tags["recording_id"] == "rec-9" and tags["duration"] == 2


def test_the_year_an_album_first_came_out(tmp_path):
    """The original date of a reissue: a comment in flac, ogg and opus, a
    frame in mp3."""
    flac = tagged(tmp_path / "a.flac", title="A",
                  extended_comment="ORIGINALDATE=1994-05-10")
    assert local_tags.read(flac)["original_year"] == 1994
    assert local_tags.read(tagged(tmp_path / "b.flac", title="B"))["original_year"] == 0
    sound = tmp_path / "c.mp3"
    tagged(sound, encoder="lamemp3enc")
    for frame, body in ((b"TDOR", b"\x031994-05-10"), (b"TORY", b"\x001994"),
                        (b"TXXX", b"\x03originalyear\x001994"),
                        (b"TXXX", b"\x01" + "originaldate\0".encode("utf-16")
                         + "1994-05".encode("utf-16"))):
        frame += len(body).to_bytes(4, "big") + b"\0\0" + body
        file = tmp_path / "d.mp3"
        file.write_bytes(b"ID3\x04\0\0" + len(frame).to_bytes(4, "big")
                         + frame + sound.read_bytes())
        assert local_tags.read(str(file))["original_year"] == 1994, frame


def test_a_file_that_is_not_audio_has_no_tags(tmp_path):
    (tmp_path / "x.flac").write_bytes(b"junk")
    assert local_tags.read(str(tmp_path / "x.flac")) is None
    assert local_tags.read(str(tmp_path / "missing.flac")) is None


def test_an_untagged_file_is_still_a_song(tmp_path):
    path = tagged(tmp_path / "Some Name.mp3", encoder="lamemp3enc")
    assert local_tags.read(path) is not None


def test_the_scan_finds_audio_in_visible_folders_only(music, tmp_path):
    index = local_scan.scan([str(music)], {}, tmp_path / "covers")
    names = sorted(os.path.basename(p) for p in index)
    assert names == ["01 Morning Swell.flac", "02 Glass Harbour.flac",
                     "Night Bus.flac", "broken.flac"]
    assert index[str(music / "broken.flac")]["tags"] is None
    first = index[str(music / "Harbour Lights/Low Tide/01 Morning Swell.flac")]
    assert first["tags"]["title"] == "Morning Swell"
    assert first["cover"].endswith("cover.jpg")


def test_only_new_and_changed_files_are_read_again(music, tmp_path):
    reads = []

    def read(path):
        reads.append(path)
        return local_tags.read(path)
    covers = tmp_path / "covers"
    first = local_scan.scan([str(music)], {}, covers, read=read)
    assert len(reads) == 4
    reads.clear()
    again = local_scan.scan([str(music)], first, covers, read=read)
    assert reads == [] and again == first
    # A changed file and a new one are read; a removed one is gone.
    changed = music / "Mira/Singles/Night Bus.flac"
    tagged(changed, title="Night Bus Again", artist="Mira Okafor", album="Singles",
           seconds=3)
    os.utime(changed, (time.time() + 5, time.time() + 5))
    (music / "broken.flac").unlink()
    tagged(music / "new.flac", title="New")
    third = local_scan.scan([str(music)], again, covers, read=read)
    assert sorted(os.path.basename(p) for p in reads) == ["Night Bus.flac", "new.flac"]
    assert third[str(changed)]["tags"]["title"] == "Night Bus Again"
    assert str(music / "broken.flac") not in third


def test_files_of_an_older_index_get_their_original_year(music, tmp_path):
    """Only those whose album has an id: the others do not need it."""
    first = local_scan.scan([str(music)], {}, tmp_path / "covers")
    paths = sorted(p for p, e in first.items() if e["tags"])
    for path in paths:
        del first[path]["tags"]["original_year"]
    first[paths[0]]["tags"]["album_id"] = "mb-1"
    reads = []

    def read(path):
        reads.append(path)
        return {**local_tags.read(path), "album_id": "mb-1"}
    again = local_scan.scan([str(music)], first, tmp_path / "covers", read=read)
    assert reads == paths[:1]
    local_scan.scan([str(music)], again, tmp_path / "covers", read=read)
    assert reads == paths[:1]


@pytest.mark.parametrize("failure", [None, OSError("slow card")])
def test_a_file_of_an_older_index_that_cannot_be_read_now_stays(
        music, tmp_path, failure):
    first = local_scan.scan([str(music)], {}, tmp_path / "covers")
    path = next(p for p, e in first.items() if e["tags"])
    del first[path]["tags"]["original_year"]
    first[path]["tags"]["album_id"] = "mb-1"

    def read(path):
        if failure:
            raise failure
    again = local_scan.scan([str(music)], first, tmp_path / "covers", read=read)
    assert again[path]["tags"]["album_id"] == "mb-1"
    # Asked again by the next scan.
    third = local_scan.scan([str(music)], again, tmp_path / "covers")
    assert "original_year" in third[path]["tags"]


def test_the_downloads_are_skipped_and_a_scan_can_stop(music, tmp_path):
    mine = str(music / "Mira/Singles/Night Bus.flac")
    index = local_scan.scan([str(music)], {}, tmp_path / "c", skip={mine})
    assert mine not in index and len(index) == 3
    assert local_scan.scan([str(music)], {}, tmp_path / "c", stop=lambda: True) is None


def test_an_embedded_picture_is_kept_when_the_folder_has_none(tmp_path):
    def read(path):
        return {"title": "T", "album": "A", "artist": "R", "image": b"png-bytes"}
    (tmp_path / "m").mkdir()
    (tmp_path / "m/a.flac").write_bytes(b"x")
    index = local_scan.scan([str(tmp_path / "m")], {}, tmp_path / "covers", read=read)
    entry = index[str(tmp_path / "m/a.flac")]
    assert open(entry["cover"], "rb").read() == b"png-bytes"
    assert "image" not in entry["tags"]


def test_the_index_is_saved_and_read_back(music, tmp_path):
    index = local_scan.scan([str(music)], {}, tmp_path / "c")
    local_scan.save(tmp_path / "x/local.json", index)
    assert local_scan.load(tmp_path / "x/local.json") == index
    (tmp_path / "x/local.json").write_text("{broken")
    assert local_scan.load(tmp_path / "x/local.json") == {}


# --- albums, artists, matching -----------------------------------------------

def entry(path, **tags):
    return {"size": 1, "mtime": 1.0, "cover": "", "tags": tags}


def test_albums_group_by_musicbrainz_id_else_artist_and_name():
    index = {
        "/m/a1.flac": entry("a1", title="One", artist="A", album="Same", album_id="mb-1", track=1),
        "/m/a2.flac": entry("a2", title="Two", artist="A feat. B", album="Same", album_id="mb-1", track=2),
        "/m/b1.flac": entry("b1", title="Three", artist="A", album="Other"),
        "/m/b2.flac": entry("b2", title="Four", artist="a", album="other"),
        "/m/c1.flac": entry("c1", title="Five", artist="A", album="Same"),
        "/m/bad.flac": {"size": 1, "mtime": 1.0, "tags": None, "cover": ""}}
    songs, albums, artists, covers = local_library.build(index)
    assert len(songs) == 5 and len(albums) == 3
    by_name = {}
    for album in albums.values():
        by_name.setdefault(album["name"], []).append(album["songCount"])
    assert sorted(by_name["Same"]) == [1, 2] and by_name["Other"] == [2]
    assert len(artists) == 2
    assert all(local_library.is_local(i) for i in list(songs) + list(albums) + list(artists))
    one = songs[next(i for i, s in songs.items() if s["title"] == "One")]
    assert one["albumId"] in albums and one["local"] and one["path"] == "/m/a1.flac"
    # The same file always has the same id.
    again, *_ = local_library.build(index)
    assert set(again) == set(songs)


def test_a_song_without_a_title_is_named_after_its_file():
    songs, *_ = local_library.build({"/m/My Song.mp3": entry("x", artist="A")})
    assert next(iter(songs.values()))["title"] == "My Song"


def test_the_match_uses_the_recording_id_else_tags_and_length():
    server = [{"id": "s1", "title": "Morning Swell", "artist": "Harbour Lights",
               "album": "Low Tide", "track": 1, "duration": 150, "musicBrainzId": "rec-1"},
              {"id": "s2", "title": "Glass Harbour", "artist": "Harbour Lights",
               "album": "Low Tide", "track": 2, "duration": 203}]
    matcher = local_library.Matcher(server)
    assert matcher.find({"title": "other", "musicBrainzId": "rec-1"})["id"] == "s1"
    assert matcher.find({"title": "glass  harbour!", "artist": "HARBOUR lights",
                         "album": "Low Tide", "track": 2, "duration": 204})["id"] == "s2"
    # Another length, another track or another title is another song.
    assert matcher.find({"title": "Glass Harbour", "artist": "Harbour Lights",
                         "album": "Low Tide", "track": 2, "duration": 260}) is None
    assert matcher.find({"title": "Glass Harbour", "artist": "Harbour Lights",
                         "album": "Low Tide", "track": 3, "duration": 203}) is None
    # No length known: the tags decide.
    assert matcher.find({"title": "Glass Harbour", "artist": "Harbour Lights",
                         "album": "Low Tide", "track": 2})["id"] == "s2"


# --- LocalMusic ----------------------------------------------------------------

class Account:
    music_folders = []
    music_default_on = False


@pytest.fixture
def local(music, tmp_path):
    account = Account()
    account.music_folders = [str(music)]
    found = LocalMusic(account, root=tmp_path / "cache")
    yield found
    found.close()


def scanned(local):
    changes = []
    local.connect("changed", lambda *_: changes.append(True))
    local.rescan()
    run_until(lambda: changes and not local.scanning, 60)
    return changes


def test_the_scan_runs_in_a_thread_and_fills_the_library(local):
    assert not local.has_songs()
    scanned(local)
    titles = sorted(s["title"] for s in local.songs.values())
    assert titles == ["Glass Harbour", "Morning Swell", "Night Bus"]
    assert len(local.albums) == 2 and len(local.artists) == 2
    song = next(s for s in local.songs.values() if s["title"] == "Morning Swell")
    assert local.path(song["id"]).is_file()
    assert local.cover(song["coverArt"]) == b"jpeg"
    # The index is on disk: a new start has the songs at once.
    again = LocalMusic(local.account, root=local._index_file.parent)
    assert len(again.songs) == 3


def test_a_folder_change_is_saved_and_scanned(local, tmp_path):
    scanned(local)
    other = tmp_path / "Card"
    tagged(other / "x.flac", title="From the Card", artist="C", album="Z")
    local.folders.add(str(other))
    changes = []
    local.connect("changed", lambda *_: changes.append(True))
    local.folders_changed()
    assert local.account.music_folders == [str(local.folders.paths[0]), str(other)]
    run_until(lambda: changes, 60)
    assert "From the Card" in [s["title"] for s in local.songs.values()]
    local.folders.remove(str(other))
    local.folders_changed()
    run_until(lambda: "From the Card" not in
              [s["title"] for s in local.songs.values()], 60)


def test_a_changed_file_is_no_longer_a_servers_song(local, music):
    scanned(local)
    ids = {s["title"]: s["id"] for s in local.songs.values()}
    local.aliases.update({"tr-a": ids["Morning Swell"], "tr-b": ids["Night Bus"]})
    path = music / "Mira/Singles/Night Bus.flac"
    tagged(path, title="Day Bus", artist="Mira Okafor", album="Singles",
           album_artist="Mira Okafor", seconds=3)
    os.utime(path, (1, 1))
    scanned(local)
    assert local.aliases == {"tr-a": ids["Morning Swell"]}


def test_a_folder_that_is_not_there_is_not_scanned(local, tmp_path):
    local.folders.add(str(tmp_path / "gone"))
    scanned(local)
    assert local.has_songs()


# --- the phone's library -----------------------------------------------------------

@pytest.fixture
def stored(local, tmp_path):
    scanned(local)
    store = Store(tmp_path / "app")
    return Stored(store, None, local=local), store


def test_local_music_is_in_the_phones_albums_artists_and_search(stored):
    stored, store = stored
    albums = {a["name"]: a for a in stored.albums(size=100)}
    assert set(albums) == {"Low Tide", "Singles"}
    assert albums["Low Tide"]["local"] is True
    assert [a["name"] for a in stored.artists()] == ["Harbour Lights", "Mira Okafor"]
    album = stored.album(albums["Low Tide"]["id"])
    assert [s["title"] for s in album["song"]] == ["Morning Swell", "Glass Harbour"]
    assert [s["title"] for s in stored.search("night")["song"]] == ["Night Bus"]
    artist = stored.artist(stored.artists()[0]["id"])
    assert [a["name"] for a in artist["album"]] == ["Low Tide"]
    assert stored.cover(albums["Low Tide"]["coverArt"], 100) == b"jpeg"


def test_a_song_that_is_also_a_download_is_shown_once(stored):
    stored, store = stored
    song = {"id": "srv-1", "title": "Morning Swell", "artist": "Harbour Lights",
            "album": "Low Tide", "albumId": "al-1", "artistId": "ar-1",
            "track": 1, "duration": 2, "suffix": "flac", "size": 10,
            "musicBrainzId": "rec-1"}
    store.set_collection(ALBUM, "al-1", "Low Tide", [song], snapshot={
        "id": "al-1", "name": "Low Tide", "artist": "Harbour Lights",
        "artistId": "ar-1", "song": [song]})
    store.finish("srv-1")
    stored.invalidate()
    titles = sorted(s["title"] for s in stored.search("")["song"])
    assert titles == ["Glass Harbour", "Morning Swell", "Night Bus"]
    ids = {s["id"] for s in stored.search("")["song"]}
    assert "srv-1" in ids       # the download is the one that is shown


def low_tide(n, title, **more):
    """A song of the server's Low Tide."""
    return {"id": f"srv-{n}", "title": title, "artist": "Harbour Lights",
            "album": "Low Tide", "albumId": "al-1", "artistId": "ar-1",
            "track": n, "duration": 2, "suffix": "flac", "size": 10, **more}


def download(stored, songs, done):
    """Low Tide with `songs` as a downloaded album, `done` finished."""
    stored, store = stored
    store.set_collection(ALBUM, "al-1", "Low Tide", songs, snapshot={
        "id": "al-1", "name": "Low Tide", "artist": "Harbour Lights",
        "artistId": "ar-1", "songCount": len(songs), "duration": 2 * len(songs),
        "song": songs})
    for song_id in done:
        store.finish(song_id)
    stored.invalidate()


def local_song(stored, title):
    return next(s for s in stored[0].local.songs.values() if s["title"] == title)


def test_a_downloaded_album_and_its_extra_files_are_one_album(stored):
    """#226: Glass Harbour is a file the server's Low Tide lacks."""
    extra = local_song(stored, "Glass Harbour")
    download(stored, [low_tide(1, "Morning Swell", musicBrainzId="rec-1"),
                      low_tide(3, "Salt")], ["srv-1", "srv-3"])
    phone = stored[0]
    assert [a["id"] for a in phone.albums() if a["name"] == "Low Tide"] == ["al-1"]
    assert [a["id"] for a in phone.search("low tide")["album"]] == ["al-1"]
    album = phone.album("al-1")
    assert [s["id"] for s in album["song"]] == ["srv-1", extra["id"], "srv-3"]
    assert album["songCount"] == 3
    assert album["duration"] == 4 + extra["duration"]
    # Marked, so that the server's lists do not add it again.
    assert [bool(s.get(MERGED)) for s in album["song"]] == [False, True, False]
    # Go to Album and Go to Artist of the file lead to the same pages.
    assert phone.album(extra["albumId"]) == album
    assert phone.artist(extra["artistId"])["id"] == "ar-1"
    # One artist too, with one album.
    assert [(a["id"], a["albumCount"]) for a in phone.artists()
            if a["name"] == "Harbour Lights"] == [("ar-1", 1)]
    assert [a["id"] for a in phone.artist("ar-1")["album"]] == ["al-1"]


def test_a_downloaded_album_and_another_of_its_name_are_two(stored):
    """#228: the download is of 1994, the file of 2001, each with its own
    MusicBrainz album id."""
    phone, store = stored
    index = {"/m/later.flac": {"size": 1, "mtime": 1, "cover": None, "tags": {
        "title": "Later", "artist": "Harbour Lights", "album": "Low Tide",
        "track": 1, "duration": 2, "year": 2001, "album_id": "mb-2001"}}}
    phone.local.songs, phone.local.albums, phone.local.artists, _covers = \
        local_library.build(index)
    song = low_tide(1, "Morning Swell")
    store.set_collection(ALBUM, "al-1", "Low Tide", [song], snapshot={
        "id": "al-1", "name": "Low Tide", "artist": "Harbour Lights",
        "artistId": "ar-1", "year": 1994, "musicBrainzId": "mb-1994",
        "songCount": 1, "duration": 2, "song": [song]})
    store.finish("srv-1")
    phone.invalidate()
    later = local_song(stored, "Later")
    assert sorted((a["year"], a["id"]) for a in phone.albums()) == [
        (1994, "al-1"), (2001, later["albumId"])]
    assert [s["id"] for s in phone.album("al-1")["song"]] == ["srv-1"]
    assert [s["id"] for s in phone.album(later["albumId"])["song"]] == [later["id"]]
    # Both on the page of their one artist.
    assert [(a["id"], a["albumCount"]) for a in phone.artists()] == [("ar-1", 2)]
    assert len(phone.artist("ar-1")["album"]) == 2
    # A page downloaded while the two were one has the file saved with it.
    store.set_collection(ALBUM, "al-1", "Low Tide", [song], snapshot={
        "id": "al-1", "name": "Low Tide", "artist": "Harbour Lights",
        "artistId": "ar-1", "year": 1994, "musicBrainzId": "mb-1994",
        "songCount": 2, "duration": 4, "song": [song, {**later, MERGED: True}]})
    phone.invalidate()
    album = phone.album("al-1")
    assert [s["id"] for s in album["song"]] == ["srv-1"] and album["songCount"] == 1


def test_a_file_saved_with_the_downloaded_page_is_there_once(stored):
    """A page that showed the file already when Download was tapped keeps
    it: neither twice, nor taken for a song of the server (an upload would
    no longer be offered), nor shown once its file is gone."""
    phone, store = stored
    extra = local_song(stored, "Glass Harbour")
    song = low_tide(1, "Morning Swell", musicBrainzId="rec-1")
    gone = {**extra, "id": "local:gone", "title": "Gone", "track": 9}
    store.set_collection(ALBUM, "al-1", "Low Tide", [song], snapshot={
        "id": "al-1", "name": "Low Tide", "artist": "Harbour Lights",
        "artistId": "ar-1", "songCount": 3, "duration": 2 + 2 * extra["duration"],
        "song": [song, {**extra, MERGED: True}, {**gone, MERGED: True}]})
    store.finish("srv-1")
    phone.invalidate()
    album = phone.album("al-1")
    assert [s["id"] for s in album["song"]] == ["srv-1", extra["id"]]
    assert album["songCount"] == 2 and album["duration"] == 2 + extra["duration"]
    assert phone.local.aliases == {}


def test_an_album_page_plays_the_file_of_a_song_still_on_its_way(stored):
    """Not the song twice: greyed out and as a file."""
    extra = local_song(stored, "Glass Harbour")
    download(stored, [low_tide(1, "Morning Swell", musicBrainzId="rec-1"),
                      low_tide(2, "Glass Harbour")], ["srv-1"])
    phone = stored[0]
    album = phone.album("al-1")
    assert [s["id"] for s in album["song"]] == ["srv-1", "srv-2"]
    assert album["songCount"] == 2
    assert phone.local.path("srv-2") == phone.local.path(extra["id"])


def test_an_album_only_a_playlist_brought_gets_its_extra_files(stored):
    phone, store = stored
    entry = low_tide(1, "Morning Swell", musicBrainzId="rec-1")
    store.set_collection(PLAYLIST, "pl-1", "Road", [entry], snapshot={
        "id": "pl-1", "name": "Road", "entry": [entry]})
    store.finish("srv-1")
    phone.invalidate()
    assert [a["id"] for a in phone.albums() if a["name"] == "Low Tide"] == ["al-1"]
    album = phone.album("al-1")
    assert [s["title"] for s in album["song"]] == ["Morning Swell", "Glass Harbour"]
    assert album["songCount"] == 2


def test_a_local_only_album_joins_the_downloaded_artist(stored):
    """The artist is there once, as online, with both albums."""
    phone, store = stored
    song = {**low_tide(1, "Day Bus", artist="Mira Okafor"), "album": "Routes",
            "albumId": "al-2", "artistId": "ar-2"}
    store.set_collection(ALBUM, "al-2", "Routes", [song], snapshot={
        "id": "al-2", "name": "Routes", "artist": "Mira Okafor",
        "artistId": "ar-2", "song": [song]})
    store.finish("srv-1")
    phone.invalidate()
    assert [(a["id"], a["albumCount"]) for a in phone.artists()
            if a["name"] == "Mira Okafor"] == [("ar-2", 2)]
    albums = {a["name"]: a for a in phone.artist("ar-2")["album"]}
    assert set(albums) == {"Routes", "Singles"}
    assert albums["Singles"].get(MERGED) and not albums["Routes"].get(MERGED)
    assert [s["title"] for s in phone.album(albums["Singles"]["id"])["song"]] == [
        "Night Bus"]


def test_the_offline_manager_plays_local_files(local, tmp_path):
    from nauta import offline
    scanned(local)
    song = next(iter(local.songs.values()))
    manager = type("M", (), {})()      # only what uri/downloaded read
    manager.local, manager.store = local, None
    uri = offline.Offline.uri(manager, song["id"])
    assert Gio.File.new_for_uri(uri).get_path() == song["path"]
    assert offline.Offline.downloaded(manager, song["id"])
    assert offline.Offline.uri(manager, "local:unknown") is None
