"""A full disk never leaves an answer of the route search or the keyring
half done (#255): what can't be saved is logged, and whoever waits is
answered. Needs a display. What this does not show: a disk that is really
full (the saves are made to fail), a phone."""
import json

import pytest
from phosh_toolkit.http import AUTH
from phosh_toolkit.route import REMOTE

from conftest import run_until, visible
from test_keyring_start import unlock
from test_keyring_worker import (account_unwritable, prompt,  # noqa: F401
                                 start)
from test_sync_ui import make_link, sync  # noqa: F401

from nauta import connection, keyring, settings, setup
from nauta.sync.preferences import DevicesPage

pytestmark = pytest.mark.usefixtures("quiet")


def saved_account():
    return json.loads(settings.Store().path.read_text())["account"]


def test_a_new_server_version_that_is_not_saved(
        start, demo, account_unwritable):  # noqa: F811
    window = start()
    account_unwritable()    # the route is found later, on the main loop
    conn = window.connection
    answers = []
    conn.call(conn.api.albums, lambda r, e: answers.append((r, e)))
    run_until(lambda: answers)
    assert answers[0][0] and answers[0][1] is None
    assert conn.state == REMOTE and conn.base_url == demo.url
    # The preferences show it, the file gets it with the next save.
    version = demo.library["server"]["serverVersion"]
    assert conn.account.server_version == version
    assert saved_account()["server_version"] == ""


def test_a_refused_password_shows_the_setup_page(
        start, account_unwritable):  # noqa: F811
    window = start()
    conn = window.connection
    run_until(lambda: conn.state == REMOTE)
    account_unwritable()
    conn.api.password = "changed"
    answers = []
    conn.call(conn.api.albums, lambda r, e: answers.append(e))
    run_until(lambda: answers)
    assert answers[0].kind == AUTH and not conn.signed_in
    assert isinstance(visible(window), setup.SetupPage) and window.main is None
    # The file still has the user, but nobody is signed in with it.
    assert saved_account()["user_name"] == "robin"
    run_until(lambda: keyring.KEYRING.lookup(keyring.PASSWORD) is None)
    again = connection.Connection(settings.Store(), watch=False)
    run_until(lambda: not again.starting)
    assert not again.signed_in


def test_a_start_without_a_password_shows_the_setup_page(
        start, prompt, account_unwritable):  # noqa: F811
    window = start(locked=True,
                   prepare=lambda: keyring.clear(keyring.PASSWORD))
    account_unwritable()
    assert window.main is not None
    unlock(prompt)
    run_until(lambda: not window.connection.starting)
    assert isinstance(visible(window), setup.SetupPage)
    assert window.queue_memory is None


def test_metube_is_reached(start, metube, account_unwritable):  # noqa: F811
    """Downloads saves nothing when its route is found: passes without the
    change, too."""
    def prepare():
        store = settings.DownloadStore()
        account = store.load()
        account.remote_url = metube.url
        store.save(account)
    dl = start(prepare=prepare).downloads
    account_unwritable()
    answers = []
    dl.call(dl.api.history, lambda r, e: answers.append(e))
    run_until(lambda: answers)
    assert answers == [None] and dl.state == REMOTE


def test_the_window_opens_without_a_saved_device_id(
        start, account_unwritable):  # noqa: F811
    window = start(prepare=account_unwritable)
    run_until(lambda: window.connection.state == REMOTE)
    assert window.main is not None and window.link.device_id


def test_sync_service_addresses_that_are_not_saved(
        start, demo, sync, tmp_path, account_unwritable):  # noqa: F811
    window = start()
    link = window.link = make_link(window.connection, sync, tmp_path, "Phone")
    toasts = []
    page = DevicesPage(window, toasts.append)
    page.remote.set_text(sync.url.replace("127.0.0.1", "localhost"))
    account_unwritable()
    page.save.emit("clicked")
    run_until(lambda: toasts)
    assert toasts == ["Can't save the connection: No space left on device"]
    assert link.account.remote_url == sync.url and page.save.get_sensitive()
    link.close()
