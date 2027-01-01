"""The upload folder's login is never read or written on the main thread,
where the keyring's unlock prompt would freeze the window (#243). Needs a
display. What this does not show: a real keyring's prompt; the stand-in
(test_keyring_worker.py) only waits like one."""
import json
import threading

import pytest

from conftest import run_until  # noqa: F401 - first: puts the toolkit in place
from phosh_toolkit.http import basic_auth
from phosh_toolkit.upload_channel import Credentials, Folder
from phosh_toolkit.uploads import UploadJob

from nauta import keyring, settings
from test_keyring_worker import (NOT_SAVED, account_unwritable,  # noqa: F401
                                 preferences, prompt, start)
from test_uploads_ui import dav, fast  # noqa: F401

pytestmark = pytest.mark.usefixtures("quiet")
OLD = "https://old.example.org/music"


@pytest.fixture
def song(tmp_path):
    """An upload of one small file."""
    path = tmp_path / "song.flac"
    path.write_bytes(b"music")
    return UploadJob("one", str(path), "Band/Album/1 Song.flac", 5)


def use(window, url, user="", password=""):
    """`url` is the upload folder, as after a start with it."""
    Credentials(keyring.KEYRING).set(user, password)
    window.connection.account.upload_url = url
    window.connection.save()
    window.uploads.configure()
    run_until(lambda: isinstance(window.uploads.uploader.send, Folder))


def stored():
    return json.loads(keyring.lookup(keyring.UPLOAD_LOGIN) or "{}")


def type_folder(dialog, url, user, password):
    form = dialog.upload_form
    form.address.set_text(url)
    form.user.set_text(user)
    form.password.set_text(password)


def test_a_folder_is_saved_while_the_keyring_prompts(
        start, dav, prompt, song):  # noqa: F811
    dav.auth = basic_auth("robin", "s3cret")
    window = start()
    conn, uploads = window.connection, window.uploads
    use(window, OLD, "anna", "old")
    old = uploads.uploader.send
    dialog = preferences(window)
    type_folder(dialog, dav.url, "robin", "s3cret")
    prompt.lock()
    dialog.save.emit("clicked")
    run_until(lambda: ("store", keyring.UPLOAD_LOGIN) in prompt.calls)
    # The window runs on and the dialog waits. The folder before is still
    # the one in use, so the new address never gets the old login.
    assert dialog.waiting
    assert conn.account.upload_url == settings.Store().load().upload_url == OLD
    assert uploads.uploader.send is old
    prompt.answered.set()
    run_until(lambda: not dialog.waiting)
    assert conn.account.upload_url == settings.Store().load().upload_url == dav.url
    uploads.uploader.add(song)
    run_until(lambda: "one" in uploads.sent.songs, 15)
    prompt.strict = False
    assert stored() == {"user": "robin", "password": "s3cret", "address": dav.url}
    dialog.close()


def test_the_start_waits_for_the_login_and_the_window_does_not(
        start, dav, prompt, song):  # noqa: F811
    dav.auth = basic_auth("robin", "s3cret")
    window = start()
    use(window, dav.url, "robin", "s3cret")
    run_until(lambda: window.uploads.uploader.allowed)
    prompt.lock()
    window.show_library()       # another Uploads, as at the start
    uploads = window.uploads
    run_until(lambda: prompt.calls == [("read", keyring.UPLOAD_LOGIN)])
    run_until(lambda: window.offline.downloader.allowed)
    uploads.uploader.add(song)
    assert uploads.waiting_for == "Waiting for the keyring"
    assert not uploads.uploader.allowed
    prompt.answered.set()
    run_until(lambda: "one" in uploads.sent.songs, 15)
    # Nothing went out without the login, which would have been refused.
    assert uploads.uploader.blocked is None


@pytest.fixture
def slow_first(monkeypatch):
    """The first login read arrives only once the event is set."""
    event, reads = threading.Event(), []
    event.reads = reads
    get = Credentials.get

    def slow(self):
        reads.append(1)
        if len(reads) == 1:
            assert event.wait(20)
        return get(self)
    yield lambda: monkeypatch.setattr(Credentials, "get", slow) or event
    event.set()


@pytest.mark.parametrize("newer", [OLD + "/new", ""], ids=["another", "none"])
def test_a_late_login_does_not_bring_a_replaced_folder_back(
        start, slow_first, newer):  # noqa: F811
    window = start()
    uploads = window.uploads
    first = slow_first()
    window.connection.account.upload_url = OLD
    uploads.configure()
    # Each login is read in a thread of its own; the other may be faster.
    run_until(lambda: first.reads)
    window.connection.account.upload_url = newer
    uploads.configure()
    if newer:
        run_until(lambda: isinstance(uploads.uploader.send, Folder))
    send = uploads.uploader.send
    first.set()
    settle()
    assert uploads.uploader.send is send
    assert getattr(send, "url", "") == (newer and newer + "/")
    if not newer:
        assert not uploads.uploader.allowed


def test_a_late_login_leaves_closed_uploads_alone(
        start, slow_first):  # noqa: F811
    """Another Uploads may write the same queue file by then."""
    window = start()
    uploads = window.uploads
    first = slow_first()
    window.connection.account.upload_url = OLD
    uploads.configure()
    send = uploads.uploader.send
    window.show_library()
    assert window.uploads is not uploads
    first.set()
    settle()
    assert uploads.uploader.send is send and not uploads.uploader.allowed


def settle():
    """Let answers that are on their way arrive."""
    end = threading.Event()
    timer = threading.Timer(0.3, end.set)
    timer.start()
    run_until(end.is_set)


@pytest.mark.parametrize("close", [False, True], ids=["stays", "closed"])
def test_a_login_that_is_not_kept_is_told(
        start, dav, monkeypatch, close):  # noqa: F811
    def refuse(self, user, password):
        raise OSError(28, "No space left on device")
    window = start()
    use(window, OLD, "anna", "old")
    dialog = preferences(window)
    settle()        # libadwaita 1.5 forgets a close() while it opens
    monkeypatch.setattr(Credentials, "set", refuse)
    type_folder(dialog, dav.url, "robin", "s3cret")
    dialog.save.emit("clicked")
    if close:
        dialog.close()
        run_until(lambda: NOT_SAVED in window.toasted)
    else:
        run_until(lambda: not dialog.waiting)
        assert dialog.form.server_message.text == NOT_SAVED
        dialog.close()
    assert window.connection.account.upload_url == OLD


def test_uploads_go_on_as_before_when_the_account_file_is_not_written(
        start, dav, account_unwritable):  # noqa: F811
    """The new login must not go to the old folder."""
    window = start()
    use(window, OLD, "anna", "old")
    send = window.uploads.uploader.send
    dialog = preferences(window)
    type_folder(dialog, dav.url, "robin", "s3cret")
    account_unwritable()
    dialog.save.emit("clicked")
    run_until(lambda: not dialog.waiting)
    settle()
    assert dialog.form.server_message.text == NOT_SAVED
    assert window.connection.account.upload_url == OLD
    assert window.uploads.uploader.send is send
    dialog.close()
