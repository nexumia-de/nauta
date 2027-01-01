"""The start, Sign Out and Remove MeTube Server never ask the keyring on
the main thread (#244), with the stand-in of test_keyring_worker.py for a
locked one: every call waits like one behind the unlock prompt. Needs a
display. What this does not show: a real keyring's prompt, a phone."""
import threading

import pytest
from phosh_toolkit.http import origin
from phosh_toolkit.proxy_login import COOKIES, CookieJar, ProxyCredentials
from phosh_toolkit.route import REMOTE
from phosh_toolkit.router import CONNECTING, OFFLINE
from phosh_toolkit.upload_channel import Credentials, Folder

from conftest import P12_PASSWORD, run_until, visible
from test_keyring_worker import fill, preferences, prompt, start  # noqa: F401
from test_sync_ui import make_link, sync  # noqa: F401

from nauta import connection, forgetting, keyring, settings, setup
from nauta.demo import PASSWORD
from nauta.preferences import PreferencesDialog
from nauta.resume import QueueMemory

pytestmark = pytest.mark.usefixtures("quiet")


def unlock(prompt):  # noqa: F811
    """Answer the prompt; the test itself may ask the keyring from now."""
    prompt.answered.set()
    prompt.strict = False


def pause(seconds):
    end = threading.Event()
    threading.Timer(seconds, end.set).start()
    run_until(end.is_set)


def set_up_metube(metube, pki):
    """MeTube behind a proxy, with a certificate, a login and a session."""
    store = settings.DownloadStore()
    account = store.load()
    account.remote_url, account.certificate = metube.url, True
    store.save(account)
    settings.download_certificates().save(
        (pki / "client.p12").read_bytes(), P12_PASSWORD)
    ProxyCredentials(keyring.DOWNLOADS).set(metube.url, "phone", "s3cret")
    CookieJar(keyring.DOWNLOADS).save({origin(metube.url): "s=1"})


# --- the start ---------------------------------------------------------

def test_the_library_shows_while_the_keyring_prompts(
        start, demo, metube, pki, prompt):  # noqa: F811
    window = start(locked=True, prepare=lambda: set_up_metube(metube, pki))
    conn, dl = window.connection, window.downloads
    # At once: nothing ran on the main loop yet.
    assert visible(window) is window.main is not None
    assert conn.signed_in and conn.state == CONNECTING
    answers = []
    conn.call(conn.api.albums, lambda r, e: answers.append((r, e)))
    run_until(lambda: prompt.calls)
    pause(0.3)
    assert not answers and not demo.requests and not metube.requests
    # One prompt at a time: MeTube's login is asked for after it.
    assert len(prompt.calls) == 1
    unlock(prompt)
    run_until(lambda: answers and dl.base_url == metube.url)
    assert answers[0][0] and answers[0][1] is None
    assert conn.state == REMOTE and conn.signed_in
    assert visible(window) is window.main and window.toasted == []
    assert dl.api.http.certificate is not None
    assert list(dl.api.http.proxy_auth) == [origin(metube.url)]


def save_queue(demo):
    memory = QueueMemory(type("Idle", (), {"connect": lambda *_: 0}))
    memory.store.save(type(memory.store.load())(
        demo.library["songs"][:3], 1, 12.5, "off"))
    return memory.store


def test_without_a_password_the_setup_page_shows(start, demo, prompt):  # noqa: F811
    queues = []

    def prepare():
        keyring.clear(keyring.PASSWORD)     # or its prompt was dismissed
        queues.append(save_queue(demo))
    window = start(locked=True, prepare=prepare)
    conn = window.connection
    assert window.main is not None and window.player.song is not None
    answers = []
    conn.call(conn.api.albums, lambda r, e: answers.append(e))
    run_until(lambda: prompt.calls)
    unlock(prompt)
    run_until(lambda: answers)
    assert isinstance(visible(window), setup.SetupPage) and window.main is None
    assert answers[0].kind == "network"
    assert not conn.signed_in and window.toasted == []
    # No request with an empty password, which the server would refuse.
    assert not demo.requests
    # As after any other start: the user name and the queue are kept.
    assert settings.Store().load().user_name == "robin"
    assert window.player.song is None
    saved = queues[0].load()
    assert len(saved.songs) == 3 and saved.index == 1 and saved.position == 12.5


def test_offline_mode_ended_while_the_keyring_prompts(start, demo, prompt):  # noqa: F811
    def prepare():
        store = settings.Store()
        account = store.load()
        account.offline_mode = True
        store.save(account)
    window = start(locked=True, prepare=prepare)
    conn = window.connection
    assert visible(window) is window.main and conn.state == OFFLINE
    window.set_offline_mode(False)
    assert conn.state == CONNECTING
    run_until(lambda: prompt.calls)
    assert not demo.requests
    unlock(prompt)
    run_until(lambda: conn.state == REMOTE)


def test_the_sync_service_waits_for_the_login(
        app, demo, sync, tmp_path, prompt, monkeypatch):  # noqa: F811
    from phosh_toolkit import router

    from nauta.window import Window
    monkeypatch.setattr(router.network, "current_ssids", lambda: None)
    store = settings.Store()
    account = store.load()
    account.remote_url, account.user_name = demo.url, "robin"
    store.save(account)
    keyring.store(keyring.PASSWORD, PASSWORD)
    ProxyCredentials(keyring.KEYRING).set(demo.url, "phone", "s3cret")
    prompt.lock()
    conn = connection.Connection(store, watch=False)
    window = Window(app, conn, link=make_link(conn, sync, tmp_path, "Phone"))
    try:
        run_until(lambda: prompt.calls)
        assert not window.link.signed_in and not window.link.problem
        prompt.answered.set()       # still strict: no call on the main thread
        run_until(lambda: window.link.signed_in)
        assert list(window.link.http.proxy_auth) == [origin(sync.url)]
    finally:
        window.destroy()


def test_a_form_saved_during_the_start_is_newer(demo, monkeypatch):
    """Needs no window: the start's late answer keeps the saved login."""
    store = settings.Store()
    account = store.load()
    account.remote_url, account.user_name = demo.url, "robin"
    store.save(account)
    keyring.store(keyring.PASSWORD, PASSWORD)
    answer = threading.Event()
    read_start = connection.Connection._read_start

    def late(self, has_certificate):
        old = read_start(self, has_certificate)
        assert answer.wait(20)
        return old
    monkeypatch.setattr(connection.Connection, "_read_start", late)
    conn = connection.Connection(store, watch=False)
    run_until(lambda: not conn.start.arrived)

    class Form:
        def apply(self, account, done):
            CookieJar(keyring.KEYRING).save({origin(demo.url): "s=new"})
            done(None)
    saved = []
    conn.save_form(Form(), saved.append)
    run_until(lambda: saved)
    answer.set()
    run_until(lambda: not conn.starting)
    assert conn.api.http.cookies == {origin(demo.url): "s=new"}
    assert conn.api.password == PASSWORD


@pytest.mark.parametrize("signed_in", [True, False], ids=["password", "none"])
def test_the_upload_folder_asks_after_the_start(start, prompt, signed_in):  # noqa: F811
    def prepare():
        store = settings.Store()
        account = store.load()
        account.upload_url = "https://up.example.org/music"
        store.save(account)
        Credentials(keyring.KEYRING).set("robin", "s3cret")
        if not signed_in:
            keyring.clear(keyring.PASSWORD)     # or its prompt was dismissed
    window = start(locked=True, prepare=prepare)
    uploads = window.uploads
    run_until(lambda: prompt.calls)
    pause(0.3)
    assert len(prompt.calls) == 1
    assert uploads.waiting_for == "Waiting for the keyring"
    asked = ("read", keyring.UPLOAD_LOGIN)
    prompt.answered.set()       # still strict: no call on the main thread
    if signed_in:
        run_until(lambda: isinstance(uploads.uploader.send, Folder))
        assert asked in prompt.calls
    else:       # the setup page does not need it: no second prompt
        run_until(lambda: isinstance(visible(window), setup.SetupPage))
        pause(0.3)
        assert asked not in prompt.calls


# --- Sign Out ------------------------------------------------------------

def sign_out(window):
    dialog = PreferencesDialog(window)
    dialog.present(window)
    dialog._on_sign_out_response(None, "sign-out")


def test_sign_out_while_the_start_prompts(start, demo, prompt):  # noqa: F811
    window = start(locked=True)
    conn = window.connection
    answers = []
    conn.call(conn.api.albums, lambda r, e: answers.append(e))
    run_until(lambda: prompt.calls)
    sign_out(window)
    assert isinstance(visible(window), setup.SetupPage)
    assert answers and not conn.signed_in
    unlock(prompt)
    run_until(lambda: conn.start.arrived)
    run_until(lambda: keyring.PASSWORD not in keyring.KEYRING._memory)
    pause(0.3)
    # The password that came late is not used.
    assert conn.api.password == "" and not conn.signed_in
    assert isinstance(visible(window), setup.SetupPage)
    assert not demo.requests


def test_sign_in_right_after_sign_out(start, demo, prompt):  # noqa: F811
    window = start()
    conn = window.connection
    run_until(lambda: conn.state == REMOTE)
    prompt.lock()
    sign_out(window)
    # Gone at once, for the app and for whoever asks the keyring.
    assert conn.api.password == "" and not conn.signed_in
    assert keyring.lookup(keyring.PASSWORD) is None
    assert not settings.Store().load().user_name
    run_until(lambda: ("clear", keyring.PASSWORD) in prompt.calls)
    done = []
    connection.sign_in(conn, demo.url, "robin", PASSWORD,
                       lambda info, error: done.append(error))
    pause(0.3)
    assert not done
    unlock(prompt)
    run_until(lambda: done)
    assert done == [None] and conn.signed_in
    pause(0.3)
    assert keyring.lookup(keyring.PASSWORD) == PASSWORD


def test_a_removal_that_comes_late_undoes_nothing(monkeypatch):
    late = []
    monkeypatch.setattr(forgetting.tasks, "run",
                        lambda fn, done, *args: late.append(lambda: fn(*args)))
    keyring.store(keyring.PASSWORD, "old")
    keyring.store(keyring.API_KEY, "key")
    keyring.forget(keyring.PASSWORD, keyring.API_KEY)
    assert keyring.lookup(keyring.PASSWORD) is None
    keyring.store(keyring.PASSWORD, "new")
    late[0]()
    assert keyring.lookup(keyring.PASSWORD) == "new"
    assert keyring.lookup(keyring.API_KEY) is None
    assert keyring.API_KEY not in keyring.KEYRING._memory


# --- Remove MeTube Server ------------------------------------------------

def test_remove_metube_while_the_keyring_prompts(start, metube, pki, prompt):  # noqa: F811
    window = start(prepare=lambda: set_up_metube(metube, pki))
    dl = window.downloads
    run_until(lambda: dl.base_url == metube.url)
    dialog = preferences(window)
    certificate = settings.download_certificates().path
    assert certificate.exists()
    prompt.lock()
    dialog._on_download_remove_response(None, "remove")
    http = dl.api.http
    assert not dl.configured and dl.base_url == ""
    assert http.certificate is None and not http.cookies and not http.proxy_auth
    assert not certificate.exists()
    assert not settings.DownloadStore().load().remote_url
    # The fresh form knows nothing of the old login either.
    run_until(lambda: dialog.download_form.reading.arrived)
    assert not dialog.download_form.proxy_cookies
    # Another server set up right away keeps its login.
    fill(dialog.download_form, metube.url, pki)
    dialog.download_save.emit("clicked")
    run_until(lambda: dialog.waiting)
    unlock(prompt)
    run_until(lambda: not dialog.waiting)
    pause(0.3)
    assert ProxyCredentials(keyring.DOWNLOADS).get(metube.url) == ("phone", "s3cret")
    assert settings.download_certificates().load() is not None
    assert keyring.DOWNLOADS.lookup(COOKIES) is None
    dialog.close()
