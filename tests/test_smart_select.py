"""Choosing the smart downloads and the play history behind them
(docs/smart-downloads.md): pure functions, no server."""
import json

from nauta import smart_select
from nauta.play_history import DAY_MS, KEEP_DAYS, History

NOW = 1_800_000_000_000


def song(song_id, **fields):
    return dict(id=song_id, title=song_id, suffix="flac", size=10, **fields)


def history(**plays):
    """{id: days ago of each play}."""
    return {i: {"song": song(i), "plays": [NOW - d * DAY_MS for d in days]}
            for i, days in plays.items()}


def ids(songs):
    return [s["id"] for s in songs]


def test_recent_and_frequent_plays_win():
    played = history(old_often=[60, 61, 62, 63], new_once=[0], new_twice=[1, 2],
                     month_ago=[30])
    chosen = smart_select.select(played, [], [], set(), 10, NOW)
    assert ids(chosen) == ["new_twice", "new_once", "month_ago", "old_often"]
    # Four plays two months ago count less than one today.
    assert smart_select.weight([NOW - 60 * DAY_MS] * 4, NOW) < 1
    assert smart_select.weight([NOW - 14 * DAY_MS], NOW) == 0.5


def test_server_songs_and_liked_songs_fill_up_the_rest():
    played = history(a=[1])
    server = smart_select.played_songs([
        {"song": [song("b", playCount=3), song("c"), song("a", playCount=9)]},
        {"song": [song("d", playCount=5), song("e", playCount=3)]}])
    assert ids(server) == ["a", "d", "b", "e"]      # ties keep the albums' order
    liked = [song("f", starred="2026-01-01"), song("b")]
    chosen = smart_select.select(played, server, liked, set(), 10, NOW)
    assert ids(chosen) == ["a", "d", "b", "e", "f"]
    assert "starred" not in chosen[-1]
    assert ids(smart_select.select(played, server, liked, set(), 3, NOW)) == \
        ["a", "d", "b"]


def test_songs_the_user_downloaded_are_covered_and_not_counted():
    played = history(a=[0], b=[1], c=[2])
    chosen = smart_select.select(played, [song("d", playCount=1)], [song("e")],
                                 {"a", "d"}, 2, NOW)
    assert ids(chosen) == ["b", "c"]
    assert smart_select.select(played, [], [], set(), 0, NOW) == []


def test_videos_are_not_chosen():
    chosen = smart_select.select({}, [], [song("v", isVideo=True), song("s")],
                                 set(), 5, NOW)
    assert ids(chosen) == ["s"]


def test_least_wanted_gives_way_first():
    order = smart_select.least_wanted(
        ["top", "mid", "low", "queued", "never"],
        done=lambda i: i != "queued",
        last_played=lambda i: {"top": 30, "mid": 10, "low": 10}.get(i, 0))
    # Not on the phone yet, never played here, then the least recently
    # played (the lower ranked among equals).
    assert order == ["queued", "never", "low", "mid", "top"]


def test_history_keeps_ninety_days(tmp_path):
    path = tmp_path / "history.json"
    kept = History(path)
    kept.play(dict(song("a"), starred="x", playCount=3), at=NOW - (KEEP_DAYS + 1) * DAY_MS)
    kept.play(song("b"), at=NOW - DAY_MS)
    kept.play(song("b"), at=NOW)
    kept.prune(NOW)
    assert list(kept.songs) == ["b"]
    assert kept.last_played("b") == NOW and kept.last_played("a") == 0
    kept.save()
    again = History(path)
    assert again.songs["b"]["plays"] == [NOW - DAY_MS, NOW]
    assert again.songs["b"]["song"]["title"] == "b"
    assert "starred" not in json.loads(path.read_text())["songs"]["b"]["song"]


def test_a_broken_history_starts_empty(tmp_path):
    path = tmp_path / "history.json"
    path.write_text("{not json")
    assert History(path).songs == {}
    path.write_text(json.dumps({"songs": {"a": {"song": {}, "plays": "x"}}}))
    assert History(path).songs == {}
