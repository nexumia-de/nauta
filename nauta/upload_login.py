"""The upload folder's login and the address it was stored for
(docs/uploads.md#the-login-and-its-address). No GTK."""
import copy
import json
import logging

from phosh_toolkit.keyring import KeyringUnavailable
from phosh_toolkit.upload_channel import Credentials

from nauta import keyring

log = logging.getLogger("nauta.upload_login")


class OtherAddress(KeyringUnavailable):
    """The keyring has a login, but for another address. Not the same as
    none: the preferences would remove it on Save, and it may be one that
    is just being saved."""


class AddressKeyring:
    """The app's keyring for upload_channel.Credentials, for the upload
    folder at `url` only: store() writes the address into the entry, and a
    login of another address is not read. One without an address, stored by
    v0.7.2 or older, is read if `unnamed`."""

    def __init__(self, url, unnamed=False):
        self.url = url
        self.unnamed = unnamed

    def read(self, kind):
        text = keyring.KEYRING.read(kind)
        if text is not None and not self._ours(text):
            raise OtherAddress("the login is for another upload address")
        return text

    def _ours(self, text):
        try:
            address = json.loads(text).get("address")
        except (ValueError, AttributeError):
            return False
        if address is None:
            return self.unnamed and bool(self.url)
        return address == self.url

    def lookup(self, kind):
        try:
            return self.read(kind)
        except KeyringUnavailable as e:
            log.warning("keyring: %s", e)
            return None

    def store(self, kind, text):
        keyring.KEYRING.store(
            kind, json.dumps({**json.loads(text), "address": self.url}))

    def clear(self, kind):
        return keyring.KEYRING.clear(kind)


def of(account):
    """The keyring for the upload folder `account` has now."""
    return AddressKeyring(account.upload_url,
                          unnamed=not account.upload_login_named)


def keep(form, account, done):
    """Keep the login typed into `form` (UploadForm) for the address typed
    there, in a worker; then done(fields, error) with the fields of
    `account` to change."""
    url = form.values()[0]
    form.credentials = Credentials(AddressKeyring(url))
    fields = {"upload_url": url,
              "upload_login_named": account.upload_login_named
              or url != account.upload_url}
    form.apply(copy.copy(account), lambda error: done(fields, error))
