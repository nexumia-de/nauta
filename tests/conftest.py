"""Shared fixtures: the demo Navidrome stand-in, optionally behind mutual
TLS with certificates made by openssl for each test session
(phosh_toolkit.testing)."""
import faulthandler
import os
import sys
from pathlib import Path

import pytest

# The shared package from the sibling checkout (scripts/check.sh fetches
# the commit the Flatpak manifest pins and sets PYTHONPATH, which therefore
# comes first: the sibling is only the fallback).
sys.path.append(str(Path(__file__).resolve().parents[2] / "phosh-toolkit" / "lib"))
os.environ["NAUTA_KEYRING"] = "memory"

from gi.repository import Gio  # noqa: E402
from phosh_toolkit.testing import P12_PASSWORD, make_pki, run_until  # noqa: E402,F401

from nauta.demo import DemoMeTube, DemoServer, DemoYouTubeMusic  # noqa: E402

DEMO = Path(__file__).resolve().parent / "data" / "demo"


@pytest.hookimpl(trylast=True)
def pytest_configure(config):
    """A crash prints the stack of the thread that crashed. pytest's own
    setting, made just before, prints all threads, newest first, and
    Python stops after 100: in a whole run the main thread, the oldest,
    was missing (#253). faulthandler_timeout still prints them all."""
    # A copy: pytest puts a file in the place of stderr during a test.
    faulthandler.enable(file=os.dup(sys.__stderr__.fileno()), all_threads=False)


@pytest.fixture(autouse=True)
def xdg(tmp_path, monkeypatch):
    for name in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME"):
        monkeypatch.setenv(name, str(tmp_path / name.lower()))
    from nauta import keyring
    keyring.KEYRING.forget_memory()
    keyring.DOWNLOADS.forget_memory()


@pytest.fixture(autouse=True)
def no_home_music(monkeypatch):
    """The tests never scan the real ~/Music (docs/local-music.md)."""
    monkeypatch.setattr("phosh_toolkit.folders.default_path", lambda name: None)


@pytest.fixture(autouse=True)
def no_musicbrainz(monkeypatch):
    """Tests never ask the real MusicBrainz or Cover Art Archive: a
    window made without the demo stand-in (an artist page in test_ui.py)
    gets an address where nothing listens, as offline."""
    from nauta import musicbrainz
    monkeypatch.setattr(musicbrainz, "BASE_URL", "http://127.0.0.1:9/ws/2")
    monkeypatch.setattr(musicbrainz, "COVER_URL", "http://127.0.0.1:9")


@pytest.fixture
def demo():
    server = DemoServer(DEMO).start()
    yield server
    server.stop()


@pytest.fixture(scope="session")
def pki(tmp_path_factory):
    return make_pki(tmp_path_factory.mktemp("pki"))


@pytest.fixture
def mtls_demo(pki):
    server = DemoServer(DEMO, tls=(pki / "server.pem", pki / "server.key",
                                   pki / "ca.pem")).start()
    yield server
    server.stop()


@pytest.fixture
def trust(pki):
    """A Gio.TlsDatabase that trusts the test CA."""
    return Gio.TlsFileDatabase.new(str(pki / "ca.pem"))


@pytest.fixture
def metube():
    server = DemoMeTube(DEMO).start()
    yield server
    server.stop()


@pytest.fixture
def mtls_metube(pki):
    server = DemoMeTube(DEMO, tls=(pki / "server.pem", pki / "server.key",
                                   pki / "ca.pem")).start()
    yield server
    server.stop()


@pytest.fixture
def youtube_music():
    server = DemoYouTubeMusic(DEMO).start()
    yield server
    server.stop()


# --- UI tests (need a display) ------------------------------------------

@pytest.fixture(scope="session")
def app():
    """One application for all UI tests: a second one with the same id
    can't register on the session bus."""
    from gi.repository import Adw, Gtk

    from nauta.main import Application
    application = Application()
    application.register(None)
    Adw.init()
    # No animations: a spinner redrawing all the time keeps GTK's frame
    # source ready on slow software rendering (CI's xvfb), and the idle
    # callbacks that deliver worker results then never run.
    Gtk.Settings.get_default().props.gtk_enable_animations = False
    yield application


@pytest.fixture
def quiet(monkeypatch):
    """No sound card in CI: a clocked fakesink instead."""
    import gi
    gi.require_version("Gst", "1.0")
    from gi.repository import Gst
    from phosh_toolkit.media import Media

    from nauta import player

    def media(url, video=False):
        m = Media(url, video=False)
        sink = Gst.ElementFactory.make("fakesink", None)
        sink.props.sync = True
        m.pipeline.props.audio_sink = sink
        return m
    monkeypatch.setattr(player, "Media", media)


def visible(window):
    return window.nav.get_visible_page()


@pytest.fixture
def slow_frames():
    """A window that redraws on every frame and takes longer than a 60 Hz
    frame to draw, like a spinner on a busy phone or under software
    rendering in CI. A callback posted as an idle source never runs while
    it is shown (#98)."""
    import time

    import gi
    gi.require_version("Gtk", "4.0")
    from gi.repository import Gtk

    class SlowFrames(Gtk.Widget):
        def do_snapshot(self, snapshot):
            time.sleep(0.03)

    widget = SlowFrames(vexpand=True)
    widget.add_tick_callback(lambda w, clock: w.queue_draw() or True)
    window = Gtk.Window(default_width=360, default_height=720, child=widget)
    window.present()
    run_until(window.get_mapped)
    clock = window.get_frame_clock()
    frames = clock.get_frame_counter()
    run_until(lambda: clock.get_frame_counter() > frames + 3)
    yield window
    window.destroy()
