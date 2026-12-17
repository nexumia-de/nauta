"""The play cache (docs/offline.md#play-cache-82): what the media proxy
streams is kept, replayed from the file, kept below its size, evicted
least recently played first, and not kept twice with a download."""
import os
import time
import urllib.request

import pytest
from phosh_toolkit import router
from phosh_toolkit.proxy import MediaProxy

from conftest import run_until
from nauta import connection, offline, offline_sync, play_cache, settings
from nauta.demo import AUDIO_BYTES, PASSWORD
from nauta.offline_store import ALBUM
from nauta.play_cache import PlayCache

ALBUM_ID = "al-195308cfb6d233b94d9b"      # Low Tide, six songs


# --- the cache on its own ------------------------------------------------

def feed(cache, song_id, size=100, bitrate=0, last=None):
    """Stream a song through the sink the way the proxy does."""
    path = f"/rest/stream?id={song_id}" + (f"&maxBitRate={bitrate}" if bitrate else "")
    sink = cache.sink(path, 200, {"Content-Length": str(size),
                                  "Content-Type": "audio/flac"})
    assert sink is not None
    sink.write(b"x" * size)
    sink.finish()
    if last is not None:
        cache.songs[song_id]["last"] = last


@pytest.fixture
def cache(tmp_path):
    return PlayCache(tmp_path / "plays", lambda: 1000)


def test_a_streamed_song_is_kept_and_found(cache):
    feed(cache, "s1")
    path = cache.path("s1")
    assert path.read_bytes() == b"x" * 100 and path.suffix == ".flac"
    assert cache.total() == 100 and cache.has("s1")
    assert not [p for p in cache.root.iterdir() if p.name.endswith(".part")]


def test_the_index_survives_a_restart(cache, tmp_path):
    feed(cache, "s1")
    again = PlayCache(tmp_path / "plays", lambda: 1000)
    assert again.path("s1").read_bytes() == b"x" * 100


def test_an_aborted_stream_leaves_nothing(cache):
    sink = cache.sink("/rest/stream?id=s1", 200, {"Content-Length": "100"})
    sink.write(b"x" * 40)
    sink.abort()
    assert not cache.has("s1") and list(cache.root.iterdir()) == []


def test_unfinished_parts_of_an_earlier_run_are_swept(tmp_path):
    root = tmp_path / "plays"
    root.mkdir()
    (root / ".abc.flac.1.part").write_bytes(b"x")
    (root / "stray.flac").write_bytes(b"x")
    PlayCache(root, lambda: 1000)
    assert list(root.iterdir()) == []


def test_the_least_recently_played_goes_first_when_over_the_limit(cache):
    for index, song in enumerate(("a", "b", "c")):
        feed(cache, song, 400, last=index)
    # a, b, c = 1200 bytes > 1000: a was the oldest.
    assert not cache.has("a") and cache.has("b") and cache.has("c")
    assert cache.total() == 800
    cache.path("b")                 # b was played now
    feed(cache, "d", 400)
    assert cache.has("b") and cache.has("d") and not cache.has("c")


def test_playing_counts_as_a_use(cache):
    feed(cache, "a", 100, last=1)
    feed(cache, "b", 100, last=2)
    cache.path("a")
    cache.free(1)
    assert cache.has("a") and not cache.has("b")


def test_a_lower_limit_drops_songs(cache):
    feed(cache, "a", 400, last=1)
    feed(cache, "b", 400, last=2)
    cache.limit = lambda: 500
    cache.apply_limit()
    assert not cache.has("a") and cache.has("b")


def test_off_and_what_does_not_fit_are_not_kept(cache):
    cache.limit = lambda: 0
    assert cache.sink("/rest/stream?id=s1", 200, {"Content-Length": "10"}) is None
    cache.limit = lambda: 50
    assert cache.sink("/rest/stream?id=s1", 200, {"Content-Length": "100"}) is None


def test_only_whole_streams_of_the_original_are_kept(cache):
    ok = {"Content-Length": "10"}
    assert cache.sink("/rest/getCoverArt?id=s1", 200, ok) is None
    assert cache.sink("/rest/stream?id=s1&format=opus&maxBitRate=96", 200, ok) is None
    assert cache.sink("/rest/stream?id=s1", 200, {}) is None
    assert cache.sink("/rest/stream?id=s1", 200, ok) is not None


def test_a_download_is_not_kept_twice(tmp_path):
    cache = PlayCache(tmp_path / "plays", lambda: 1000, downloaded=lambda i: i == "s1")
    assert cache.sink("/rest/stream?id=s1", 200, {"Content-Length": "10"}) is None
    feed(cache, "s2")
    cache.forget("s2")
    assert not cache.has("s2") and list(cache.root.glob("*.flac")) == []


def test_a_song_in_a_lower_quality_is_marked_and_not_used_for_better(cache):
    feed(cache, "s1", bitrate=128)
    assert cache.songs["s1"]["bitrate"] == 128
    assert cache.path("s1", 128) is not None and cache.path("s1", 96) is not None
    assert cache.path("s1", 192) is None and cache.path("s1", 0) is None
    assert cache.path("s1") is not None          # offline: any will do
    # A song cached as the original serves every quality, and is not
    # asked for again.
    feed(cache, "s2", bitrate=0)
    assert cache.path("s2", 192) is not None
    assert cache.sink("/rest/stream?id=s2&maxBitRate=96", 200,
                      {"Content-Length": "10"}) is None


def test_two_streams_of_one_song_do_not_break_each_other(cache):
    path, head = "/rest/stream?id=s1", {"Content-Length": "100"}
    first, second = cache.sink(path, 200, head), cache.sink(path, 200, head)
    for sink in (first, second):
        sink.write(b"x" * 100)
    first.finish()
    second.finish()
    assert cache.total() == 100 and cache.path("s1").read_bytes() == b"x" * 100


def test_clear_removes_everything(cache):
    feed(cache, "a")
    feed(cache, "b")
    assert cache.clear() == 200 and cache.total() == 0
    assert list(cache.root.glob("*.flac")) == []


# --- through the proxy and the engine ------------------------------------------

@pytest.fixture
def conn(demo, monkeypatch):
    monkeypatch.setattr(router.network, "current_ssids", lambda: None)
    monkeypatch.setattr(offline.download_network, "metered", lambda monitor=None: False)
    store = settings.Store()
    account = store.load()
    account.remote_url, account.user_name = demo.url, "robin"
    store.save(account)
    c = connection.Connection(store, watch=False)
    c.api.user, c.api.password = "robin", PASSWORD
    done = []
    c.resolve(lambda error: done.append(error))
    run_until(lambda: done, 10)
    assert done == [None]
    return c


@pytest.fixture
def manager(conn):
    m = offline.Offline(conn)
    yield m
    m.close()


@pytest.fixture
def proxy(conn, manager):
    p = MediaProxy(conn.forward, tee=manager.cache_sink)
    p.start()
    yield p
    p.stop()


def stream(conn, proxy, song_id):
    url = proxy.url(conn.api.stream_path(song_id))
    with urllib.request.urlopen(url, timeout=10) as answer:
        return answer.read()


def test_a_song_played_through_the_proxy_is_replayed_from_the_file(
        conn, manager, proxy, demo):
    first = conn.api.album(ALBUM_ID)["song"][0]["id"]
    body = stream(conn, proxy, first)
    assert len(body) == AUDIO_BYTES
    run_until(lambda: manager.cache.has(first), 5)
    assert manager.cache.path(first).read_bytes() == body
    assert manager.playable(first) and not manager.downloaded(first)
    assert manager.uri(first, 0).startswith("file://")
    # The cache is shown in the storage figures, apart from downloads.
    numbers = manager.storage()
    assert numbers["plays"] == AUDIO_BYTES and numbers["downloads"] == 0
    # Online and offline it plays without a second request.
    before = len([r for r in demo.requests if "/rest/stream" in r[1]])
    assert manager.uri(first, 0) is not None
    assert len([r for r in demo.requests if "/rest/stream" in r[1]]) == before


def test_the_limit_and_off_apply_to_the_proxy(conn, manager, proxy):
    songs = [s["id"] for s in conn.api.album(ALBUM_ID)["song"]]
    conn.account.play_cache_mb = 0
    stream(conn, proxy, songs[0])
    time.sleep(0.3)
    assert not manager.cache.has(songs[0])
    # Room for two songs only (the limit is in MB: use the cache's own).
    conn.account.play_cache_mb = 1
    manager.cache.limit = lambda: 2 * AUDIO_BYTES + 10
    for song in songs[:3]:
        stream(conn, proxy, song)
        run_until(lambda s=song: manager.cache.has(s), 5)
    assert manager.cache.total() <= 2 * AUDIO_BYTES + 10
    assert not manager.cache.has(songs[0]) and manager.cache.has(songs[2])


def test_a_song_that_gets_downloaded_leaves_the_cache(conn, manager, proxy):
    album = conn.api.album(ALBUM_ID)
    first = album["song"][0]["id"]
    stream(conn, proxy, first)
    run_until(lambda: manager.cache.has(first), 5)
    manager.download(ALBUM, ALBUM_ID, offline_sync.album(album))
    run_until(lambda: manager.status(ALBUM, ALBUM_ID)[0] == offline.FINISHED, 30)
    assert manager.downloaded(first) and not manager.cache.has(first)
    # And a downloaded song is not cached again.
    stream(conn, proxy, first)
    time.sleep(0.3)
    assert not manager.cache.has(first)


def test_a_full_disk_takes_the_cache_before_anything_else(conn, manager, proxy):
    first = conn.api.album(ALBUM_ID)["song"][0]["id"]
    stream(conn, proxy, first)
    run_until(lambda: manager.cache.has(first), 5)
    from phosh_toolkit.download_queue import Job
    job = Job("x", "songs/x.flac", size=AUDIO_BYTES, missing=AUDIO_BYTES)
    # Plenty of room on this disk: freeing the cache would not help.
    assert not manager.free_cache(job)
    manager.downloader.reserve = 1 << 62
    assert manager.free_cache(job)
    assert not manager.cache.has(first)
    conn.account.free_up_space = False
    stream(conn, proxy, first)
    run_until(lambda: manager.cache.has(first), 5)
    assert not manager.free_cache(job) and manager.cache.has(first)


def test_the_cache_plays_offline(conn, manager, proxy):
    first = conn.api.album(ALBUM_ID)["song"][0]["id"]
    stream(conn, proxy, first)
    run_until(lambda: manager.cache.has(first), 5)
    assert manager.uri(first) is not None
    assert os.path.isfile(manager.cache.path(first))
