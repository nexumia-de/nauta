"""The signed-in account and the route to the server: local address on a
home network, remote address elsewhere (docs/connection.md). The route
itself is phosh_toolkit.router.Router."""
import logging

from gi.repository import GObject
from phosh_toolkit import tasks
from phosh_toolkit.proxy_login import CookieJar, ProxyCredentials
from phosh_toolkit.http import NETWORK, SERVER, HttpError
from phosh_toolkit.router import CONNECTING, OFFLINE, Router  # noqa: F401

from nauta import keyring, settings
from nauta.api import API_KEY_EXTENSION, Subsonic, extensions
from nauta.quiet import Quiet
from nauta.route_login import RouteLogin

log = logging.getLogger("nauta.connection")

# Values of Account.auth: signed in with the password or an API key.
PASSWORD = "password"
API_KEY = "api-key"


class Connection(Quiet, RouteLogin, Router):
    """state: "connecting", "local", "remote" or "offline" (also while
    Offline Mode is on, `quiet`)."""
    __gsignals__ = {
        # The server refused the password or API key: the UI shows the
        # setup page.
        "signed-out": (GObject.SignalFlags.RUN_FIRST, None, ()),
        # After a start as `signed_in`: the keyring has answered. Without
        # a password or API key there, nobody is signed in any more.
        "login-read": (GObject.SignalFlags.RUN_FIRST, None, ()),
    }

    # Subsonic servers can't say who they are without credentials, so the
    # local address is used only on a listed home Wi-Fi
    # (docs/connection.md).
    strict_local = True

    def __init__(self, store=None, watch=True):
        super().__init__(watch=watch)
        self.store = store or settings.Store()
        self.account = self.store.load()
        self.api = Subsonic()
        # A reverse proxy's own login (docs/connection.md): its session
        # cookies, or its HTTP Basic user name and password.
        self.proxy_cookies = CookieJar(keyring.KEYRING)
        self.proxy_credentials = ProxyCredentials(keyring.KEYRING)
        if self.account.signed_in and not self.serverless:
            self.api.user = self.account.user_name
            self.start_login()
        if self.account.offline_mode:
            self.set_quiet(True)
        elif self.serverless:
            self._silence()

    def certificate_file(self):
        return settings.certificates()

    # --- account -----------------------------------------------------

    @property
    def signed_in(self):
        # Not while used without a server, also when an earlier account's
        # password is still in the keyring (locked when the choice was made).
        # At the start the account file says it until the keyring has
        # answered ("login-read"): the window does not wait for its prompt.
        return not self.serverless and self.account.signed_in \
            and (self.starting or bool(self.api.password or self.api.api_key))

    @property
    def serverless(self):
        """Used without a server account: only the music folders."""
        return self.account.without_server

    @property
    def usable(self):
        """Signed in, or used without a server: there is a library."""
        return self.signed_in or self.serverless

    def use_without_server(self):
        """The first start's second choice, kept until a sign-in."""
        self.account.without_server = True
        self.save()
        self.api.base_url = ""
        self._silence()

    def save(self):
        self.store.save(self.account)

    def _try_save(self):
        """save() on the way to an answer somebody waits for: a file that
        can't be written (disk full) is only logged (#255)."""
        try:
            self.save()
        except OSError as e:
            log.warning("account not saved: %s", e.strerror)

    def signed_in_as(self, user, secret, info, auth=PASSWORD):
        """The account of a sign-in whose password or API key (`auth`) is
        in the keyring already (_keep_secret). Raises OSError when the
        account can't be saved; then nobody is signed in."""
        self.change_account(user_name=user, without_server=False, auth=auth,
                            server_type=info.get("type", ""),
                            server_version=info.get("serverVersion", ""))
        self.api.user = user
        self.api.password, self.api.api_key = ("", secret) if auth == API_KEY \
            else (secret, "")

    def sign_out(self):
        """Forget the password or API key; addresses and certificate stay.
        With a full disk the file keeps the user name: the next start finds
        no password for it and shows the setup page."""
        keyring.forget(keyring.PASSWORD, keyring.API_KEY)
        self.api.password = self.api.api_key = ""
        self.account.user_name = ""
        self._try_save()
        self.drop_start()

    # --- RouteLogin --------------------------------------------------

    def _read_secret(self):
        return keyring.lookup(keyring.API_KEY if self.account.auth == API_KEY
                              else keyring.PASSWORD)

    def _started(self, secret):
        if self.account.auth == API_KEY:
            self.api.api_key = secret or ""
        else:
            self.api.password = secret or ""
        self.emit("login-read")
        return None if secret else HttpError(NETWORK, "Not signed in")

    # --- Router ------------------------------------------------------

    def probe(self, url, timeout):
        return probe_with(self.api.http)(url, timeout)

    def addresses(self):
        a = self.account
        return a.remote_url, a.local_url, a.home_networks

    def resolved(self, kind, url, info):
        self.api.base_url = url
        version = info.get("serverVersion", "")
        if version and version != self.account.server_version:
            self.account.server_version = version
            self._try_save()

    def unauthorized(self):
        if self.serverless:
            return      # a late answer to the account signed out before
        self.sign_out()
        self.emit("signed-out")

    def forward(self, path):
        """The media proxy's upstream for a server path: the current route,
        the credentials in a POST body (phosh_toolkit.proxy)."""
        if self.silent:
            raise self.refusal()
        if not self.api.base_url:
            raise HttpError(NETWORK, "Not connected")
        return (self.api.http, self.api.base_url + path, {},
                self.api.stream_body())


def probe_through(http, url, timeout):
    """The probe in the form phosh_toolkit.proxy_login wants."""
    return probe_with(http)(url, timeout)


def probe_with(http):
    """Ask getOpenSubsonicExtensions (no credentials) through `http`.
    Subsonic has no public server id, so the id is empty."""
    def probe(url, timeout):
        return "", Subsonic(http).probe(url, timeout=timeout)
    return probe


def _keep_secret(secret, auth):
    """In a worker: keep the password or the API key in the keyring and
    forget the other one: later if the keyring refuses that, or did not
    take the first, as its prompt was just dismissed then."""
    kept, dropped = (keyring.API_KEY, keyring.PASSWORD) if auth == API_KEY \
        else (keyring.PASSWORD, keyring.API_KEY)
    keyring.store(kept, secret)
    if keyring.KEYRING.session_only(kept) or not keyring.clear(dropped):
        keyring.KEYRING.forget_later(dropped)


def sign_in(connection, url, user, secret, done, auth=PASSWORD, keep=None):
    """Check the credentials with ping at `url`; done(info, error) with
    the server's answer. `secret` is the password, or with auth=API_KEY
    an API key, which must belong to `user` (getUser). `keep(kept)` saves
    what belongs to the account once the server has accepted it, and calls
    kept(error): only then the account is signed in.

    From before keep() until the account is saved, a start finds no
    password or API key: the address, the user and the secret are saved one
    after the other, and the keyring may not take the last (#250)."""
    api = Subsonic(connection.api.http)
    api.user = user
    if auth == API_KEY:
        api.api_key = secret
    else:
        api.password = secret

    def work():
        info = api.probe(url)
        if auth == API_KEY and API_KEY_EXTENSION not in extensions(info):
            raise HttpError(SERVER, "This server doesn't accept API keys")
        api.ping(url)
        if auth == API_KEY:
            try:
                api.user_info(user, url)
            except HttpError as e:
                if e.kind != SERVER:
                    raise
                raise HttpError(SERVER, "This API key belongs to another user") \
                    from None
        return info

    def finished(info, error):
        if error is None:
            try:
                keyring.hold(keyring.PASSWORD, keyring.API_KEY)
            except OSError as e:
                error = e
        if error is not None:
            done(None, error)
            return

        def ended(info, error):
            keyring.settle(keyring.PASSWORD, keyring.API_KEY)
            done(info, error)

        def kept(error):
            if error is not None:
                ended(None, error)
                return
            tasks.run(_keep_secret, stored, secret, auth)

        def stored(_result, error):
            if error is None:
                try:
                    connection.signed_in_as(user, secret, info, auth)
                except OSError as e:
                    error = e
            if error is not None:
                # The address is the new one already: nothing in the
                # keyring belongs to it and the user in the account file.
                keyring.forget(keyring.PASSWORD, keyring.API_KEY)
                ended(None, error)
                return
            connection.api.base_url = url
            connection.base_url = url
            ended(info, None)

        if keep is None:
            kept(None)
        else:
            keep(kept)

    tasks.run(work, finished)
