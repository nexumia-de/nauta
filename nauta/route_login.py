"""What a route's HTTP client needs from the keyring and the disk: the
client certificate and the login of a proxy in front of the server
(docs/connection.md). Shared by the music server (connection.py) and the
download server (downloads.py). A locked keyring answers only after its
unlock prompt, so apart from the start everything here asks it in a
worker (#242). No GTK."""
import copy
import dataclasses
import logging

from phosh_toolkit import tasks, tls
from phosh_toolkit.route import AddressError

log = logging.getLogger("nauta.route_login")

# What ConnectionForm.apply() writes into an account.
FORM_FIELDS = ("remote_url", "local_url", "home_networks", "certificate",
               "certificate_hosts")


class RouteLogin:
    """Put before Router in the base classes. Needs `account`, `store`,
    `api.http`, `proxy_cookies` (a CookieJar) and `proxy_credentials`
    (ProxyCredentials)."""

    certificate_error = None
    _saving = 0         # counts the calls of save_form()

    def certificate_file(self):
        """The certificate.CertificateFile of this server."""
        raise NotImplementedError

    def load_login(self):
        """Read certificate and proxy login now, for the start: blocks on
        the keyring's prompt."""
        self._use_login(*self._read_login(self.account.certificate))

    def forget_login(self):
        """Use none of them any more; a form still being saved is dropped.
        Does not touch the keyring."""
        self._saving += 1
        self._use_login(None, None, {}, {})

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
