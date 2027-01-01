"""Saving a connection and signing in never ask the keyring on the main
thread, where its unlock prompt would freeze the window (#242). Needs a
display. What this does not show: a real keyring's prompt; the stand-in
only waits like one. The upload folder's login: test_upload_login.py."""
import threading

import gi
import pytest

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from phosh_toolkit import connection_form, router  # noqa: E402
from phosh_toolkit.certificate import CertificateFile  # noqa: E402
from phosh_toolkit.http import origin  # noqa: E402
from phosh_toolkit.keyring import Keyring  # noqa: E402
from phosh_toolkit.proxy_login import ProxyCredentials  # noqa: E402
from phosh_toolkit.settings import JsonStore  # noqa: E402

from conftest import P12_PASSWORD, run_until, visible  # noqa: E402
from nauta import connection, downloads, find, keyring, settings, setup  # noqa: E402
from nauta.demo import PASSWORD  # noqa: E402
from nauta.preferences import PreferencesDialog  # noqa: E402

pytestmark = pytest.mark.usefixtures("quiet")


class Prompt:
    """The keyring of the app while `strict`: every call waits for
    `answered`, like one behind the unlock prompt, and one on the main
    thread is noted in `refused`."""

    def __init__(self):
        self.strict = False
        self.answered = threading.Event()
        self.answered.set()
        self.calls, self.refused = [], []

    def ask(self, name, kind):
        if not self.strict:
            return
        self.calls.append((name, kind))
        if threading.current_thread() is threading.main_thread():
            self.refused.append((name, kind))
            raise AssertionError(f"{name}({kind}) on the main thread")
        assert self.answered.wait(20)

    def lock(self):
        self.strict = True
        self.answered.clear()
        self.calls.clear()


@pytest.fixture
def prompt(monkeypatch):
    prompt = Prompt()

    def asking(name):
        method = getattr(Keyring, name)

        def ask(self, kind, *args):
            prompt.ask(name, kind)
            return method(self, kind, *args)
        return ask
    for name in ("read", "store", "clear"):
        monkeypatch.setattr(Keyring, name, asking(name))
    yield prompt
    prompt.answered.set()
    assert not prompt.refused


@pytest.fixture
def start(app, demo, metube, youtube_music, prompt, monkeypatch):
    """start(signed_in, locked, prepare) -> a window; its keyring is
    unlocked unless `locked`. prepare() runs before the app starts."""
    from nauta.window import Window
    monkeypatch.setattr(router.network, "current_ssids", lambda: None)
    monkeypatch.setattr(connection_form.network, "current_ssids", lambda: None)
    windows = []

    def make(signed_in=True, locked=False, prepare=lambda: None):
        store = settings.Store()
        if signed_in:
            account = store.load()
            account.remote_url, account.user_name = demo.url, "robin"
            store.save(account)
            keyring.store(keyring.PASSWORD, PASSWORD)
        prepare()
        if locked:
            prompt.lock()
        conn = connection.Connection(store, watch=False)
        dl = downloads.Downloads(watch=False, after=conn)
        dl.youtube_music.base_url = youtube_music.url
        window = Window(app, conn, dl)
        window.toasted = []
        monkeypatch.setattr(window, "toast", window.toasted.append)
        window.present()
        windows.append(window)
        return window
    yield make
    prompt.answered.set()
    for window in windows:
        window.player.clear()
        window.destroy()


def preferences(window):
    dialog = PreferencesDialog(window)
    dialog.present(window)
    run_until(lambda: dialog.form.reading.arrived
              and dialog.upload_form.reading.arrived
              and dialog.download_form.reading.arrived)
    return dialog


def other(url):
    """Another address of the same server."""
    return url.replace("127.0.0.1", "localhost")


def fill(form, url, pki):
    form.remote.set_text(url)
    form.proxy_user.set_text("phone")
    form.proxy_password.set_text("s3cret")
    form.choose_data((pki / "client.p12").read_bytes(), "client.p12")
    form.password.set_text(P12_PASSWORD)


def test_preferences_save_while_the_keyring_prompts(start, demo, pki, prompt):
    window = start()
    conn = window.connection
    dialog = preferences(window)
    url = other(demo.url)
    fill(dialog.form, url, pki)
    prompt.lock()
    dialog.save.emit("clicked")
    run_until(lambda: prompt.calls)
    # The window runs on, the old connection too; the dialog waits.
    assert dialog.waiting
    assert conn.account.remote_url == demo.url and not conn.account.certificate
    assert conn.api.http.certificate is None
    prompt.answered.set()
    run_until(lambda: not dialog.waiting)
    saved = settings.Store().load()
    assert saved.remote_url == url and saved.certificate
    assert conn.api.http.certificate is not None
    assert list(conn.api.http.proxy_auth) == [origin(url)]
    run_until(lambda: conn.base_url == url)
    dialog.close()


def test_sign_in_while_the_keyring_prompts(start, demo, pki, prompt):
    demo.proxy_basic = "phone:s3cret"
    window = start(signed_in=False)
    conn = window.connection
    page = visible(window)
    run_until(lambda: page.form.reading.arrived)
    fill(page.form, demo.url, pki)
    prompt.lock()
    page.button.emit("clicked")
    run_until(lambda: isinstance(visible(window), setup.SignInPage))
    page = visible(window)
    page.user.set_text("robin")
    page.password.set_text(PASSWORD)
    page.button.emit("clicked")
    run_until(lambda: prompt.calls)
    assert page.waiting and not conn.signed_in and window.main is None
    # Killed now, the app would not start half signed in.
    assert not settings.Store().load().user_name
    prompt.answered.set()
    run_until(lambda: window.main is not None)
    prompt.strict = False
    saved = settings.Store().load()
    assert saved.signed_in and saved.certificate and conn.signed_in
    assert keyring.lookup(keyring.PASSWORD) == PASSWORD
    assert ProxyCredentials(keyring.KEYRING).get(demo.url) == ("phone", "s3cret")
    assert list(conn.api.http.proxy_auth) == [origin(demo.url)]


@pytest.mark.parametrize("back", [False, True], ids=["stays", "goes back"])
def test_metube_setup_while_the_keyring_prompts(start, metube, pki, prompt, back):
    window = start()
    dl = window.downloads
    window.nav.push(find.DownloadSetupPage(window, "harbour"))
    page = visible(window)
    run_until(lambda: page.form.reading.arrived)
    fill(page.form, metube.url, pki)
    prompt.lock()
    page.button.emit("clicked")
    run_until(lambda: prompt.calls)
    assert page.waiting and not dl.configured
    if back:
        window.nav.pop()
    prompt.answered.set()
    run_until(lambda: dl.base_url == metube.url)
    assert settings.DownloadStore().load().certificate
    assert list(dl.api.http.proxy_auth) == [origin(metube.url)]
    if back:        # where the person went, not one page further
        assert visible(window) is window.main
    else:
        run_until(lambda: isinstance(visible(window), find.FindMusicPage))
        assert window.nav.get_previous_page(visible(window)) is window.main


def test_metube_preferences_save_while_the_keyring_prompts(
        start, metube, pki, prompt):
    window = start()
    dl = window.downloads
    dialog = preferences(window)
    fill(dialog.download_form, metube.url, pki)
    prompt.lock()
    dialog.download_save.emit("clicked")
    run_until(lambda: prompt.calls)
    assert dialog.waiting and not dl.configured
    assert not dialog.download_remove.get_sensitive()
    prompt.answered.set()
    run_until(lambda: not dialog.waiting)
    assert settings.DownloadStore().load().remote_url == metube.url
    assert dl.api.http.certificate is not None
    assert dialog.download_remove.get_sensitive()
    assert dialog.download_remove.get_visible()
    dialog.close()


# --- what could not be kept ------------------------------------------------

@pytest.fixture
def disk_full(monkeypatch):
    def save(self, data, password=""):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(CertificateFile, "save", save)


NOT_SAVED = "Can't save the connection: No space left on device"


def test_preferences_tell_why_the_connection_was_not_saved(
        start, demo, pki, disk_full):
    window = start()
    conn = window.connection
    dialog = preferences(window)
    fill(dialog.form, other(demo.url), pki)
    dialog.save.emit("clicked")
    run_until(lambda: not dialog.waiting)
    assert dialog.form.server_message.text == NOT_SAVED
    # The old connection goes on, here and after a restart.
    for account in (conn.account, settings.Store().load()):
        assert account.remote_url == demo.url and not account.certificate
    dialog.close()


def test_closed_preferences_tell_it_in_the_window(start, demo, pki, disk_full):
    window = start()
    dialog = preferences(window)
    end = threading.Event()
    threading.Timer(0.4, end.set).start()
    # libadwaita 1.5 forgets a close() that comes while it opens.
    run_until(end.is_set)
    fill(dialog.form, other(demo.url), pki)
    dialog.save.emit("clicked")
    dialog.close()
    run_until(lambda: NOT_SAVED in window.toasted)


def test_metube_tells_why_it_was_not_saved(start, metube, pki, disk_full):
    window = start()
    window.nav.push(find.DownloadSetupPage(window))
    page = visible(window)
    fill(page.form, metube.url, pki)
    page.button.emit("clicked")
    run_until(lambda: page.form.server_message.text and not page.waiting)
    assert page.form.server_message.text == NOT_SAVED
    assert visible(window) is page and not window.downloads.configured


def test_sign_in_tells_why_it_was_not_saved(start, demo, pki, disk_full):
    window = start(signed_in=False)
    page = visible(window)
    fill(page.form, demo.url, pki)
    page.button.emit("clicked")
    run_until(lambda: isinstance(visible(window), setup.SignInPage))
    page = visible(window)
    page.user.set_text("robin")
    page.password.set_text(PASSWORD)
    page.button.emit("clicked")
    run_until(lambda: page.message.text and not page.waiting)
    assert page.message.text == NOT_SAVED
    # Not the password's fault, and nobody is signed in.
    assert not page.password.has_css_class("error")
    assert not window.connection.signed_in
    assert keyring.lookup(keyring.PASSWORD) is None


@pytest.fixture
def account_unwritable(monkeypatch):
    """fail(after=0): the account files take `after` more saves."""
    def fail(after=0):
        left = [after]
        save = JsonStore.save

        def saving(store, account):
            if not left[0]:
                raise OSError(28, "No space left on device")
            left[0] -= 1
            save(store, account)
        monkeypatch.setattr(JsonStore, "save", saving)
    return fail


# The first save in the preferences is the upload folder's.
@pytest.mark.parametrize("after", [0, 1])
def test_preferences_go_on_when_the_account_file_is_not_written(
        start, demo, pki, account_unwritable, after):
    window = start()
    conn = window.connection
    dialog = preferences(window)
    fill(dialog.form, other(demo.url), pki)
    account_unwritable(after)
    dialog.save.emit("clicked")
    run_until(lambda: not dialog.waiting)
    assert dialog.form.server_message.text == NOT_SAVED
    for account in (conn.account, settings.Store().load()):
        assert account.remote_url == demo.url and not account.certificate
    assert conn.api.http.certificate is None
    dialog.close()


def test_metube_goes_on_when_the_account_file_is_not_written(
        start, metube, pki, account_unwritable):
    window = start()
    window.nav.push(find.DownloadSetupPage(window))
    page = visible(window)
    fill(page.form, metube.url, pki)
    account_unwritable()
    page.button.emit("clicked")
    run_until(lambda: not page.waiting)
    assert page.form.server_message.text == NOT_SAVED
    assert visible(window) is page and not window.downloads.configured


# The first save is the form's, the second the user's.
@pytest.mark.parametrize("after", [0, 1])
def test_sign_in_goes_on_when_the_account_file_is_not_written(
        start, demo, account_unwritable, after):
    window = start(signed_in=False)
    page = visible(window)
    page.form.remote.set_text(demo.url)
    page.button.emit("clicked")
    run_until(lambda: isinstance(visible(window), setup.SignInPage))
    page = visible(window)
    page.user.set_text("robin")
    page.password.set_text(PASSWORD)
    account_unwritable(after)
    page.button.emit("clicked")
    run_until(lambda: not page.waiting)
    assert page.message.text == NOT_SAVED
    assert window.main is None and not window.connection.signed_in
    assert not settings.Store().load().user_name


def test_an_address_broken_during_the_check_is_told(start, demo):
    window = start()
    dialog = preferences(window)
    dialog.save.emit("clicked")
    dialog.form.local.set_text("http://me:secret@127.0.0.1")
    run_until(lambda: not dialog.waiting)
    assert dialog.form.home_message.text
    assert dialog.form.local.has_css_class("error")
    assert window.connection.account.local_url == ""
    dialog.close()
