"""Uploads of songs only on this phone (docs/uploads.md) without widgets:
the path on the server, the list's state per album, the songs waiting for
the server's scan, the wait for that scan and the server's songs left
out."""
import json

import pytest
from phosh_toolkit.http import HttpError
from phosh_toolkit.uploads import UploadJob

from nauta import upload_scan, uploads
from nauta.api import SubsonicError
from nauta.demo import PASSWORD
from nauta.local_library import build, norm
from nauta.local_online import Online
from nauta.upload_store import Sent


def song(**fields):
    return {"title": "Less", "artist": "Zed", "album": "Zero", "track": 2,
            "discNumber": 1, "suffix": "flac", **fields}


def test_the_path_on_the_server():
    assert uploads.target(song()) == "Zed/Zero/1-02 Less.flac"
    assert uploads.target(song(discNumber=2, track=11), "Various") == \
        "Various/Zero/2-11 Less.flac"
    # Without a track number the title alone.
    assert uploads.target(song(track=0)) == "Zed/Zero/Less.flac"
    # Tags never leave the folder or make a hidden file.
    assert uploads.target(song(title="A/B: C?", album="..", artist="../etc")) == \
        "_etc/Unknown/1-02 A_B_ C_.flac"


def job(name, folder="Zed/Zero", **fields):
    return UploadJob(name, f"/m/{name}.flac", f"{folder}/{name}.flac", 10, **fields)


@pytest.mark.parametrize("fields, state, reason", [
    ([{}, {}], uploads.WORKING, ""),
    ([{"state": "paused"}, {"state": "paused"}], uploads.PAUSE, ""),
    ([{}, {"state": "failed", "error": "exists", "message": "x"}], uploads.FAILING,
     "Another file with this name is on the server"),
    ([{}, {"state": "failed", "error": "server", "message": "Server error 403"}],
     uploads.FAILING, "Server error 403"),
    ([{"error": "network", "message": "No route", "retry_at": 9e9}], uploads.WORKING,
     "No route")])
def test_the_state_of_an_album(fields, state, reason):
    jobs = [job(str(n), **f) for n, f in enumerate(fields)]
    [batch] = uploads.batches(jobs, {"z": "Zed/Zero/z.flac"})
    assert (batch.state, batch.reason) == (state, reason)
    assert (batch.name, batch.artist) == ("Zero", "Zed")
    assert (batch.done, batch.total) == (1, len(jobs) + 1)


def test_the_state_of_the_whole_queue():
    jobs = [job("a", state="running", done=5, total=10), job("b", folder="Q/R")]
    first, second = uploads.batches(jobs, {}, allowed=False)
    assert first.state == second.state == uploads.WAITING
    assert first.fraction == 0.5 and second.fraction == 0
    refused = HttpError("auth", "401")
    assert {b.reason for b in uploads.batches(jobs, {}, True, refused)} == \
        {"The upload folder refused the login"}
    [sent] = uploads.batches([], {"a": "Zed/Zero/a.flac"})
    assert sent.state == uploads.SENT


def test_the_sent_songs_are_kept(tmp_path):
    file = tmp_path / "account" / "uploaded.json"
    sent = Sent(file)
    sent.add("local:1", "A/B/1.flac")
    sent.add("local:2", "A/B/2.flac")
    assert sent.remove(["local:1", "tr-9"]) == {"local:1": "A/B/1.flac"}
    assert Sent(file).songs == {"local:2": "A/B/2.flac"}
    assert Sent(file).ids == {"local:2"}
    for broken in ("{", "[]", '{"songs": []}', '{"songs": {"a": 1}}'):
        file.write_text(broken)
        assert Sent(file).songs == {}
    file.write_text(json.dumps({"songs": {}}))


# --- the server's scan ----------------------------------------------------------

class Scans:
    """A server whose scan status goes through `steps` (scanning,
    lastScan), the last one for good."""

    def __init__(self, *steps, admin=True):
        self.steps, self.admin, self.started = list(steps), admin, 0

    def scan_status(self):
        step = self.steps.pop(0) if len(self.steps) > 1 else self.steps[0]
        return {"scanning": step[0], "lastScan": step[1]}

    def start_scan(self):
        if not self.admin:
            raise SubsonicError("server", "User is not authorized")
        self.started += 1
        self.steps = [(True, "1"), (False, "2")]
        return self.scan_status()


def test_the_servers_own_watcher_is_waited_for():
    server = Scans((False, "1"), (False, "1"), (True, "1"), (True, "1"), (False, "2"))
    waits = []
    assert upload_scan.wait(server, lambda s: waits.append(s))
    assert len(waits) == 4 and server.started == 0
    # A scan that came and went between two looks.
    assert upload_scan.wait(Scans((False, "1"), (False, "2")), lambda s: False)


def test_a_scan_that_runs_already_does_not_count():
    server = Scans((True, "1"), (False, "2"), (False, "2"), (True, "2"), (False, "3"))
    waits = []
    assert upload_scan.wait(server, lambda s: waits.append(s))
    assert len(waits) == 4


def test_without_a_watcher_an_admin_starts_the_scan():
    server, waits = Scans((False, "1")), []
    assert upload_scan.wait(server, lambda s: waits.append(s))
    assert server.started == 1 and sum(waits) >= upload_scan.GRACE
    assert not upload_scan.wait(Scans((False, "1"), admin=False), lambda s: False)


def test_the_wait_ends():
    assert not upload_scan.wait(Scans((False, "1")), lambda s: True)
    assert not upload_scan.wait(Scans((True, "1")), lambda s: False)


def test_the_demo_server_answers_like_navidrome(demo):
    from nauta.api import Subsonic
    api = Subsonic()
    api.base_url, api.user, api.password = demo.url, "robin", PASSWORD
    before = api.scan_status()
    assert before["scanning"] is False
    assert api.start_scan()["lastScan"] != before["lastScan"]
    demo.admin = False
    with pytest.raises(SubsonicError):
        api.start_scan()


# --- what the server lacks --------------------------------------------------------

def entry(**tags):
    return {"size": 1, "mtime": 1, "tags": {"duration": 100, **tags}, "cover": ""}


class Local:
    def __init__(self, index):
        self.songs, self.albums, self.artists, _covers = build(index)
        self.aliases = {}

    def has_songs(self):
        return bool(self.songs)


class Api:
    ALBUM = {"id": "al-1", "name": "Low Tide", "artist": "Harbour Lights"}

    def __init__(self):
        self.calls = []

    def albums(self, kind, size, offset):
        return [] if offset else [self.ALBUM]

    def artist_index(self):
        return [], "", True

    def album(self, album_id):
        self.calls.append(album_id)
        return {**self.ALBUM, "song": [
            {"id": "tr-1", "title": "Swell", "artist": "Harbour Lights",
             "album": "Low Tide", "track": 1, "duration": 101}]}


LOW_TIDE = {"artist": "Harbour Lights", "album": "Low Tide"}


def test_only_songs_the_server_lacks_are_sent():
    local = Local({"/m/1.flac": entry(title="Swell", track=1, **LOW_TIDE),
                   "/m/2.flac": entry(title="Bonus", track=2, **LOW_TIDE),
                   "/m/3.flac": entry(title="Less", artist="Zed", album="Zero")})
    api = Api()
    missing = Online(local).absent(api, list(local.songs.values()))
    assert [s["title"] for s in missing] == ["Bonus", "Less"]
    assert api.calls == ["al-1"]        # nothing for the album only here


def test_a_song_is_looked_for_as_soon_as_the_lists_are_read():
    """An upload waits for this: no page has to be opened."""
    local = Local({"/m/1.flac": entry(title="Swell", track=1, **LOW_TIDE)})
    [song_id] = local.songs
    found = []
    online = Online(local, start=lambda work: work(),
                    pending=lambda: frozenset([song_id]), found=found.append)
    online.overlay(Api())
    assert [{i: s["id"] for i, s in f.items()} for f in found] == [{song_id: "tr-1"}]


def test_a_file_without_tags_is_the_servers_unknown_album():
    assert norm("[Unknown Album]") == norm("[Unknown Artist]") == norm("Unknown")
