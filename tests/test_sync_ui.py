"""Playing on another device and listening together, end to end
(docs/connect.md): the real sync service (server/nauta_sync) in a
thread with the demo's made-up devices, this window as "Robin's Phone"
and a second device with its own link, follower and real GStreamer
player. Needs a display."""
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from conftest import run_until

if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
    pytest.skip("needs a display", allow_module_level=True)

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk  # noqa: E402
from phosh_toolkit import router  # noqa: E402
from phosh_toolkit.http import Client, origin  # noqa: E402
from phosh_toolkit.proxy import MediaProxy  # noqa: E402

from nauta import connection, keyring, settings, sleep  # noqa: E402
from nauta.demo import PASSWORD  # noqa: E402
from nauta.demo_sync import DemoSync  # noqa: E402
from nauta.player import Player  # noqa: E402
from nauta.player_bar import where  # noqa: E402
from nauta.resume import QueueMemory  # noqa: E402
from nauta.sync.clock import Clock  # noqa: E402
from nauta.sync.follower import MAX_QUEUE, Follower, shared  # noqa: E402
from nauta.sync.link import Link  # noqa: E402
from nauta.sync.socket import Socket  # noqa: E402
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
    win.follower.toast = win.toasts_seen.append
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


def pause(seconds):
    """Let the main loop run for a while."""
    until = time.monotonic() + seconds
    run_until(lambda: time.monotonic() >= until, seconds + 5)


def find_widget(widget, kind):
    if isinstance(widget, kind):
        return widget
    child = widget.get_first_child()
    while child is not None:
        found = find_widget(child, kind)
        if found is not None:
            return found
        child = child.get_next_sibling()
    return None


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


def test_now_playing_says_where_and_opens_devices(window, legion):
    """#94: the page has the player bar's line and its Devices button."""
    from nauta.sync.devices import DevicesDialog
    play_album(window)
    window.show_now_playing()
    page = window.nav.get_visible_page()
    assert not page.where.get_visible() and page.devices.get_visible()
    for button in (page.devices, page.like):      # touch targets (44×44 px)
        for way in (Gtk.Orientation.HORIZONTAL, Gtk.Orientation.VERTICAL):
            assert button.measure(way, -1)[0] >= 44
    window.link.transfer(device_id(window.link, "Legion Go Real"),
                         window.follower.own_state())
    run_until(lambda: page.where.get_visible(), 10)
    assert page.where.get_label() == "Playing on Legion Go Real"
    page.devices.emit("clicked")
    dialog = window.get_visible_dialog()
    assert isinstance(dialog, DevicesDialog)
    dialog.force_close()

    window.link.transfer(window.link.device_id)
    run_until(lambda: not page.where.get_visible(), 10)
    window.link.leave()
    run_until(lambda: window.link.group is None, 10)
    window.link.start(window.follower.own_state())
    run_until(lambda: page.where.get_label() == "Listening together · 3", 10)
    assert page.where.get_visible()


def test_now_playing_without_a_sync_service_has_no_devices(window):
    play_album(window)
    window.show_now_playing()
    page = window.nav.get_visible_page()
    window.link.account.remote_url = window.link.account.local_url = ""
    window.link.emit("changed")
    assert not window.link.configured
    assert not page.devices.get_visible() and not page.where.get_visible()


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
    run_until(lambda: not conn.starting)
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


# --- the review of #93 after the merge with v0.6.0 -----------------------

LOCAL = {"id": "local:abc", "title": "Demo Tape", "path": "/home/robin/Music/demo.mp3"}


def test_songs_only_on_this_device_are_not_shared():
    songs = [{"id": "a"}, LOCAL, {"id": "b"}, {"id": "c"}]
    assert shared(songs, 2) == ([{"id": "a"}, {"id": "b"}, {"id": "c"}], 1)
    assert shared(songs, 1) == ([{"id": "a"}, {"id": "b"}, {"id": "c"}], 1)
    assert shared([LOCAL], 0) == ([], -1)


def test_a_queue_too_long_is_cut_around_the_song():
    songs = [{"id": str(i)} for i in range(5000)]
    queue, index = shared(songs, 3000)
    assert len(queue) == MAX_QUEUE and queue[index]["id"] == "3000"
    queue, index = shared(songs, 4999)
    assert len(queue) == MAX_QUEUE and queue[index]["id"] == "4999"


def test_a_handed_over_queue_leaves_local_songs_here(window, legion):
    songs = play_album(window)
    window.player.play_next([LOCAL])
    window.link.transfer(device_id(window.link, "Legion Go Real"),
                         window.follower.own_state())
    run_until(lambda: legion.player.song is not None, 10)
    assert [s["id"] for s in legion.player.queue] == [s["id"] for s in songs]
    assert legion.player.song["id"] == songs[1]["id"]
    assert "Songs that are only on this device can't be shared" in window.toasts_seen


def test_another_user_signs_in_with_their_own_credentials(window):
    assert window.link._token
    window.connection.sign_out()
    window.link.reconnect()
    assert window.link._token is None


def test_a_token_goes_only_to_the_service_that_gave_it(window):
    link = window.link
    link.socket.connect = lambda url, http: None
    link._open(link.account.remote_url)
    assert link._token
    link._open("https://other.example.org")
    assert link._token is None


def test_signing_out_as_a_remote_leaves_no_queue(window, legion):
    play_album(window)
    window.link.transfer(device_id(window.link, "Legion Go Real"),
                         window.follower.own_state())
    run_until(lambda: window.link.role == "remote", 10)
    window.player.clear()
    window.connection.sign_out()
    window.show_setup()
    assert window.player.queue == [] and window.player.remote is None


def test_the_handshake_follows_no_redirect(demo):
    """A proxy's login page must not get the certificate or the login."""
    hits = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            hits.append((self.path, self.headers.get("Authorization")))
            self.send_response(302)
            self.send_header("Location", f"http://localhost:{self.server.server_port}/login")
            self.send_header("Content-Length", "0")
            self.end_headers()
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}"
    http = Client("test")
    http.proxy_auth = {origin(url): "Basic secret"}
    closed = []
    socket = Socket(lambda text: None, closed.append)
    socket.connect(f"{url}/ws", http)
    run_until(lambda: closed, 10)
    server.shutdown()
    assert hits == [("/ws", "Basic secret")]


def test_shuffle_and_repeat_stay_with_the_group(window, legion):
    songs = play_album(window)
    window.link.transfer(device_id(window.link, "Legion Go Real"),
                         window.follower.own_state())
    run_until(lambda: window.link.role == "remote", 10)
    window.player.set_shuffle(True)
    window.player.cycle_repeat()
    assert [s["id"] for s in window.player.queue] == [s["id"] for s in songs]
    assert not window.player.shuffled and window.player.repeat == "off"
    # Clear Next Up can still be undone.
    upcoming = [s["id"] for s in window.player.upcoming]
    removed = window.player.clear_upcoming()
    run_until(lambda: not window.player.upcoming, 10)
    window.player.play_next(removed)
    run_until(lambda: [s["id"] for s in window.player.upcoming] == upcoming, 10)


def test_shuffling_an_album_starts_with_any_song(window, legion, monkeypatch):
    songs = play_album(window)
    window.link.transfer(device_id(window.link, "Legion Go Real"),
                         window.follower.own_state())
    run_until(lambda: window.link.role == "remote", 10)
    monkeypatch.setattr("nauta.sync.follower.random.shuffle", lambda s: s.reverse())
    window.player.play(songs, shuffle=True)
    run_until(lambda: window.player.song["id"] == songs[-1]["id"], 10)


def test_adding_a_song_is_no_new_song(window):
    """The sleep timer's "End of Song" and Now Playing wait for that."""
    songs = play_album(window)
    window.link.start(window.follower.own_state())
    run_until(lambda: window.link.role == "player", 10)
    window.sleep_timer.start(sleep.END_OF_SONG)
    window.player.add([songs[0]])
    run_until(lambda: len(window.player.queue) == len(songs) + 1, 10)
    assert window.sleep_timer.active and window.player.playing


def test_a_guests_own_queue_is_saved(window, legion):
    songs = play_album(window)
    window.link.start(window.follower.own_state())
    run_until(lambda: window.link.group, 10)
    legion.player.play([songs[0]])
    asked = []
    window.link.connect("request", lambda l, request, name, user: asked.append(request))
    legion.link.join(window.link.group["code"])
    run_until(lambda: asked, 10)
    window.link.answer(asked[0], True)
    run_until(lambda: legion.link.role == "player", 10)
    memory = QueueMemory(legion.player)
    memory.save()
    saved = memory.store.load()
    assert [s["id"] for s in saved.songs] == [songs[0]["id"]] and saved.index == 0
    memory.close()
    # Gone too long: the own queue is back at the next connection.
    legion.link._on_closed("")
    assert len(legion.player.queue) == len(songs)
    legion.link._on_welcome({"token": "t", "user": "robin"})
    legion.link._on_devices({"devices": [{"id": legion.link.device_id, "group": None}]})
    assert [s["id"] for s in legion.player.queue] == [songs[0]["id"]]
    assert legion.player.set_aside is None


def test_a_song_that_cant_play_is_said_once(window, legion, monkeypatch):
    songs = play_album(window)
    monkeypatch.setattr(legion.player, "available", lambda song: song["id"] != songs[1]["id"])
    said = []
    monkeypatch.setattr(legion.link, "unavailable", lambda song, send=legion.link.unavailable:
                        (said.append(song), send(song)))
    window.link.transfer(device_id(window.link, "Legion Go Real"),
                         window.follower.own_state())
    run_until(lambda: "Legion Go Real can't play this song" in window.toasts_seen, 10)
    assert not window.player.playing
    pause(0.5)
    assert said == [songs[1]["id"]]
    window.player.next()
    window.player.toggle()
    run_until(lambda: legion.player.media is not None
              and legion.player.media.get_playing(), 15)


def test_a_failed_stream_is_reported(window, legion):
    play_album(window)
    window.link.transfer(device_id(window.link, "Legion Go Real"),
                         window.follower.own_state())
    run_until(lambda: legion.player.playing, 20)
    song = legion.player.song["id"]
    legion.player._release()
    legion.player.emit("error", "Stream failed")
    run_until(lambda: not window.player.playing, 10)
    member = next(m for m in window.link.group["members"] if m["role"] == "player")
    assert member["unavailable"] == song and legion.player.media is None


def test_reconnecting_keeps_one_row_of_pings(window):
    link = window.link
    sent = []
    link._send = lambda **message: sent.append(message)
    for _ in range(4):
        link._on_welcome({"token": "t", "user": "robin"})
    sent.clear()
    pause(0.8)
    assert len(sent) <= 2, sent


def test_typing_a_code_survives_news_from_other_devices(window):
    from nauta.sync.devices import DevicesDialog
    run_until(lambda: len(window.link.others()) >= 2, 10)
    dialog = DevicesDialog(window)
    entry = find_widget(dialog.page, Adw.EntryRow)
    entry.set_text("ABC")
    devices = [dict(d, status={"playing": True, "title": "New Song"})
               for d in window.link.devices]
    window.link._on_devices({"devices": devices})
    assert find_widget(dialog.page, Adw.EntryRow) is entry and entry.get_text() == "ABC"
    assert any(r.get_subtitle() == "Playing New Song" for r in dialog._rows)
    dialog.force_close()


def test_the_volume_slider_stays_while_it_moves(window, legion):
    from nauta.sync.devices import DevicesDialog
    play_album(window)
    window.link.transfer(device_id(window.link, "Legion Go Real"),
                         window.follower.own_state())
    run_until(lambda: window.link.role == "remote" and legion.player.playing, 20)
    dialog = DevicesDialog(window)
    scale = dialog._volume
    scale.set_value(0.6)
    scale.set_value(0.4)
    run_until(lambda: legion.player.volume == 0.4, 10)
    pause(0.3)
    assert dialog._volume is scale and scale.get_value() == pytest.approx(0.4)
    dialog.force_close()

    # Turned down by a remote and alone again: its own dialog turns it up.
    window.link.transfer(window.link.device_id)
    run_until(lambda: window.player.remote is None, 10)
    window.player.set_volume(0.3)
    dialog = DevicesDialog(window)
    dialog._volume.set_value(1.0)
    assert window.player.volume == 1.0
    dialog.force_close()


def test_a_hidden_window_in_a_group_stays(window, monkeypatch):
    play_album(window)
    window.link.start(window.follower.own_state())
    run_until(lambda: window.link.group, 10)
    quits = []
    monkeypatch.setattr(window, "quit_app", lambda: quits.append(1))
    window._held = True
    window.set_visible(False)
    window.player._release()
    window.player.emit("state-changed")
    window._held = False
    assert not quits
