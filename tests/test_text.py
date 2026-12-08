from nauta import text


def test_durations():
    assert text.duration(187) == "3:07"
    assert text.duration(3725) == "1:02:05"
    assert text.duration(None) == "0:00"
    assert text.total(2520) == "42 min"
    assert text.total(3900) == "1 h 05 min"


def test_album_details_and_counts():
    assert text.album_details({"year": 2024, "songCount": 9, "duration": 2520}) == \
        "2024 · 9 songs · 42 min"
    assert text.album_details({"song": [{}]}) == "1 song"
    assert text.albums(1) == "1 album" and text.albums(3) == "3 albums"


def test_song_subtitle():
    song = {"artist": "Juniper Vale", "album": "Northbound"}
    assert text.song_subtitle(song) == "Juniper Vale · Northbound"
    assert text.song_subtitle(song, with_album=False) == "Juniper Vale"
    assert text.song_subtitle({}) == "Unknown Artist"
    # On the page of its album or artist the song names only what differs
    # (#73): a guest or a compilation's artist still shows.
    assert text.song_subtitle(song, artist="Juniper Vale") == "Northbound"
    assert text.song_subtitle(song, False, "Juniper Vale") == ""
    assert text.song_subtitle(song, False, "Various Artists") == "Juniper Vale"


def test_sizes():
    assert [text.size(n) for n in (0, 999, 1000, 850_000, 84_300_000, 120_000_000,
                                   1_240_000_000, 999_600, 99_960_000)] == [
        "0 bytes", "999 bytes", "1 kB", "850 kB", "84.3 MB", "120 MB", "1.2 GB",
        "1.0 MB", "100 MB"]
