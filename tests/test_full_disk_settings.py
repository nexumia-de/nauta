"""What the user switches or removes counts in the running app also when
the settings file can't be written, and one toast says so (#259). Needs a
display. What this does not show: a disk that is really full (the saves
of the settings files are made to fail, no others), a phone."""
import json

import pytest
from phosh_toolkit.http import HttpError
from phosh_toolkit.route import REMOTE
from phosh_toolkit.router import OFFLINE
from phosh_toolkit.settings import JsonStore

from conftest import run_until, visible
from test_keyring_worker import (account_unwritable, preferences,  # noqa: F401
                                 prompt, start)
from test_sync_ui import make_link, sync  # noqa: F401

from nauta import find, keyring, settings, setup

pytestmark = pytest.mark.usefixtures("quiet")

NOT_SAVED = "Not saved: No space left on device"
SAVE = JsonStore.save


def saved(store):
    return json.loads(store.path.read_text())["account"]


def online(start, **kwargs):  # noqa: F811
    window = start(**kwargs)
    run_until(lambda: window.connection.state == REMOTE)
    return window


def toasts_on(overlay, monkeypatch):
    """The titles of the toasts on a window's overlay or a dialog."""
    shown = []
    monkeypatch.setattr(overlay, "add_toast",
                        lambda toast: shown.append(toast.get_title()))
    return shown


def test_offline_mode_sends_nothing_more(
        start, account_unwritable, monkeypatch):  # noqa: F811
    window = online(start)
    conn = window.connection
    told = toasts_on(window.toasts, monkeypatch)
    account_unwritable()
    window.set_offline_mode(True)
    assert conn.state == OFFLINE and conn.silent and window.downloads.silent
    # Not the server's list: what the start asked may still arrive there.
    sent, answers = [], []
    conn.call(lambda: sent.append(True), lambda r, e: answers.append(e))
    run_until(lambda: answers)
    assert isinstance(answers[0], HttpError) and not sent
    assert told == [NOT_SAVED]
    assert not saved(settings.Store())["offline_mode"]
    # And off again, the same way.
    window.set_offline_mode(False)
    run_until(lambda: conn.state == REMOTE)
    assert told == [NOT_SAVED] * 2
    # With room on the disk the next save takes what was not saved.
    window.set_offline_mode(True)
    monkeypatch.setattr(JsonStore, "save", SAVE)
    conn.keep()
    assert saved(settings.Store())["offline_mode"]
    assert len(told) == 3


def test_remove_metube_forgets_everything(
        start, metube, account_unwritable, monkeypatch):  # noqa: F811
    def prepare():
        store = settings.DownloadStore()
        account = store.load()
        account.remote_url, account.certificate = metube.url, True
        store.save(account)
        path = settings.download_certificates().path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"no certificate")
        keyring.DOWNLOADS.store(keyring.CERTIFICATE_PASSWORD, "secret")
    window = online(start, prepare=prepare)
    dl = window.downloads
    run_until(lambda: dl.state == REMOTE)
    dialog = preferences(window)
    shown = toasts_on(dialog, monkeypatch)
    told = toasts_on(window.toasts, monkeypatch)
    account_unwritable()
    dialog._on_download_remove_response(None, "remove")
    assert not dl.configured and not dl.base_url
    assert not settings.download_certificates().path.exists()
    run_until(lambda: keyring.DOWNLOADS.lookup(
        keyring.CERTIFICATE_PASSWORD) is None)
    assert not dialog.download_remove.get_visible()     # the fresh form
    # In the preferences, which cover the window; "removed" is not said.
    assert shown == [NOT_SAVED] and not told
    dialog.close()


def test_remove_sync_service_ends_the_link(
        start, demo, sync, tmp_path, account_unwritable,  # noqa: F811
        monkeypatch):
    made = []

    def link(connection, watch):
        made.append(make_link(connection, sync, tmp_path, "Phone"))
        return made[0]
    monkeypatch.setattr("nauta.window.Link", link)
    window = online(start)
    link = window.link
    assert link is made[0]
    run_until(lambda: link.signed_in, 10)
    dialog = preferences(window)
    page = dialog.devices_page
    shown = []
    page.toast = shown.append
    told = toasts_on(dialog, monkeypatch)
    account_unwritable()
    page.name.set_text("Kitchen")
    page.name.emit("apply")
    assert link.device_name == "Kitchen"
    page.forget.emit("clicked")
    assert not link.signed_in and not link.configured
    assert not page.forget.get_visible() and not page.remote.get_text()
    assert told == [NOT_SAVED] * 2 and not shown
    link.close()
    dialog.close()


def test_use_without_a_server_shows_the_library(
        start, account_unwritable, monkeypatch):  # noqa: F811
    window = start(signed_in=False)
    assert isinstance(visible(window), setup.SetupPage)
    told = toasts_on(window.toasts, monkeypatch)
    account_unwritable()
    window.use_without_server()
    assert window.connection.silent and visible(window) is window.main
    assert told == [NOT_SAVED]


def test_what_follows_a_setting_happens(
        start, metube, account_unwritable, monkeypatch):  # noqa: F811
    """The other callers: albums load in the new order, the cache gets its
    limit, the search for new music its filter."""
    window = online(start)
    told = toasts_on(window.toasts, monkeypatch)
    account_unwritable()
    albums = window.main.views["albums"]
    loaded = []
    monkeypatch.setattr(albums, "load", lambda: loaded.append(albums.sort))
    albums.set_sort("alphabeticalByName")
    assert loaded == ["alphabeticalByName"]
    page = find.FindMusicPage(window)
    page._on_source("youtube")
    assert not page.kinds.get_reveal_child()
    assert told == [NOT_SAVED] * 2
    dialog = preferences(window)
    shown = toasts_on(dialog, monkeypatch)
    limits = []
    monkeypatch.setattr(window.offline.cache, "apply_limit",
                        lambda: limits.append(window.connection.account.play_cache_mb))
    dialog.offline_page.cache.size_row.set_selected(0)
    assert len(limits) == 1
    dialog.offline_page.home_row.set_active(True)
    assert not dialog.offline_page.mobile_row.get_sensitive()
    assert shown == [NOT_SAVED] * 2
    dialog.close()


def test_only_the_last_toast_stays(
        start, account_unwritable, monkeypatch):  # noqa: F811
    window = online(start)
    shown, gone = [], []

    def watch(overlay):
        add = overlay.add_toast

        def adding(toast):
            toast.connect("dismissed", gone.append)
            shown.append(toast)
            add(toast)
        monkeypatch.setattr(overlay, "add_toast", adding)
    watch(window.toasts)
    account_unwritable()
    for on in (True, False, True):
        window.set_offline_mode(on)
    assert len(shown) == 3 and gone == shown[:2]
    # The dialog that showed the last one is closed meanwhile.
    dialog = preferences(window)
    watch(dialog)
    dialog._on_style("dark")
    assert len(shown) == 4 and gone == shown[:3]

    def closed():
        """libadwaita 1.5 forgets a close while the dialog opens, and how
        long that takes depends on the load: ask until it is gone."""
        if window.get_visible_dialog() is None:
            return True
        dialog.close()
        return False
    run_until(closed)
    window.set_offline_mode(False)
    assert len(shown) == 5 and shown[3] in gone and shown[4] not in gone


def test_told_in_the_preferences_on_top(
        start, account_unwritable, monkeypatch):  # noqa: F811
    """Ctrl+, in the preferences opens them again, over the first ones."""
    window = online(start)
    below, above = preferences(window), preferences(window)
    hidden = toasts_on(below, monkeypatch)
    shown = toasts_on(above, monkeypatch)
    account_unwritable()
    above._on_style("dark")
    assert shown == [NOT_SAVED] and not hidden
