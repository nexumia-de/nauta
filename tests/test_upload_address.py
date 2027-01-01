"""The upload folder's login goes only to the address it was stored for
(#254), whatever the keyring or the disk refuses. The toolkit's keyring
code runs over the stand-in for libsecret of test_keyring_refusals.py and
the requests go to a WebDAV stand-in. Needs a display. What this does not
show: a real keyring, the Secret portal, a phone."""
import json

import pytest

from conftest import run_until  # noqa: F401 - first: puts the toolkit in place
from phosh_toolkit.http import basic_auth
from phosh_toolkit.settings import JsonStore
from phosh_toolkit.upload_channel import Credentials
from phosh_toolkit.uploads import UploadJob

from nauta import keyring, settings
from test_keyring_refusals import SERVER, libsecret, restart  # noqa: F401
from test_keyring_worker import (NOT_SAVED, account_unwritable,  # noqa: F401
                                 preferences, prompt, start)
from test_upload_login import type_folder
from test_uploads_ui import dav, fast  # noqa: F401

pytestmark = pytest.mark.usefixtures("quiet")
OTHER = "https://other.example.org/music"
ENTRY = (SERVER, keyring.UPLOAD_LOGIN)


@pytest.fixture
def song(tmp_path):
    path = tmp_path / "song.flac"
    path.write_bytes(b"music")
    return UploadJob("one", str(path), "Band/Album/1 Song.flac", 5)


@pytest.fixture
def begin(libsecret, start):  # noqa: F811
    """begin(url=None): a window after a start of the app, with `url` and
    the login of anna as v0.7.2 kept them."""
    def make(url=None):
        def prepare():
            if url is None:
                return
            store = settings.Store()
            account = store.load()
            account.upload_url = url
            store.save(account)
            Credentials(keyring.KEYRING).set("anna", "old")
        restart()
        window = start(prepare=prepare)
        # Connected: that saves the account file as well.
        run_until(lambda: window.uploads._online() and window.uploads._folder_known
                  is window.uploads.configured)
        return window
    return make


def save(window, url, user="", password=""):
    """Typed into the preferences and saved."""
    dialog = preferences(window)
    type_folder(dialog, url, user, password)
    save_dialog(dialog)


def save_dialog(dialog):
    dialog.save.emit("clicked")
    run_until(lambda: not dialog.waiting)
    dialog.close()


def sent_logins(window, dav, song):  # noqa: F811
    """The logins `dav` gets with an upload."""
    dav.requests.clear()
    window.uploads.uploader.add(song)
    run_until(lambda: "one" in window.uploads.sent.songs
              or window.uploads.uploader.blocked is not None, 15)
    assert dav.requests
    return {headers.get("Authorization") for _, _, headers in dav.requests}


def saved_url():
    return settings.Store().load().upload_url


def test_a_login_the_keyring_did_not_take(begin, libsecret, dav, song):  # noqa: F811
    window = begin(OTHER)
    dialog = preferences(window)
    type_folder(dialog, dav.url, "robin", "s3cret")
    libsecret.locked = True
    save_dialog(dialog)
    assert saved_url() == dav.url
    assert json.loads(libsecret.entries[ENTRY])["user"] == "anna"
    libsecret.locked = False
    # anna's login is not for this address.
    assert sent_logins(begin(), dav, song) == {None}


def test_a_login_the_keyring_did_not_take_works_until_the_app_quits(
        begin, libsecret, dav, song):  # noqa: F811
    window = begin(OTHER)
    dialog = preferences(window)
    type_folder(dialog, dav.url, "robin", "s3cret")
    libsecret.locked = True
    save_dialog(dialog)
    assert sent_logins(window, dav, song) == {basic_auth("robin", "s3cret")}


def test_back_to_the_address_before(begin, libsecret, dav, song):  # noqa: F811
    """A login that names its address is right again with it."""
    save(begin(), dav.url, "robin", "s3cret")
    window = begin()
    dialog = preferences(window)
    type_folder(dialog, OTHER, "anna", "other")
    libsecret.locked = True
    save_dialog(dialog)
    libsecret.locked = False
    store = settings.Store()
    account = store.load()
    assert account.upload_url == OTHER
    account.upload_url = dav.url
    store.save(account)
    assert sent_logins(begin(), dav, song) == {basic_auth("robin", "s3cret")}


@pytest.mark.parametrize("again", [False, True], ids=["restart", "same run"])
def test_an_account_file_that_is_not_written(
        begin, dav, song, account_unwritable, monkeypatch, again):  # noqa: F811
    """The keyring has the new login by then, the account the old address."""
    window = begin(dav.url)
    writable = JsonStore.save
    account_unwritable()
    dialog = preferences(window)
    type_folder(dialog, OTHER, "robin", "s3cret")
    save_dialog(dialog)
    assert dialog.form.server_message.text == NOT_SAVED
    monkeypatch.setattr(JsonStore, "save", writable)
    assert saved_url() == dav.url
    if again:
        window.show_library()       # another Uploads reads the login
        run_until(lambda: window.uploads._folder_known)
    else:
        window = begin()
    assert sent_logins(window, dav, song) == {None}


def test_another_address_while_the_login_is_unknown(
        begin, libsecret, dav, song):  # noqa: F811
    """A dismissed prompt leaves the fields empty: the login in the keyring
    stays, but it is the one of the address before."""
    window = begin(OTHER)
    libsecret.locked = True
    dialog = preferences(window)
    assert not dialog.upload_form.user.get_text()
    dialog.upload_form.address.set_text(dav.url)
    save_dialog(dialog)
    assert saved_url() == dav.url
    libsecret.locked = False
    assert sent_logins(begin(), dav, song) == {None}


def test_a_login_of_a_released_version(begin, libsecret, dav, song):  # noqa: F811
    window = begin(dav.url)
    assert json.loads(libsecret.entries[ENTRY]) == {"user": "anna",
                                                    "password": "old"}
    dialog = preferences(window)
    assert dialog.upload_form.user.get_text() == "anna"
    # Something else on the page is saved while the keyring refuses.
    libsecret.locked = True
    save_dialog(dialog)
    libsecret.locked = False
    assert sent_logins(begin(), dav, song) == {basic_auth("anna", "old")}


def test_a_released_version_reads_a_new_login(begin, dav, song):  # noqa: F811
    save(begin(), dav.url, "robin", "s3cret")
    restart()
    assert Credentials(keyring.KEYRING).get() == ("robin", "s3cret")
    assert sent_logins(begin(), dav, song) == {basic_auth("robin", "s3cret")}


def test_a_page_opened_during_a_save_keeps_the_new_login(
        begin, libsecret, dav):  # noqa: F811
    """The keyring has the login of the new address, the account does not
    yet: saving that page must not remove what its fields do not show."""
    window = begin(dav.url)
    libsecret.entries[ENTRY] = json.dumps(
        {"user": "robin", "password": "s3cret", "address": OTHER})
    dialog = preferences(window)
    assert not dialog.upload_form.user.get_text()
    save_dialog(dialog)
    assert json.loads(libsecret.entries[ENTRY])["user"] == "robin"


def test_uploads_turned_off_remove_the_login(begin, libsecret, dav):  # noqa: F811
    save(begin(dav.url), "")
    assert ENTRY not in libsecret.entries
    assert not saved_url()
