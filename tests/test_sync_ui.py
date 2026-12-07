"""Playing on another device and listening together, end to end
(docs/connect.md): the real sync service (server/nauta_sync) in a
thread with the demo's made-up devices, this window as "Robin's Phone"
and a second device with its own link, follower and real GStreamer
player. Needs a display."""
import os

import pytest

from conftest import run_until

if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
    pytest.skip("needs a display", allow_module_level=True)

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
from phosh_toolkit import router  # noqa: E402
from phosh_toolkit.http import origin  # noqa: E402
from phosh_toolkit.proxy import MediaProxy  # noqa: E402

from nauta import connection, keyring, settings  # noqa: E402
from nauta.demo import PASSWORD  # noqa: E402
from nauta.demo_sync import DemoSync  # noqa: E402
from nauta.player import Player  # noqa: E402
from nauta.player_bar import where  # noqa: E402
from nauta.sync.clock import Clock  # noqa: E402
from nauta.sync.follower import Follower  # noqa: E402
from nauta.sync.link import Link  # noqa: E402
from test_library_ui import ALBUM  # noqa: E402

pytestmark = pytest.mark.usefixtures("quiet")


@pytest.fixture
def sync(demo):
    return DemoSync(demo.url, "robin")


def signed_in(demo, tmp_path, name):
    store = settings.Store(tmp_path / f"{name}-account.json")
    account = store.load()
    account.remote_url, account.user_name = demo.url, "robin"
    store.save(account)
    keyring.store(keyring.PASSWORD, PASSWORD)
    return connection.Connection(store, watch=False)


def make_link(conn, sync, tmp_path, name):
    store = settings.SyncStore(tmp_path / f"{name}-sync.json")
    account = store.load()
    account.remote_url, account.device_name = sync.url, name
    store.save(account)
    return Link(conn, store, watch=False)


class Device:
    """A second Jukebox without a window: link, follower, player."""

    def __init__(self, demo, sync, tmp_path, name):
        self.connection = signed_in(demo, tmp_path, name)
        self.proxy = MediaProxy(self.connection.forward)
        self.player = Player(self.connection, self.proxy)
        self.link = make_link(self.connection, sync, tmp_path, name)
        self.toasts = []
        self.follower = Follower(self.player, self.link, self.toasts.append)
        self.link.reconnect()
        run_until(lambda: self.link.signed_in, 10)

    def close(self):
        self.link.close()
        self.player.clear()
        self.proxy.stop()


@pytest.fixture
def window(app, demo, sync, tmp_path, monkeypatch):
    from nauta.window import Window
    monkeypatch.setattr(router.network, "current_ssids", lambda: None)
    conn = signed_in(demo, tmp_path, "phone")
    win = Window(app, conn, link=make_link(conn, sync, tmp_path, "Robin's Phone"))
    win.toasts_seen = []
    monkeypatch.setattr(win, "toast", win.toasts_seen.append)
    win.present()
    run_until(lambda: win.link.signed_in, 10)
    yield win
    win.player.clear()
    win.sleep_timer.cancel()
    win.destroy()


@pytest.fixture
def legion(demo, sync, tmp_path):
    device = Device(demo, sync, tmp_path, "Legion Go Real")
    yield device
    device.close()


def play_album(window):
    result = {}
    window.connection.call(window.connection.api.album,
                           lambda album, error: result.update(album=album), ALBUM)
    run_until(lambda: "album" in result, 10)
    window.player.play(result["album"]["song"], start=1)
    run_until(lambda: window.player.playing, 15)
    return result["album"]["song"]


def device_id(link, name):
    run_until(lambda: any(d.get("name") == name for d in link.others()), 10)
    return next(d["id"] for d in link.others() if d.get("name") == name)


def test_the_devices_of_the_account_are_listed(window):
    from nauta.sync.devices import DevicesDialog
    run_until(lambda: {"Legion Go", "Desktop"} <=
              {d.get("name") for d in window.link.others()}, 10)
    names = {d.get("name") for d in window.link.others()}
    assert "Sam's Phone" not in names     # another user's
    dialog = DevicesDialog(window)
    titles = [g.get_title() for g in dialog._groups]
    assert titles == ["Play On", "Listen Together"]
    dialog.force_close()
    assert window.bar.devices.get_visible()


def test_hand_over_remote_control_and_take_back(window, legion):
    songs = play_album(window)
    window.player.seek(5)
    target = device_id(window.link, "Legion Go Real")
    window.link.transfer(target, window.follower.own_state())

    # The other device plays the same song from about the same place; the
    # phone stops and shows where it plays.
    run_until(lambda: legion.player.playing and legion.player.media.is_prepared(), 20)
    assert legion.player.song["id"] == songs[1]["id"]
    assert window.player.media is None
    assert window.player.playing and window.player.song["id"] == songs[1]["id"]
    assert where(window.link) == "Playing on Legion Go Real"
    assert window.bar.where.get_visible()
    run_until(lambda: abs(legion.player.media.position_now() / 1e6
                          - window.player.position) < 0.5, 10)

    # The phone is the remote: pause, next, volume.
    window.player.toggle()
    run_until(lambda: not legion.player.media.get_playing(), 10)
    assert not window.player.playing
    window.player.next()
    run_until(lambda: legion.player.song["id"] == songs[2]["id"], 10)
    window.link.set_volume(target, 0.5)
    run_until(lambda: legion.player.volume == 0.5, 10)

    # "This Device" takes it back.
    window.player.toggle()
    run_until(lambda: legion.player.media is not None and legion.player.media.get_playing(), 10)
    window.link.transfer(window.link.device_id)
    run_until(lambda: window.player.media is not None and window.player.media.get_playing(), 20)
    run_until(lambda: legion.player.media is None, 10)
    assert window.player.remote is None and legion.player.remote is None
    assert window.player.song["id"] == songs[2]["id"]
    assert where(window.link) == ""


def test_a_remote_of_a_device_that_plays_alone(window, legion):
    songs = play_album(legion_as_window(legion))
    window.player.clear()
    window.link.control(device_id(window.link, "Legion Go Real"))
    run_until(lambda: window.link.role == "remote", 10)
    assert window.player.song["id"] == songs[1]["id"]
    assert legion.player.playing


def legion_as_window(device):
    """play_album() for a device without a window."""
    class Shim:
        connection = device.connection
        player = device.player
    return Shim


def test_listen_together(window, legion):
    songs = play_album(window)
    window.link.start(window.follower.own_state())
    # The demo's guests of other users join at once.
    run_until(lambda: where(window.link) == "Listening together · 3", 10)
    code = window.link.group["code"]
    assert len(code) == 6

    # The Legion Go asks with the code; the host lets it in.
    asked = []
    window.link.connect("request", lambda l, request, name, user: asked.append(request))
    legion.player.play([songs[0]])
    legion.link.join(code.lower())
    run_until(lambda: asked, 10)
    window.link.answer(asked[0], True)
    run_until(lambda: legion.link.role == "player", 10)
    run_until(lambda: legion.player.media is not None
              and legion.player.media.get_playing()
              and legion.player.media.is_prepared(), 20)
    assert legion.player.song["id"] == window.player.song["id"]
    # Both play the same place (drift is corrected above 80 ms; a
    # correction may take a few seconds).
    run_until(lambda: abs(legion.player.media.position_now()
                          - window.player.media.position_now()) / 1e6 < 0.3, 15)

    # A guest adds songs; removing is for the host.
    legion.player.add([songs[3]])
    run_until(lambda: window.player.queue[-1]["id"] == songs[3]["id"], 10)
    notices = []
    legion.link.connect("notice", lambda l, message: notices.append(message))
    legion.player.remove(0)
    run_until(lambda: notices, 10)
    assert notices == ["Only the host can do that"]

    # Leaving goes on with the own queue as before.
    legion.link.leave()
    run_until(lambda: legion.link.group is None, 10)
    assert [s["id"] for s in legion.player.queue] == [songs[0]["id"]]
    assert legion.player.media is None
    run_until(lambda: where(window.link) == "Listening together · 3", 10)

    # The host ends it and keeps the shared queue playing.
    window.link.leave()
    run_until(lambda: window.link.group is None, 10)
    assert window.player.remote is None
    assert window.player.queue[-1]["id"] == songs[3]["id"]
    assert window.player.media is not None and window.player.media.get_playing()


def test_clock_takes_the_shortest_round_trip():
    now = [100.0]
    clock = Clock(lambda: now[0])
    clock.add(sent=100.0, server=200.5, received=101.0)     # 1 s round trip
    clock.add(sent=101.0, server=201.05, received=101.1)    # 0.1 s
    assert clock.round_trip == pytest.approx(0.1)
    assert clock.offset == pytest.approx(201.05 + 0.05 - 101.1)
    clock.add(sent=102.0, server=999, received=103.0)       # slow, ignored
    assert clock.offset == pytest.approx(100.0)


def test_proxy_login_goes_only_to_the_remote_address(demo, tmp_path):
    conn = signed_in(demo, tmp_path, "phone")
    conn.proxy_credentials.set(conn.account.remote_url, "proxy-user", "secret")
    store = settings.SyncStore(tmp_path / "sync.json")
    account = store.load()
    account.remote_url = "https://sync.example.org"
    account.local_url = "http://192.168.1.2:8080"
    store.save(account)
    link = Link(conn, store, watch=False)
    link.load_login()
    assert list(link.http.proxy_auth) == [origin("https://sync.example.org")]


def test_a_slow_stream_starts_where_the_group_is(window, legion, demo, monkeypatch):
    """The stream on the device that takes over is ready only after the
    scheduled start: it starts at the group's place, not from 0."""
    play_album(window)
    run_until(lambda: window.player.media.is_seekable(), 10)
    window.player.seek(10)
    audio = demo.audio

    def slow(song_id):
        import time
        time.sleep(1.5)
        return audio(song_id)
    monkeypatch.setattr(demo, "audio", slow)
    window.link.transfer(device_id(window.link, "Legion Go Real"),
                         window.follower.own_state())
    seen = []

    def heard():
        media = legion.player.media
        if media is not None and media.get_playing() and media.is_prepared():
            seen.append(media.position_now() / 1e6)
        return len(seen) >= 3
    run_until(heard, 20)
    assert seen[0] >= 9, seen
