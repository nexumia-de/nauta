"""What's New after an update (docs/release-channels.md): the toast on the
first start of a newer version, none in the demo, the dialog and the
notes in About. Needs a display."""
import json
import os

import pytest

if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
    pytest.skip("needs a display", allow_module_level=True)

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio  # noqa: E402
from phosh_toolkit import release_notes, whats_new  # noqa: E402

from nauta.main import SOURCE_METAINFO  # noqa: E402

pytestmark = pytest.mark.usefixtures("quiet")


@pytest.fixture
def start(app, tmp_path, monkeypatch):
    """start() is a start of the app, with `link` by a join link: its window
    is presented with the last version read from the file anew. Returns the
    toasts so far."""
    toasts = []
    monkeypatch.setattr(Adw.ToastOverlay, "add_toast",
                        lambda self, toast: toasts.append(toast))
    monkeypatch.delenv("NAUTA_DEMO", raising=False)
    before = set(app.get_windows())

    def run(link=None):
        monkeypatch.setattr(app, "whats_new", whats_new.WhatsNew(
            SOURCE_METAINFO, tmp_path / "whats-new.json"))
        if link:
            app.do_open([Gio.File.new_for_uri(link)], 1, "")
        else:
            app.do_activate()
        return toasts
    yield run
    for window in set(app.get_windows()) - before:
        window.destroy()


def updated_from(tmp_path, version):
    (tmp_path / "whats-new.json").write_text(
        json.dumps({"version": 1, "account": {"version": version, "entries": []}}))


def test_one_toast_after_an_update(app, start, tmp_path):
    updated_from(tmp_path, "0.1.0")
    toast, = start()
    newest = release_notes.releases(SOURCE_METAINFO)[0]
    assert toast.get_title() == f"Updated to {newest.name}"
    assert toast.get_action_name() == "app.whats-new"
    assert "0.1.0" not in [r.version for r in app.whats_new.shown()]
    app.do_activate()                   # the running app, opened again
    assert len(start()) == 1            # the second start


def test_a_join_link_leaves_the_toast_to_the_next_start(start, tmp_path):
    updated_from(tmp_path, "0.1.0")
    toast, = start("nauta://join/no-code")
    assert toast.get_title().endswith("open this link")
    assert [t.get_action_name() for t in start()] == [None, "app.whats-new"]


def test_no_toast_on_a_fresh_install(start):
    assert start() == []


def test_no_toast_in_the_demo(start, tmp_path, monkeypatch):
    updated_from(tmp_path, "0.1.0")
    monkeypatch.setenv("NAUTA_DEMO", "1")
    assert start() == []


def test_about_has_the_newest_release_notes(app, monkeypatch):
    shown = []
    monkeypatch.setattr(Adw.AboutDialog, "present",
                        lambda self, parent=None: shown.append(self))
    app._on_about()
    version, notes = release_notes.newest(SOURCE_METAINFO)
    assert shown[0].get_release_notes_version() == version
    assert shown[0].get_release_notes() == notes


def test_the_action_is_enabled(app):
    assert app.lookup_action("whats-new").get_enabled()
