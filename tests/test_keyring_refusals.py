"""A keyring that refuses to store or remove a secret (#250): an old
password is never used with a new account, and what was forgotten is
removed later, without a prompt just for that. The toolkit's keyring code
runs over a stand-in for libsecret. What this does not show: a real
keyring, the Secret portal, a phone."""
import json
from types import SimpleNamespace

import pytest
from phosh_toolkit.keyring import SCHEMA, Keyring
from phosh_toolkit.proxy_login import COOKIES, CREDENTIALS, ProxyCredentials

from conftest import run_until
from nauta import connection, keyring, settings
from nauta.demo import API_KEY, PASSWORD

SERVER = "de.nexumia.Nauta"
METUBE = "de.nexumia.Nauta.Downloads"
KINDS = {connection.PASSWORD: keyring.PASSWORD, connection.API_KEY: keyring.API_KEY}
SECRETS = {connection.PASSWORD: PASSWORD, connection.API_KEY: API_KEY}


class Libsecret:
    """One keyring for all schemas. `locked`: everything that needs it
    unlocked prompts (noted in `prompts`) and the prompt is dismissed; as
    in the Flatpak, a removal prompts too. `keeps`: only removals fail."""
    COLLECTION_DEFAULT = "default"
    SearchFlags = SimpleNamespace(ALL=0)

    def __init__(self):
        self.entries, self.prompts, self.locked = {}, [], False
        self.keeps = False

    def unlocked(self, what, schema, kind):
        if self.locked:
            self.prompts.append((what, schema, kind))
            raise RuntimeError("prompt dismissed")

    def of(self, schema):
        def store(_schema, attributes, _collection, _label, value, _cancel):
            self.unlocked("store", schema, attributes["kind"])
            self.entries[schema, attributes["kind"]] = value

        def lookup(_schema, attributes, _cancel):
            self.unlocked("read", schema, attributes["kind"])
            return self.entries.get((schema, attributes["kind"]))

        def clear(_schema, attributes, _cancel):
            self.unlocked("clear", schema, attributes["kind"])
            if self.keeps:
                raise RuntimeError("not removed")
            return self.entries.pop((schema, attributes["kind"]), None) is not None

        def search(_schema, attributes, _flags, _cancel):
            return [SimpleNamespace(get_attributes=lambda s=s: {SCHEMA: s})
                    for s, kind in self.entries if kind == attributes["kind"]]
        return SimpleNamespace(
            COLLECTION_DEFAULT=self.COLLECTION_DEFAULT,
            SearchFlags=self.SearchFlags, password_store_sync=store,
            password_lookup_sync=lookup, password_clear_sync=clear,
            password_search_sync=search)


@pytest.fixture
def libsecret(monkeypatch):
    fake = Libsecret()
    monkeypatch.delenv("NAUTA_KEYRING")
    monkeypatch.setattr(Keyring, "_secret", lambda self: fake.of(self.schema_name))
    restart()
    yield fake
    # conftest's fixtures go on with the keyrings of the next test.
    monkeypatch.undo()
    restart()


def restart():
    for ring in (keyring.KEYRING, keyring.DOWNLOADS):
        ring.forget_memory()


def account(url, user="robin", auth=connection.PASSWORD):
    """The account file, as released versions write it too."""
    store = settings.Store()
    saved = store.load()
    saved.remote_url, saved.user_name, saved.auth = url, user, auth
    store.save(saved)


def started():
    restart()
    conn = connection.Connection(watch=False)
    run_until(lambda: not conn.starting)
    return conn


def secret_of(conn):
    return conn.api.password or conn.api.api_key


def sign_in(conn, url, auth=connection.PASSWORD, keep=None):
    done = []
    connection.sign_in(conn, url, "robin", SECRETS[auth],
                       lambda info, error: done.append(error), auth, keep)
    run_until(lambda: done)
    return done[0]


def form(conn, url):
    """keep() of the sign-in page: the new address is saved first."""
    def keep(kept):
        conn.change_account(remote_url=url)
        kept(None)
    return keep


def proxy_login(url):
    """What ProxyCredentials stores."""
    return json.dumps({url: {"user": "phone", "password": "s3cret"}})


# --- an old password with a new account --------------------------------

@pytest.mark.parametrize("old", KINDS)
@pytest.mark.parametrize("new", KINDS)
def test_an_old_secret_is_not_used_for_a_new_account(demo, libsecret, old, new):
    account("http://old.example.org", "sam", old)
    libsecret.entries[SERVER, KINDS[old]] = "old secret"
    libsecret.locked = True
    conn = started()            # its prompt is dismissed: the setup page
    assert not conn.signed_in
    assert sign_in(conn, demo.url, new, form(conn, demo.url)) is None
    # Used now, though the keyring did not take it.
    assert conn.signed_in and secret_of(conn) == SECRETS[new]
    libsecret.locked = False
    again = started()
    assert again.account.remote_url == demo.url
    assert secret_of(again) == "" and not again.signed_in
    # The start's other questions were answered: the old one is gone.
    assert "old secret" not in libsecret.entries.values()
    # And signing in again works as ever.
    assert sign_in(again, demo.url, new, form(again, demo.url)) is None
    assert secret_of(started()) == SECRETS[new]


def test_killed_while_the_sign_in_is_saved(demo, libsecret):
    account("http://old.example.org", "sam")
    libsecret.entries[SERVER, keyring.PASSWORD] = "old secret"
    libsecret.locked = True
    conn = started()
    libsecret.locked = False
    kept = []

    def keep(go_on):
        conn.change_account(remote_url=demo.url)
        kept.append(go_on)
    connection.sign_in(conn, demo.url, "robin", PASSWORD, lambda *_: None,
                       keep=keep)
    run_until(lambda: kept)
    # The new address, the old user, the old password.
    assert secret_of(started()) == ""


def test_killed_before_the_account_is_saved(demo, libsecret, monkeypatch):
    account("http://old.example.org", "sam")
    conn = started()
    starts = []
    signed_in_as = conn.signed_in_as

    def killed(*args):
        assert libsecret.entries[SERVER, keyring.PASSWORD] == PASSWORD
        noted = keyring.LEFTOVERS.load(SERVER)
        starts.append(keyring.PASSWORD in noted)
        signed_in_as(*args)
    monkeypatch.setattr(conn, "signed_in_as", killed)
    assert sign_in(conn, demo.url) is None
    assert starts == [True]
    assert not keyring.LEFTOVERS.load(SERVER)


def test_an_account_that_was_not_saved_leaves_no_password(demo, libsecret,
                                                          monkeypatch):
    conn = started()

    def full(*_args):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(conn, "signed_in_as", full)
    assert isinstance(sign_in(conn, demo.url), OSError)
    run_until(lambda: not libsecret.entries)


def test_a_form_that_was_not_saved_keeps_the_old_account(demo, libsecret):
    account(demo.url)
    libsecret.entries[SERVER, keyring.PASSWORD] = PASSWORD
    libsecret.locked = True
    conn = started()
    libsecret.locked = False
    error = OSError(28, "No space left on device")
    assert sign_in(conn, demo.url, keep=lambda kept: kept(error)) is error
    assert secret_of(started()) == PASSWORD


@pytest.mark.parametrize("auth", KINDS)
def test_no_sign_in_when_it_cannot_be_noted(demo, libsecret, monkeypatch, auth):
    conn = started()
    kept = []

    def full(*_args, **_kwargs):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(keyring.LEFTOVERS, "change", full)
    assert isinstance(sign_in(conn, demo.url, auth, kept.append), OSError)
    assert not kept and not conn.signed_in and not libsecret.entries


@pytest.mark.parametrize("auth", KINDS)
def test_secrets_of_released_versions_still_work(demo, libsecret, auth):
    account(demo.url, auth=auth)
    libsecret.entries[SERVER, KINDS[auth]] = SECRETS[auth]
    for _ in range(2):
        conn = started()
        assert conn.signed_in and secret_of(conn) == SECRETS[auth]
    assert libsecret.entries == {(SERVER, KINDS[auth]): SECRETS[auth]}


@pytest.mark.parametrize("auth", KINDS)
def test_the_next_start_uses_the_new_secret(demo, libsecret, auth):
    conn = started()
    assert sign_in(conn, demo.url, auth, form(conn, demo.url)) is None
    conn = started()
    assert conn.signed_in and secret_of(conn) == SECRETS[auth]
    # As a released version would store it, and nothing left to remove.
    assert libsecret.entries == {(SERVER, KINDS[auth]): SECRETS[auth]}
    assert not keyring.LEFTOVERS.load(SERVER)


# --- a removal that was refused ------------------------------------------

def test_a_refused_sign_out_is_made_up_for(demo, libsecret):
    account(demo.url)
    libsecret.entries[SERVER, keyring.PASSWORD] = PASSWORD
    conn = started()
    libsecret.locked = True
    conn.sign_out()
    run_until(lambda: ("clear", SERVER, keyring.API_KEY) in libsecret.prompts)
    assert libsecret.entries
    restart()
    # Not read any more, and not asked for either: no prompt.
    libsecret.prompts.clear()
    assert keyring.lookup(keyring.PASSWORD) is None
    assert not libsecret.prompts
    # A dismissed prompt for something else does not bring a second one.
    assert keyring.lookup(COOKIES) is None
    assert libsecret.prompts == [("read", SERVER, COOKIES)]
    assert libsecret.entries
    libsecret.locked = False
    assert keyring.lookup(COOKIES) is None
    assert not libsecret.entries and not keyring.LEFTOVERS.load(SERVER)


def test_a_refused_removal_of_metube_too(libsecret):
    login = proxy_login("https://metube.example.org")
    libsecret.entries[METUBE, CREDENTIALS] = login
    libsecret.entries[SERVER, CREDENTIALS] = login
    libsecret.locked = True
    keyring.DOWNLOADS.forget(CREDENTIALS)
    run_until(lambda: libsecret.prompts)
    libsecret.locked = False
    restart()
    assert ProxyCredentials(keyring.DOWNLOADS).load() == {}
    # No MeTube any more, so only the music server's keyring is asked.
    assert keyring.lookup(CREDENTIALS) == login
    assert libsecret.entries == {(SERVER, CREDENTIALS): login}


def test_a_secret_stored_again_is_not_removed(libsecret):
    libsecret.entries[SERVER, keyring.UPLOAD_LOGIN] = "old"
    libsecret.locked = True
    assert not keyring.clear(keyring.UPLOAD_LOGIN)
    libsecret.locked = False
    keyring.store(keyring.UPLOAD_LOGIN, "new")
    restart()
    assert keyring.lookup(COOKIES) is None
    assert keyring.lookup(keyring.UPLOAD_LOGIN) == "new"


def test_a_login_that_could_not_be_read_is_not_removed(demo, libsecret):
    """Something clears a proxy login that a dismissed prompt kept from the
    app, as the connection form did before toolkit v0.32.0. Nobody asked
    for that: the login is there again once the keyring answers."""
    account(demo.url)
    login = proxy_login(demo.url)
    cookies = json.dumps({demo.url: "session=1"})
    libsecret.entries.update({(SERVER, keyring.PASSWORD): PASSWORD,
                              (SERVER, CREDENTIALS): login,
                              (SERVER, COOKIES): cookies})
    libsecret.locked = True
    conn = started()

    def keep(kept):
        conn.proxy_cookies.save({})
        conn.proxy_credentials.set(demo.url, "", "")
        kept(None)
    assert sign_in(conn, demo.url, keep=keep) is None
    libsecret.locked = False
    conn = started()
    assert conn.proxy_credentials.get(demo.url) == ("phone", "s3cret")
    assert conn.proxy_cookies.load() == {demo.url: "session=1"}
    assert libsecret.entries[SERVER, CREDENTIALS] == login
    assert libsecret.entries[SERVER, COOKIES] == cookies


@pytest.mark.parametrize("auth", KINDS)
def test_the_other_secret_goes_when_only_its_removal_is_refused(
        demo, libsecret, auth):
    """The old one could not be read at the start, the new one is stored."""
    other, = set(KINDS) - {auth}
    account(demo.url, auth=other)
    libsecret.entries[SERVER, KINDS[other]] = "old secret"
    libsecret.locked = True
    conn = started()
    libsecret.locked, libsecret.keeps = False, True
    assert sign_in(conn, demo.url, auth) is None
    libsecret.keeps = False
    assert secret_of(started()) == SECRETS[auth]
    assert libsecret.entries == {(SERVER, KINDS[auth]): SECRETS[auth]}


def test_the_other_secret_goes_after_a_refusal(demo, libsecret):
    """Signed in with an API key instead of the password, in a keyring that
    refuses: one prompt, and the password goes later."""
    account(demo.url)
    libsecret.entries[SERVER, keyring.PASSWORD] = PASSWORD
    conn = started()
    libsecret.locked = True
    assert sign_in(conn, demo.url, connection.API_KEY) is None
    assert libsecret.prompts == [("store", SERVER, keyring.API_KEY)]
    libsecret.locked = False
    started()
    assert not libsecret.entries


def test_a_broken_list_is_no_obstacle(demo, libsecret):
    account(demo.url)
    libsecret.entries[SERVER, keyring.PASSWORD] = PASSWORD
    path = settings.config_dir() / "keyring-leftovers.json"
    path.write_text('{"kinds": {"de.nexumia.Nauta": "password"}}')
    assert secret_of(started()) == PASSWORD
