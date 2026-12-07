from nauta_sync.state import LEAD, State, clean_song


def songs(n):
    return [{"id": f"s{i}", "title": f"Song {i}", "duration": 200} for i in range(n)]


def test_clean_song_keeps_only_known_fields():
    song = clean_song({"id": "a", "title": "T", "url": "http://x/stream?p=secret",
                       "duration": 12, "track": True})
    assert song == {"id": "a", "title": "T", "duration": 12}
    assert clean_song({"title": "no id"}) is None


def test_parse_schedules_the_start():
    state = State.parse({"queue": songs(3), "index": 1, "position": 30,
                         "playing": True}, now=100)
    assert (state.index, state.position, state.playing, state.at) == (1, 30, True, 100 + LEAD)
    assert state.position_at(100) == 30
    assert state.position_at(110 + LEAD) == 40


def test_pause_keeps_the_position_and_play_schedules():
    state = State(songs(2), 0, 10, True, at=100)
    assert state.apply("pause", {}, 105)
    assert (state.playing, state.position) == (False, 15)
    assert state.position_at(200) == 15
    assert state.apply("play", {}, 200)
    assert state.at == 200 + LEAD and state.rev == 2


def test_ended_moves_on_once():
    state = State(songs(3), 0, 0, True, at=0)
    assert state.apply("ended", {"index": 0}, 10)
    assert not state.apply("ended", {"index": 0}, 10)
    assert state.index == 1
    state.apply("ended", {"index": 1}, 20)
    state.apply("ended", {"index": 2}, 30)
    assert (state.index, state.playing) == (2, False)


def test_previous_restarts_after_three_seconds():
    state = State(songs(3), 1, 0, True, at=0)
    state.apply("previous", {}, 10)
    assert (state.index, state.position) == (1, 0)
    state.apply("previous", {}, 10 + LEAD + 1)
    assert state.index == 0


def test_queue_edits_keep_the_current_song():
    state = State(songs(4), 2, 0, True, at=0)
    state.apply("add", {"songs": [{"id": "n"}], "next": True}, 1)
    assert state.queue[3]["id"] == "n" and state.index == 2
    state.apply("move", {"index": 0, "to": 3}, 1)
    assert state.queue[state.index]["id"] == "s2"
    state.apply("remove", {"index": 0}, 1)
    assert state.queue[state.index]["id"] == "s2"
    state.apply("remove", {"index": state.index}, 1)
    assert state.queue[state.index]["id"] == "n" and state.playing


def test_add_to_an_empty_queue_plays():
    state = State()
    assert state.apply("add", {"songs": songs(2)}, 5)
    assert (state.index, state.playing, state.at) == (0, True, 5 + LEAD)


def test_bad_arguments_change_nothing():
    state = State(songs(2), 0, 0, False, at=0)
    for action, args in (("jump", {"index": 9}), ("move", {"index": 0, "to": "x"}),
                         ("remove", {"index": -1}), ("unknown", {}),
                         ("add", {"songs": "x"})):
        assert not state.apply(action, args, 1)
    assert state.rev == 0
