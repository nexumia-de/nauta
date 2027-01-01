"""What a route's HTTP client needs from the keyring and the disk: the
client certificate and the login of a proxy in front of the server
(docs/connection.md). Shared by the music server (connection.py) and the
download server (downloads.py). A locked keyring answers only after its
unlock prompt, so everything here asks it in a worker (#242, #244). No
GTK."""
import copy
import dataclasses
import logging

from phosh_toolkit import tasks, tls
from phosh_toolkit.http import NETWORK, HttpError
from phosh_toolkit.route import AddressError
from phosh_toolkit.router import CONNECTING

log = logging.getLogger("nauta.route_login")

# What ConnectionForm.apply() writes into an account.
FORM_FIELDS = ("remote_url", "local_url", "home_networks", "certificate",
               "certificate_hosts")


class RouteLogin:
    """Put before Router in the base classes. Needs `account`, `store`,
    `api.http`, `proxy_cookies` (a CookieJar) and `proxy_credentials`
    (ProxyCredentials)."""

    certificate_error = None
    start = None        # the tasks.Answer of start_login()
    _starting = None    # its token until it has arrived or is dropped
    _held = ()          # the callbacks of resolve() until then
    _saving = 0         # counts the calls of save_form()
    _used = 0           # counts the logins put to use

    def certificate_file(self):
        """The certificate.CertificateFile of this server."""
        raise NotImplementedError

    # --- the start ---------------------------------------------------

    @property
    def starting(self):
        """The keyring has not answered yet since the start: the route is
        looked for only then, so resolve() and call() wait for it."""
        return self._starting is not None

    def start_login(self, after=None):
        """Read certificate, proxy login and _read_secret() in a worker.
        `after`, another RouteLogin, asks the keyring first: two prompts
        do not show side by side."""
        token = self._starting = object()
        self._held = []
        used = self._used

        def arrived(answer, error):
            if self._starting is not token:     # signed out meanwhile
                return
            self._starting = None
            login, secret = answer if error is None else (None, None)
            # A form saved meanwhile is newer.
            if login is not None and used == self._used:
                self._use_login(*login)
            self._release(self._started(secret))
        self.start = tasks.Answer(self._read_start, arrived,
                                  self.account.certificate,
                                  after=after and after.start)

    def _read_start(self, has_certificate):
        return self._read_login(has_certificate), self._read_secret()

    def _read_secret(self):
        """In a worker: what else the start needs from the keyring."""

    def _started(self, secret):
        """The keyring has answered. Returns the error for those who wait
        for the route when there is no use in looking for it."""

    def _release(self, error):
        held, self._held = self._held, ()

        def resolved(error):
            for done in held:
                if done is not None:
                    done(error)
        if error is not None:
            resolved(error)
        elif held:
            self.resolve(resolved)

    def drop_start(self):
        """What the start still reads is not wanted any more."""
        if self._starting is not None:
            self._starting = None
            self._release(HttpError(NETWORK, "Not connected"))

    def resolve(self, done=None):
        if self._starting is not None:
            self._held.append(done)
            self._set_state(CONNECTING)
            return
        super().resolve(done)

    # --- the login in use --------------------------------------------

    def forget_login(self):
        """Use none of them any more; the start's reading and a form still
        being saved are dropped. Does not touch the keyring."""
        self._saving += 1
        self._use_login(None, None, {}, {})
        self.drop_start()

    def _read_login(self, has_certificate):
        """(certificate, why it can't be used, cookies, proxy_auth)."""
        certificate = problem = None
        if has_certificate:
            try:
                certificate = self.certificate_file().load()
            except (OSError, tls.CertificateError) as e:
                problem = str(e)
                log.warning("client certificate: %s", e)
        return (certificate, problem, self.proxy_cookies.load(),
                self.proxy_credentials.headers())

    def _use_login(self, certificate, problem, cookies, proxy_auth):
        self._used += 1
        self.certificate_error = problem
        http = self.api.http
        http.certificate = certificate
        http.cookies = cookies
        http.proxy_auth = proxy_auth

    def save_form(self, form, done):
        """Keep the connection form (phosh_toolkit.connection_form), its
        secrets in a worker, then done(error) on the main loop. The account
        and the login in use change at the end, together: a route looked
        for meanwhile never tries the new address with the old certificate,
        and after an error the old connection goes on."""
        self._saving += 1
        saving = self._saving
        kept = copy.copy(self.account)

        def written(error):
            if error is not None:
                done(error)
                return
            tasks.run(self._read_login, read, kept.certificate)

        def read(login, error):
            # Of two forms the newer one counts.
            if error is None and saving == self._saving:
                try:
                    self.change_account(**{name: getattr(kept, name)
                                           for name in FORM_FIELDS})
                except OSError as e:
                    error = e
                else:
                    self._use_login(*login)
            done(error)
        try:
            form.apply(kept, written)
        except AddressError as e:       # edited since the check
            done(e)

    def change_account(self, **fields):
        """Set `fields` of the account, on the disk first: raises OSError
        when the file can't be written, and then nothing has changed."""
        self.store.save(dataclasses.replace(self.account, **fields))
        for name, value in fields.items():
            setattr(self.account, name, value)

    def reconnect(self):
        """After save_form(): look for the route again."""
        self.base_url = self.api.base_url = ""
        self.resolve()
