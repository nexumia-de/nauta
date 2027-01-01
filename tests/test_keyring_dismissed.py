"""Saving the preferences after a dismissed unlock prompt keeps the proxy
login the form could not show (nexumia-de/phosh-toolkit#297). Needs a
display. What this does not show: a real keyring's prompt; here the
keyring only refuses to be read, like one that stayed locked."""
import threading

import pytest

from conftest import run_until  # noqa: F401 - first: puts the toolkit in place
from phosh_toolkit.http import basic_auth, origin
from phosh_toolkit.keyring import Keyring, KeyringUnavailable

from test_keyring_worker import preferences, prompt, start  # noqa: F401

pytestmark = pytest.mark.usefixtures("quiet")


@pytest.fixture
def dismissed(monkeypatch):
    """The keyring can't be read while this is set."""
    flag, read = threading.Event(), Keyring.read

    def refuse(self, kind):
        if flag.is_set():
            raise KeyringUnavailable("dismissed")
        return read(self, kind)
    monkeypatch.setattr(Keyring, "read", refuse)
    return flag


def test_saving_after_a_dismissed_prompt_keeps_the_proxy_login(
        start, demo, dismissed):  # noqa: F811
    window = start()
    conn, key = window.connection, origin(demo.url)
    conn.proxy_credentials.set(demo.url, "phone", "s3cret")
    conn.proxy_cookies.save({key: "session=1"})
    dismissed.set()
    dialog = preferences(window)
    assert dialog.form.proxy_credentials() == ("", "")
    dismissed.clear()
    dialog.save.emit("clicked")
    run_until(lambda: not dialog.waiting)
    assert conn.proxy_credentials.get(demo.url) == ("phone", "s3cret")
    assert conn.proxy_cookies.load() == {key: "session=1"}
    # And the connection uses them, without a restart.
    assert conn.api.http.proxy_auth == {key: basic_auth("phone", "s3cret")}
    assert conn.api.http.cookies == {key: "session=1"}
    dialog.close()
