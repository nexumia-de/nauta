"""Joining a listening session with its link (docs/connect.md#the-join-link):
the QR code in the Devices dialog, and what opening the link does in
each state of the app. The sync service is the real one; no
camera takes part. Needs a display."""
import pytest
from gi.repository import Gio

from conftest import run_until
from test_sync_ui import (find_widget, legion, pause, play_album,  # noqa: F401
                          sync, window)

from nauta.qr_view import QrView
from nauta.sync import join
from nauta.sync.devices import DevicesDialog
from nauta.sync.join_link import code_in, link_for

pytestmark = pytest.mark.usefixtures("quiet")


@pytest.mark.parametrize("uri, code", [
    ("nauta://join/ABC234", "ABC234"),
    ("NAUTA://JOIN/abc234/", "ABC234"),
    ("nauta://join/ABC23", None),
    ("nauta://join/ABC2345", None),
    ("nauta://join/ABC10O", None),          # letters no code has
    ("nauta://join/", None),
    ("nauta://play/ABC234", None),
    ("https://join/ABC234", None),
    ("nauta://[join/ABC234", None),
])
def test_the_code_in_a_link(uri, code):
    assert code_in(uri) == code


def start_session(device):
    """The device hosts a session; returns its code and the requests."""
    play_album(device)
    asked = []
    device.link.connect("request", lambda l, request, name, user: asked.append(request))
    device.link.start(device.follower.own_state())
    run_until(lambda: device.link.group, 10)
    return device.link.group["code"], asked


def test_the_session_shows_its_link_as_a_qr_code(window):  # noqa: F811
    code, _ = start_session(window)
    dialog = DevicesDialog(window)
    assert find_widget(dialog.page, QrView).text == link_for(code)
    dialog.force_close()


def test_a_link_asks_here_and_then_the_host(window, legion):  # noqa: F811
    code, asked = start_session(legion)
    window.join_links.open(link_for(code))
    dialog = window.get_visible_dialog()
    assert f"{code[:3]} {code[3:]}" in dialog.get_body()
    pause(0.5)
    assert not asked                # any web page can open a link
    dialog.emit("response", "join")
    run_until(lambda: asked, 10)
    assert window.link.group is None        # the host has not answered
    legion.link.answer(asked[0], True)
    run_until(lambda: window.link.role == "player", 10)
    assert window.link.group["code"] == code

    # The same link again: in it already.
    window.join_links.open(link_for(code))
    run_until(lambda: isinstance(window.get_visible_dialog(), DevicesDialog), 5)
    window.get_visible_dialog().force_close()


def test_the_running_app_opens_the_link(app, window, monkeypatch):  # noqa: F811
    monkeypatch.setattr(app, "get_windows", lambda: [window])
    app.open([Gio.File.new_for_uri("nauta://join/ABC234")], "")
    run_until(lambda: window.join_links.dialog is not None, 5)
    window.join_links.dialog.force_close()


def test_cancel_and_a_second_scan_join_nothing(window, monkeypatch):  # noqa: F811
    joined = []
    monkeypatch.setattr(window.link, "join", joined.append)
    window.join_links.open("nauta://join/ABC234")
    window.join_links.open("nauta://join/DEF567")
    assert "DEF 567" in window.join_links.dialog.get_body()
    window.join_links.dialog.emit("response", "cancel")
    assert joined == [] and window.join_links.dialog is None


def test_a_link_that_starts_the_app_waits_for_the_service(window, legion):  # noqa: F811
    code, asked = start_session(legion)
    window.link._stop()             # as right after the start
    window.join_links.open(link_for(code))
    window.join_links.dialog.emit("response", "join")
    pause(0.3)
    assert not asked
    window.link.reconnect()
    run_until(lambda: asked, 10)


def test_waiting_ends_with_a_message(window, monkeypatch):  # noqa: F811
    monkeypatch.setattr(join, "WAIT", 0)
    joined = []
    monkeypatch.setattr(window.link, "join", joined.append)
    window.link._stop()
    window.link.problem = "Connection lost"
    window.join_links.open("nauta://join/ABC234")
    window.join_links.dialog.emit("response", "join")
    run_until(lambda: "Can't join: Connection lost" in window.toasts_seen, 5)
    window.link.reconnect()
    run_until(lambda: window.link.signed_in, 10)
    assert joined == []


def test_the_next_account_does_not_join(window, monkeypatch):  # noqa: F811
    joined = []
    monkeypatch.setattr(window.link, "join", joined.append)
    window.link._stop()
    window.join_links.open("nauta://join/ABC234")
    window.join_links.dialog.emit("response", "join")
    window.connection.sign_out()
    window.link.reconnect()
    assert window.join_links._code is None and joined == []


def test_a_link_that_cant_join_says_why(window):  # noqa: F811
    window.join_links.open("nauta://play/ABC234")
    assert window.toasts_seen[-1] == "Jukebox can't open this link"
    window.set_offline_mode(True)
    window.join_links.open("nauta://join/ABC234")
    assert window.toasts_seen[-1] == "Turn off Offline Mode to join"
    window.connection.sign_out()
    window.join_links.open("nauta://join/ABC234")
    assert window.toasts_seen[-1] == "Sign in to your music server to join"
    assert window.join_links.dialog is None


def test_without_a_sync_service_the_devices_dialog_offers_it(window):  # noqa: F811
    window.link.forget()
    window.join_links.open("nauta://join/ABC234")
    assert isinstance(window.get_visible_dialog(), DevicesDialog)
    window.get_visible_dialog().force_close()
