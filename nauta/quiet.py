"""Offline Mode for a Router (docs/offline.md): while quiet, no request
leaves the app. The route stays "offline" and every call answers with an
error at once, so the code that handles a missing server handles this
too: the outbox keeps plays and likes, downloads wait, pages read the
phone. No widgets."""
from gi.repository import GLib
from phosh_toolkit.http import NETWORK, HttpError
from phosh_toolkit.router import OFFLINE

MESSAGE = "Offline Mode is on"


class Quiet:
    """Put before Router in the base classes."""

    quiet = False

    def set_quiet(self, quiet):
        """Start or end Offline Mode. Ending it looks for the route."""
        if quiet == self.quiet:
            return
        self.quiet = quiet
        if quiet:
            self.error = HttpError(NETWORK, MESSAGE)
            self.base_url = ""
            self._set_state(OFFLINE)
        else:
            self.error = None
            self.resolve()

    def _set_state(self, state):
        # A search that was running when Offline Mode began must not
        # bring a route back.
        if not self.quiet or state == OFFLINE:
            super()._set_state(state)

    def resolve(self, done=None):
        if self.quiet:
            if done is not None:
                done(self.error)
            return
        super().resolve(done)

    def call(self, fn, done, *args):
        if self.quiet:
            error = self.error
            GLib.idle_add(lambda: (done(None, error), GLib.SOURCE_REMOVE)[1])
            return
        super().call(fn, done, *args)
